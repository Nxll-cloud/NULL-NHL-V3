"""V8.5 Numbers · recent shots on goal (Last 5 SOG strip) + Effort Meter. Display only.

Never feeds threat scores, rankings, TOP PICK / RUNNER-UP, overlays or injury exclusion.

Data: official NHL game log ``https://api-web.nhle.com/v1/player/{pid}/game-log/{season}/2`` through
``v55_state.fetch_game_log`` (whole season, ``last=None``). Only games dated strictly before the slate day are kept;
the last 5 of those are shown oldest -> newest as ``{date, opp, home_road, shots, goals}``.

Caching: one bounded, thread-safe TTL cache (30 min, max 512 entries; expired then oldest evicted). Failures are
cached briefly (5 min) as unavailable so a dead feed is not retried on every rerun. Nothing here raises.
"""
from __future__ import annotations

import html as _html
import math
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import team_names

LAST_N = 5
MIN_GAMES = 3
MIN_SEASON = 0.5
PCT = 0.20
ABS = 0.4
TTL = 30 * 60
FAIL_TTL = 5 * 60
CAP = 512
TICK_PCT = 55.0   # 1.0x season pace on the 0.5x (10%) .. 1.5x (100%) gauge

TIERS = {
    'heat': ('🔥', 'Heating Up'),
    'steady': ('●', 'Steady'),
    'cool': ('❄', 'Cooling Off'),
    'none': ('', 'No trend'),
}


def pid_key(v):
    try:
        return str(int(float(v)))
    except (TypeError, ValueError, OverflowError):
        return str(v or '').strip()


def _int(v):
    try:
        return max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def recent_games(log, slate_day, n=LAST_N):
    """Game-log rows (v55_state shape or raw NHL rows) -> last ``n`` games strictly before ``slate_day``, oldest first."""
    day = str(slate_day or '')[:10]
    out = []
    for g in log or []:
        if not isinstance(g, dict):
            continue
        d = str(g.get('date') or g.get('gameDate') or '')[:10]
        if not d or (day and d >= day):
            continue
        opp = g.get('opp', g.get('opponentAbbrev'))
        if isinstance(opp, dict):
            opp = opp.get('default')
        hr = str(g.get('home_road') or g.get('homeRoadFlag') or '').upper()[:1]
        out.append({'date': d, 'opp': team_names.code_or_raw(opp) if opp else '',
                    'home_road': hr if hr in ('H', 'R') else '', 'shots': _int(g.get('shots')),
                    'goals': _int(g.get('goals'))})
    out.sort(key=lambda r: r['date'])
    return out[-n:] if n else out


# ------------------------------------------------------------------------------------------------- bounded cache
class _Cache:
    def __init__(self, cap=CAP, clock=time.time):
        self.cap, self.clock = int(cap), clock
        self.data, self.lock = OrderedDict(), threading.Lock()

    def get(self, key):
        now = self.clock()
        with self.lock:
            hit = self.data.get(key)
            if hit is None:
                return False, None
            if now - hit[0] >= hit[2]:
                self.data.pop(key, None)
                return False, None
            return True, hit[1]

    def put(self, key, value, ttl=TTL):
        now = self.clock()
        with self.lock:
            for k in [k for k, v in self.data.items() if now - v[0] >= v[2]]:
                self.data.pop(k, None)
            self.data.pop(key, None)
            self.data[key] = (now, value, ttl)
            while len(self.data) > self.cap:
                self.data.popitem(last=False)

    def clear(self):
        with self.lock:
            self.data.clear()

    def __len__(self):
        return len(self.data)


_CACHE = _Cache()


def fetch_recent_sog(pid, season, slate_day, getter=None, timeout=6, cache=None):
    """Last <=5 games before the slate for one player, or None when unavailable. Never raises."""
    cache = _CACHE if cache is None else cache
    key = (pid_key(pid), str(season), str(slate_day)[:10])
    try:
        ok, val = cache.get(key)
        if ok:
            return val
        if getter is None:
            import requests
            getter = requests.get
        import v55_state
        log = v55_state.fetch_game_log(int(key[0]), season, getter, timeout=timeout, last=None)
        val = recent_games(log, slate_day)
        cache.put(key, val, TTL)
        return val
    except Exception:
        try:
            cache.put(key, None, FAIL_TTL)
        except Exception:
            pass
        return None


def fetch_recent_sog_batch(player_ids, season, slate_day, max_workers=8, getter=None, timeout=6, cache=None):
    """{pid: games | None} for the given player IDs (deduplicated), fetched in parallel. Never raises."""
    ids = list(dict.fromkeys(pid_key(p) for p in player_ids or [] if pid_key(p)))
    if not ids:
        return {}
    out = {}
    try:
        with ThreadPoolExecutor(max_workers=max(1, min(int(max_workers), len(ids)))) as pool:
            futs = {p: pool.submit(fetch_recent_sog, p, season, slate_day, getter, timeout, cache) for p in ids}
            for p, f in futs.items():
                try:
                    out[p] = f.result()
                except Exception:
                    out[p] = None
    except Exception:
        for p in ids:
            out.setdefault(p, None)
    return out


# ------------------------------------------------------------------------------------------------- effort meter
def gauge_fill(ratio):
    """0.5x season -> 10%, 1.0x -> 55%, 1.5x+ -> 100% (linear, clamped)."""
    return max(10.0, min(100.0, 10.0 + (ratio - 0.5) * 90.0))


def compute_effort_meter(games, season_sog):
    """-> dict(tier, label, icon, l5_avg, season, delta, pct, fill, n). Pure."""
    shots = [(_num(g.get('shots')) or 0.0) if isinstance(g, dict) else (_num(g) or 0.0) for g in (games or [])]
    season = _num(season_sog)
    n = len(shots)
    l5 = sum(shots) / n if n else None
    res = {'tier': 'none', 'n': n, 'l5_avg': l5, 'season': season, 'delta': None, 'pct': None, 'fill': None}
    if n >= MIN_GAMES and season is not None and season >= MIN_SEASON:
        delta = l5 - season
        pct = delta / season
        if pct >= PCT - 1e-9 and delta >= ABS - 1e-9:
            tier = 'heat'
        elif pct <= -PCT + 1e-9 and -delta >= ABS - 1e-9:
            tier = 'cool'
        else:
            tier = 'steady'
        res.update(tier=tier, delta=delta, pct=pct, fill=gauge_fill(l5 / season))
    icon, label = TIERS[res['tier']]
    res.update(icon=icon, label=label)
    return res


def season_rate(row):
    """Season SOG/G from a rankings row: 'Season SOG/G', else 'Season SOG' / 'Prior GP'. None when unknown."""
    if row is None:
        return None
    get = row.get if hasattr(row, 'get') else (lambda k, d=None: d)
    v = _num(get('Season SOG/G'))
    if v is None:
        sog, gp = _num(get('Season SOG')), _num(get('Prior GP'))
        if sog is not None and gp:
            v = sog / gp
    return v


# ------------------------------------------------------------------------------------------------- rendering
def _e(v):
    return _html.escape(str(v if v is not None else ''))


def strip_html(games):
    """'Last 5 SOG (oldest → newest): ANA 3⚽ · ...' or the unavailable fallback. games=None -> unavailable."""
    if not games:
        return ('<div class="npr-sog none"><span class="sog-l">Last 5 SOG:</span> '
                '<span class="sog-na">recent shots unavailable</span></div>')
    cells = []
    for g in games:
        opp, hr, s, gl = _e(g.get('opp')), g.get('home_road'), _int(g.get('shots')), _int(g.get('goals'))
        pre = '<em class="rd" title="Road game">@</em>' if hr == 'R' else ''
        goal = '<em class="gl" title="Scored a goal">⚽</em>' if gl else ''
        ha = 'road' if hr == 'R' else 'home' if hr == 'H' else 'vs'
        where = f'{ha} vs {opp}' if ha != 'vs' else f'vs {opp}'
        cells.append(f'<span class="sg{" scored" if gl else ""}" title="{_e(g.get("date"))} · {where}: {s} SOG, {gl} G">'
                     f'{pre}<small>{opp}</small> <b>{s}</b>{goal}</span>')
    avg = sum(_int(g.get('shots')) for g in games) / len(games)
    n = len(games)
    label = f'Last {n} SOG' if n != LAST_N else 'Last 5 SOG'
    return (f'<div class="npr-sog"><span class="sog-l">{label} <i>(oldest → newest)</i>:</span><span class="sog-c">'
            + '<i class="dot">·</i>'.join(cells) + f'</span><span class="sog-avg">avg <b>{avg:.1f}</b></span></div>')


def _spark(games, season):
    if not games:
        return '<span class="em-spark empty" aria-hidden="true"></span>'
    shots = [_int(g.get('shots')) for g in games]
    top = max([6] + shots + ([season * 1.5] if season else []))
    bars = ''.join(f'<i class="sb{" goal" if _int(g.get("goals")) else ""}" style="height:{max(8, round(100 * s / top))}%" '
                   f'title="{_e(g.get("opp"))}: {s} SOG"></i>' for g, s in zip(games, shots))
    line = (f'<u class="sb-season" style="bottom:{min(100, 100 * season / top):.1f}%" title="Season avg {season:.2f}"></u>'
            if season else '')
    return f'<span class="em-spark" aria-label="Shots per game, last {len(games)}">{line}{bars}</span>'


def meter_html(games, season_sog):
    m = compute_effort_meter(games, season_sog)
    t = m['tier']
    sog_attr = ','.join(str(_int(g.get('shots')) if isinstance(g, dict) else _int(g)) for g in (games or []))
    seas_attr = '' if m['season'] is None else f'{m["season"]:.2f}'
    pill = f'<span class="em-pill">{(m["icon"] + " ") if m["icon"] else ""}{_e(m["label"])}</span>'
    if t == 'none':
        gauge = f'<span class="em-gauge none"><i class="em-tick" style="left:{TICK_PCT:.0f}%"></i></span>'
        rest = '<span class="em-delta">not enough recent shots data</span>'
        spark = _spark(games, None)
    else:
        gauge = (f'<span class="em-gauge"><i class="em-fill" style="width:{m["fill"]:.1f}%"></i>'
                 f'<i class="em-tick" style="left:{TICK_PCT:.0f}%" title="1.0× season pace"></i></span>')
        pct = m['pct'] * 100
        sign = '+' if pct >= 0 else '−'
        rest = (f'<span class="em-delta">{sign}{abs(pct):.0f}% vs season</span>'
                f'<span class="em-vals">L5 <b>{m["l5_avg"]:.2f}</b> · season <b>{m["season"]:.2f}</b> SOG/G</span>')
        spark = _spark(games, m['season'])
    return (f'<div class="npr-effort em-{t}" data-sog="{sog_attr}" data-season-sog="{seas_attr}" '
            f'title="Effort Meter: last-5 shots per game vs season shots per game (display only)">'
            f'<span class="em-l">Effort</span>{gauge}{spark}{pill}{rest}</div>')


def season_map(rankings):
    """{pid: season SOG/G} from a rankings DataFrame / list of row dicts (first row per player wins). Never raises."""
    out = {}
    try:
        rows = rankings.to_dict('records') if hasattr(rankings, 'to_dict') else list(rankings or [])
        for r in rows:
            if isinstance(r, dict):
                out.setdefault(pid_key(r.get('Player ID')), season_rate(r))
    except Exception:
        pass
    return out


def prefetch(player_ids, rankings, season, slate_day, getter=None, max_workers=8, cache=None):
    """{'games': {pid: [...] | None}, 'season': {pid: rate}} for any tab. Shares the module cache with the Numbers By Game
    rows, so a player already fetched there (same season + slate day) costs no second request. Never raises."""
    try:
        games = fetch_recent_sog_batch(player_ids, season, slate_day, max_workers=max_workers, getter=getter, cache=cache)
    except Exception:
        games = {}
    return {'games': games, 'season': season_map(rankings)}


def pdo_meter_html(pid, recent):
    """V8.6 puck-drop overlap card: the same Effort Meter (gauge + sparkline + tier pill) for one player.
    recent=None -> '' (feature off, card unchanged). A missing player / failed fetch renders the 'No trend' meter."""
    if recent is None:
        return ''
    k = pid_key(pid)
    return meter_html((recent.get('games') or {}).get(k), (recent.get('season') or {}).get(k))


def row_html(games, season_sog):
    """Strip + meter for one Numbers row."""
    return strip_html(games) + meter_html(games, season_sog)
