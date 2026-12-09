"""V7.4 Prediction Models tab: 'Two-Goal Watch' (display only; nothing here feeds the model, the NP ranks, the parlay,
the accuracy card or any frozen log).

A transparent HEURISTIC watch list of tonight's skaters most set up for a 2+ goal night. It is NOT a calibrated
probability. Five signals per skater, each normalized to 0..1, then a weighted sum (x 100 on screen):

  signal   value shown                    normalization (0..1)                                     source
  volume   SOG per game                   (blend - 1.0) / (5.0 - 1.0), clamped -> saturates at 5+  game log (season, shrunk with
                                          blend = 0.5 x L10 + 0.5 x shrunk season                   5 ghost games at 2.0) + L10;
                                                                                                    fallback rankings 'Shots/G L10'
  pp       PP TOI per game + PP1 role     0.8 x min(1, PP TOI/g / 3:00) + 0.2 x PP1                 situational_v58 context
                                          PP1 = top PP1_SIZE PP TOI/g on his team (>= 1:00/g)        (NHL stats skater/powerplay)
  multi    2+ goal games this season      shrunk rate (n + 20 x 0.03) / (GP + 20) / 0.15, clamped   player game log (new pull)
  streak   goals in his last 3 games      min(G, 3) / 3                                             player game log (new pull)
  h2h      G / SOG / multi-goal games     neutral 0.5 below H2H_MIN_SOG; else 0.5 + 0.5 x           goalie_pos_v59 (per-goalie
           vs tonight's listed starter    clamp(shrunk ratio - 1, -1, 1) x min(1, SOG / 20)           per-shooter PBP counts, all
                                          + 0.1 per multi-goal game vs him, clamped                  clubs, this + last season)

Missing signal -> NEUTRAL (0.5) and flagged 'missing' (never zero, so a data gap cannot sink a player).
Weights (WEIGHTS) are the defaults below; volume and power-play role dominate because they are the most stable drivers
of goal volume; multi-goal history next; streak and H2H get the least (short streaks and shooter-vs-goalie samples
are mostly noise).

PP / season numbers: situational_v58's context is reused for the listed starters, but its stats-API report is fetched
with one request per report and the NHL stats API now caps a response at 100 rows (of ~800 skaters), so most skaters
were missing. fetch_skaters pages through skater/summary + skater/powerplay (sort=playerId, 100 per page, ~18
requests, cached 6 h in the tab) and with_skaters merges that over the context.

Cost control: the per-player game log is fetched only for the POOL_N best skaters by a cheap pre-score (volume + PP),
disk-cached per slate day (data/twogoal_cache, so >= 6 h) and wrapped in a 6 h st.cache_data in the tab; the goalie
history reuses the app's cached goalie_pos_v59 loads (shared with Home / Matchup) for at most MAX_H2H_GOALIES goalies
faced by the H2H_POOL best candidates. Pure functions; network only through the injected getter / loader. Never raises.
"""
from __future__ import annotations

import html as _html
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# ---- configurable constants (documented defaults) ---------------------------------------------------------------------
WEIGHTS = {'volume': 0.32, 'pp': 0.24, 'multi': 0.18, 'streak': 0.13, 'h2h': 0.13}
SIGNALS = ('volume', 'pp', 'multi', 'streak', 'h2h')
NEUTRAL = 0.5

SOG_FLOOR, SOG_CAP = 1.0, 5.0          # volume: 0 at <= 1.0 SOG/g, 1 at >= 5.0 (the 5+ sweet spot)
SOG_PRIOR, SOG_GHOST_GP = 2.0, 5       # season SOG/g shrunk toward 2.0 with 5 ghost games
L10_SHARE = 0.5
PP_TOI_CAP_MIN = 3.0                   # PP TOI/g saturates at 3:00
PP_ROLE_SHARE = 0.2                    # PP1 bonus share of the PP signal
PP1_SIZE, PP1_MIN_TOI = 5, 1.0         # top 5 PP TOI/g on his team with >= 1:00/g = PP1
PP2_MIN_TOI = 0.75                     # else >= 0:45/g = PP2, below = no regular PP role
MULTI_PRIOR, MULTI_GHOST_GP, MULTI_RATE_CAP = 0.03, 20, 0.15   # ~3% of skater games are 2+ goals; 1 in ~7 = elite
STREAK_N, STREAK_CAP = 3, 3
H2H_MIN_SOG, H2H_FULL_SOG = 5, 20      # under 5 SOG vs him = neutral; full confidence at 20 SOG
H2H_MULTI_BONUS = 0.10
TOP_N, POOL_N, H2H_POOL, MAX_H2H_GOALIES = 10, 40, 15, 6

API = 'https://api-web.nhle.com/v1/'
CACHE_DIR = Path(os.environ.get('PLAYBOOK_TWOGOAL_CACHE', Path(__file__).resolve().parent / 'data' / 'twogoal_cache'))
CACHE_CAP_BYTES = 3 * 1024 * 1024
CAPTION = ('Heuristic watch list, not a calibrated probability: a weighted 0–100 blend of shot volume, power-play role, '
           '2-goal games this season, goals in the last 3 and history vs tonight’s listed goalie. Missing data counts as '
           'neutral (shown as n/a).')


def _e(v):
    return _html.escape(str(v if v is not None else ''), quote=True)


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _pid(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def mmss(minutes):
    s = int(round((minutes or 0) * 60))
    return f'{s // 60}:{s % 60:02d}'


# ---- game log (new pull: api-web player/{id}/game-log/{season}/2, disk-cached per slate day) ---------------------------
def parse_game_log(payload, day):
    """NHL game log -> [{'game_id','date','goals','shots'}] strictly before ``day``, oldest first, deduped."""
    out, seen = [], set()
    for g in (payload or {}).get('gameLog') or []:
        try:
            gid, d = int(g['gameId']), str(g.get('gameDate') or '')
            goals, shots = int(g.get('goals') or 0), int(g.get('shots') or 0)
        except (KeyError, TypeError, ValueError):
            continue
        if not d or d >= str(day) or gid in seen or goals < 0 or shots < 0:
            continue
        seen.add(gid)
        row = {'game_id': gid, 'date': d, 'goals': goals, 'shots': shots}
        raw_toi = str(g.get('toi') or '')
        if ':' in raw_toi:
            minutes, seconds = raw_toi.split(':', 1)
            if minutes.isdecimal() and seconds.isdecimal() and int(seconds) < 60:
                row['toi_seconds'] = 60 * int(minutes) + int(seconds)
        out.append(row)
    return sorted(out, key=lambda r: (r['date'], r['game_id']))


def _read(p):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _write(p, obj):
    try:
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        Path(p).write_text(json.dumps(obj, separators=(',', ':')), encoding='utf-8')
    except OSError:
        pass


def game_log(pid, season, day, getter, root=None, timeout=12):
    """(games or None, error or None). Disk cache per (player, season, slate day): the log only holds games before the
    day, so one fetch serves the whole slate day. Never raises."""
    p = Path(root or CACHE_DIR) / f'glog_{int(pid)}_{season}_{day}.json'
    got = _read(p)
    if isinstance(got, list):
        return got, None
    try:
        r = getter(f'{API}player/{int(pid)}/game-log/{season}/2', timeout=timeout)
        r.raise_for_status()
        got = parse_game_log(r.json(), day)
    except Exception as exc:
        return None, f'game log {pid}: {type(exc).__name__}'
    _write(p, got)
    return got, None


def game_logs(pids, season, day, getter, root=None, workers=8):
    """{pid: games} for the pool (parallel; failures -> missing entries + errors). Never raises."""
    pids = [p for p in dict.fromkeys(_pid(x) for x in pids or ()) if p]
    out, errors = {}, []
    if not pids:
        return out, errors
    try:
        with ThreadPoolExecutor(max(1, min(workers, len(pids)))) as ex:
            res = list(ex.map(lambda p: game_log(p, season, day, getter, root), pids))
    except Exception as exc:
        return out, [f'game logs: {type(exc).__name__}']
    for p, (g, err) in zip(pids, res):
        if g is not None:
            out[p] = g
        if err:
            errors.append(err)
    try:
        import h2h_v56 as h2h
        h2h.prune(root or CACHE_DIR, CACHE_CAP_BYTES)
    except Exception:
        pass
    return out, errors


def log_stats(games):
    """Game log -> {'gp','shots','goals','l10_spg','multi','l3_goals','l3_gp'} (None when no games)."""
    games = list(games or [])
    if not games:
        return None
    l10 = games[-10:]
    l3 = games[-STREAK_N:]
    return {'gp': len(games), 'shots': sum(g['shots'] for g in games), 'goals': sum(g['goals'] for g in games),
            'l10_spg': sum(g['shots'] for g in l10) / len(l10), 'multi': sum(1 for g in games if g['goals'] >= 2),
            'l3_goals': sum(g['goals'] for g in l3), 'l3_gp': len(l3)}


# ---- PP / season report (NHL stats API, PAGINATED: the API now returns at most 100 rows per request) --------------------
STATS = 'https://api.nhle.com/stats/rest/en'
PAGE, MAX_PAGES = 100, 30


def _paged(path, day, season, getter):
    rows, start, total = [], 0, None
    exp = f'gameTypeId=2 and seasonId<={season} and seasonId>={season} and gameDate<"{day}"'
    for _ in range(MAX_PAGES):
        payload = getter(f'{STATS}/{path}', {'isAggregate': 'false', 'isGame': 'false', 'limit': PAGE, 'start': start,
                                              'sort': 'playerId', 'cayenneExp': exp}) or {}
        got = payload.get('data') or []
        rows += got
        total = payload.get('total', total)
        start += len(got)
        if len(got) < PAGE or (total is not None and start >= int(total)):
            break
    return rows


def fetch_skaters(day, season, getter=None):
    """Every skater's season GP / SOG / PP TOI before ``day`` (skater/summary + skater/powerplay, all pages) in the
    situational_v58.parse_skaters shape. Returns (skaters, errors). Never raises."""
    import situational_v58 as sit
    if getter is None:
        import requests

        def getter(url, params=None):
            r = requests.get(url, params=params, timeout=20, headers={'User-Agent': 'NULL-NHL-V7.4'})
            r.raise_for_status()
            return r.json()
    got, errors = {}, []
    for key in ('summary', 'powerplay'):
        try:
            got[key] = _paged(f'skater/{key}', day, season, getter)
        except Exception as exc:
            got[key] = []
            errors.append(f'{key}: {type(exc).__name__}')
    return sit.parse_skaters(got['summary'], got['powerplay']), errors


def with_skaters(ctx, skaters):
    """ctx with the full paginated skater report merged over its own (the app's 100-row-capped one)."""
    ctx = dict(ctx or {})
    merged = dict(ctx.get('skaters') or {})
    for pid, rec in (skaters or {}).items():
        base = dict(merged.get(pid) or {})
        base.update({k: v for k, v in rec.items() if v is not None})
        merged[pid] = base
    ctx['skaters'] = merged
    return ctx


# ---- signals -------------------------------------------------------------------------------------------------------------
def _sig(score, value, label, missing=False, note=''):
    return {'score': NEUTRAL if missing else clamp(score), 'value': value, 'label': label, 'missing': bool(missing), 'note': note}


def volume_signal(stats=None, row=None, sk=None):
    """SOG/game: 0.5 x L10 + 0.5 x shrunk season (game log); else rankings L10 / stats-API season. 5+ saturates."""
    l10 = season_shrunk = None
    src = 'game log'
    if stats and stats.get('gp'):
        l10 = stats['l10_spg']
        season_shrunk = (stats['shots'] + SOG_GHOST_GP * SOG_PRIOR) / (stats['gp'] + SOG_GHOST_GP)
    else:
        l10 = _f((row or {}).get('Shots/G L10'))
        gp, shots = _f((sk or {}).get('gp')), _f((sk or {}).get('shots'))
        if gp and shots is not None:
            season_shrunk = (shots + SOG_GHOST_GP * SOG_PRIOR) / (gp + SOG_GHOST_GP)
        src = 'rankings / stats API'
    parts = [x for x in (l10, season_shrunk) if x is not None]
    if not parts:
        return _sig(NEUTRAL, None, 'SOG/g n/a', missing=True, note='no shot data')
    spg = (L10_SHARE * l10 + (1 - L10_SHARE) * season_shrunk) if len(parts) == 2 else parts[0]
    return _sig((spg - SOG_FLOOR) / (SOG_CAP - SOG_FLOOR), round(spg, 2), f'{spg:.1f} SOG/g',
                note=f'{src}: L10 {l10 if l10 is None else round(l10, 2)}, season (shrunk) '
                     f'{season_shrunk if season_shrunk is None else round(season_shrunk, 2)}')


def pp_roles(rows, skaters):
    """{pid: (pp_toi_per_game_min, rank_on_team)} from the situational context, ranked within each team in ``rows``."""
    by_team = {}
    for r in rows or []:
        pid = _pid(r.get('Player ID'))
        sk = (skaters or {}).get(pid) if pid is not None else None
        gp, toi = _f((sk or {}).get('gp')), _f((sk or {}).get('pp_toi_min'))
        if not sk or not gp or toi is None:
            continue
        by_team.setdefault(str(r.get('Team') or ''), []).append((toi / gp, pid))
    out = {}
    for lst in by_team.values():
        lst.sort(key=lambda t: (-t[0], t[1]))
        for i, (pg, pid) in enumerate(lst, 1):
            out[pid] = (pg, i)
    return out


def pp_signal(role):
    """role = (PP TOI/g in minutes, PP TOI rank on his team) or None."""
    if not role:
        return _sig(NEUTRAL, None, 'PP n/a', missing=True, note='no power-play report for him')
    pg, rank = role
    pp1 = rank <= PP1_SIZE and pg >= PP1_MIN_TOI
    unit = 'PP1' if pp1 else ('PP2' if pg >= PP2_MIN_TOI else 'no PP')
    score = (1 - PP_ROLE_SHARE) * min(1.0, pg / PP_TOI_CAP_MIN) + PP_ROLE_SHARE * pp1
    return _sig(score, {'toi_pg': round(pg, 2), 'rank': rank, 'unit': unit},
                f'{unit} {mmss(pg)}' if unit != 'no PP' else f'no PP ({mmss(pg)})', note=f'#{rank} PP TOI/g on his team')


def multi_signal(stats):
    if not stats or not stats.get('gp'):
        return _sig(NEUTRAL, None, '2-goal games n/a', missing=True, note='no game log')
    n, gp = stats['multi'], stats['gp']
    shrunk = (n + MULTI_GHOST_GP * MULTI_PRIOR) / (gp + MULTI_GHOST_GP)
    return _sig(shrunk / MULTI_RATE_CAP, {'multi': n, 'gp': gp}, f'{n}× 2-goal game{"s" if n != 1 else ""}',
                note=f'{n} in {gp} GP (shrunk rate {shrunk:.3f})')


def streak_signal(stats):
    if not stats or not stats.get('l3_gp'):
        return _sig(NEUTRAL, None, 'last 3 n/a', missing=True, note='no game log')
    g, n = stats['l3_goals'], stats['l3_gp']
    return _sig(min(g, STREAK_CAP) / STREAK_CAP, {'goals': g, 'games': n}, f'{g}G last {n}')


def h2h_signal(h, goalie_name='', pos=''):
    """h = {'shots','goals','multi'} vs tonight's goalie (goalie_pos_v59 shooter entry), {} = never shot on him, None = no
    goalie data. Shrunk goals/shot vs the league rate for his position (goalie_pos_v59.shrink_player)."""
    last = (str(goalie_name or '').split() or [''])[-1]
    if h is None:
        return _sig(NEUTRAL, None, f'H2H n/a' + (f' ({last})' if last else ''), missing=True,
                    note='no listed starter / goalie history not loaded')
    s, g, m = int(h.get('shots') or 0), int(h.get('goals') or 0), int(h.get('multi') or 0)
    label = f'{g}G on {last}' + (f' · {m} multi' if m else '') + f' ({s} SOG)'
    if s < H2H_MIN_SOG:
        return _sig(NEUTRAL, {'shots': s, 'goals': g, 'multi': m}, label, note=f'under {H2H_MIN_SOG} SOG vs him: neutral')
    import goalie_pos_v59 as gpos
    adj, p0 = gpos.shrink_player(g, s, pos)
    ratio = adj / p0 if p0 else 1.0
    conf = min(1.0, s / H2H_FULL_SOG)
    score = NEUTRAL + 0.5 * clamp(ratio - 1.0, -1.0, 1.0) * conf + H2H_MULTI_BONUS * m
    return _sig(score, {'shots': s, 'goals': g, 'multi': m, 'ratio': round(ratio, 3)}, label,
                note=f'shrunk {adj:.3f}/shot vs league {p0:.3f} (x{ratio:.2f}), confidence {conf:.2f}')


def combine(signals, weights=None):
    """Weighted sum of the 0..1 signal scores (missing = NEUTRAL), x 100. Weights are renormalized to sum 1."""
    w = dict(WEIGHTS if weights is None else weights)
    tot = sum(max(0.0, float(w.get(k, 0))) for k in SIGNALS) or 1.0
    return round(100.0 * sum(max(0.0, float(w.get(k, 0))) * (signals.get(k) or {'score': NEUTRAL})['score'] for k in SIGNALS) / tot, 1)


# ---- slate -----------------------------------------------------------------------------------------------------------------
def prescore(row, sk, role):
    """Cheap pool pick (no game log yet): volume + PP from data the app already has."""
    sig = {'volume': volume_signal(None, row, sk), 'pp': pp_signal(role)}
    return combine(sig, {'volume': WEIGHTS['volume'], 'pp': WEIGHTS['pp']}) - (5 if sig['volume']['missing'] else 0)


def starters_for(rows, ctx, goalie_rows=None):
    """{(team, opp): {'id','name','status'}} = the opponent's listed starter (the same source the model uses)."""
    import goalie_weak_v59 as gweak
    import situational_v58 as sit
    out = {}
    for r in rows or []:
        key = (str(r.get('Team') or ''), str(r.get('Opponent') or ''))
        if key in out or not all(key):
            continue
        try:
            st = sit.starter_for(ctx, *key)
            out[key] = gweak.starter_goalie(dict(st, team=st.get('team') or key[1]), goalie_rows or (ctx or {}).get('goalies')) if st else None
        except Exception:
            out[key] = None
    return out


def build(rows, ctx=None, logs=None, goalie_loader=None, goalie_rows=None, top=TOP_N, weights=None, pool_ids=None):
    """Tonight's rankings rows (+ situational context, {pid: game log}, goalie_pos loader) -> ranked watch rows.

    Row: rank, pid, name, team, opp, pos, goalie {'id','name','status'} | None, score, signals {name: sig}, missing [names].
    ``goalie_loader(goalie_id)`` -> goalie_pos_v59.load() output; called for at most MAX_H2H_GOALIES goalies (those faced by
    the H2H_POOL best candidates). ``pool_ids``: only these players are ranked (the game-log pool, so nobody outside it
    rides on neutral multi / streak values). A player with no shot data at all is not listed. Never raises."""
    ctx = ctx or {}
    pool_ids = None if pool_ids is None else {_pid(x) for x in pool_ids}
    skaters = ctx.get('skaters') or {}
    roles = pp_roles(rows, skaters)
    logs = logs or {}
    cands = []
    for r in rows or []:
        pid = _pid(r.get('Player ID'))
        if pid is None or str(r.get('Position') or '').upper() == 'G' or not r.get('Team'):
            continue
        if pool_ids is not None and pid not in pool_ids:
            continue
        try:
            stats = log_stats(logs.get(pid))
            sig = {'volume': volume_signal(stats, r, skaters.get(pid)), 'pp': pp_signal(roles.get(pid)),
                   'multi': multi_signal(stats), 'streak': streak_signal(stats), 'h2h': h2h_signal(None)}
        except Exception:
            continue
        if sig['volume']['missing']:
            continue
        cands.append({'pid': pid, 'name': str(r.get('Player') or f'#{pid}'), 'team': str(r.get('Team') or ''),
                      'opp': str(r.get('Opponent') or ''), 'pos': str(r.get('Position') or '').upper()[:1], 'goalie': None,
                      'signals': sig})
    for c in cands:
        c['score'] = combine(c['signals'], weights)
    cands.sort(key=lambda c: (-c['score'], c['name']))
    starters = starters_for([{'Team': c['team'], 'Opponent': c['opp']} for c in cands[:H2H_POOL]], ctx, goalie_rows)
    loaded = {}
    for c in cands[:H2H_POOL]:
        g = starters.get((c['team'], c['opp']))
        c['goalie'] = g
        if not g:
            c['signals']['h2h'] = h2h_signal(None)
            c['signals']['h2h']['note'] = 'no listed starter for tonight'
            continue
        gid = int(g['id'])
        if gid not in loaded:
            data = None
            if goalie_loader is not None and len(loaded) < MAX_H2H_GOALIES:
                try:
                    data = goalie_loader(gid)
                except Exception:
                    data = None
            loaded[gid] = data if (data or {}).get('detail_games') else None
        data = loaded[gid]
        if data is None:
            c['signals']['h2h'] = h2h_signal(None, g.get('name'))
            continue
        h = (data.get('shooters') or {}).get(c['pid']) or (data.get('shooters') or {}).get(str(c['pid'])) or {}
        c['signals']['h2h'] = h2h_signal(h, g.get('name'), c['pos'])
        c['score'] = combine(c['signals'], weights)
    cands.sort(key=lambda c: (-c['score'], c['name']))
    out = cands[:top]
    for i, c in enumerate(out, 1):
        c['rank'] = i
        c['missing'] = [k for k in SIGNALS if c['signals'][k]['missing']]
    return out


def pool(rows, ctx=None, n=POOL_N):
    """Player IDs worth a game-log pull (the n best by prescore)."""
    skaters = (ctx or {}).get('skaters') or {}
    roles = pp_roles(rows, skaters)
    scored = []
    for r in rows or []:
        pid = _pid(r.get('Player ID'))
        if pid is None or str(r.get('Position') or '').upper() == 'G':
            continue
        try:
            scored.append((prescore(r, skaters.get(pid), roles.get(pid)), pid))
        except Exception:
            continue
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [pid for _, pid in scored[:n]]


# ---- render ----------------------------------------------------------------------------------------------------------------
CHIP_ORDER = (('volume', 'Volume'), ('pp', 'Power play'), ('multi', '2-goal games'), ('streak', 'Streak'), ('h2h', 'vs goalie'))


def _css():
    try:
        return (Path(__file__).resolve().parent / 'assets' / 'twogoal.css').read_text(encoding='utf-8')
    except OSError:
        return ''


def _chip(key, label, sig):
    cls = 'tgc miss' if sig['missing'] else ('tgc hi' if sig['score'] >= 0.75 else 'tgc')
    tip = f'{label}: {sig["label"]} · signal {sig["score"]:.2f}/1 (weight {WEIGHTS[key]:.2f})' + (f' · {sig["note"]}' if sig.get('note') else '')
    return (f'<li class="{cls}" data-sig="{key}" title="{_e(tip)}"><span class="tgk">{_e(label)}</span>'
            f'<span class="tgv">{_e(sig["label"])}</span></li>')


def row_html(c):
    g = c.get('goalie') or {}
    vs = f'vs {c["opp"]}' + (f' · {g.get("name")} ({str(g.get("status") or "").title()})' if g.get('name') else ' · goalie TBD')
    miss = f'<span class="tgm">missing: {_e(", ".join(c["missing"]))} (neutral)</span>' if c.get('missing') else ''
    return (f'<li class="tgr"><div class="tgh"><span class="tgn">{c["rank"]}</span><div class="tgp"><b>{_e(c["name"])}</b>'
            f'<span class="tgt">{_e(c["team"])} {_e(vs)}</span>{miss}</div>'
            f'<span class="tgs" title="Combined heuristic score 0–100">{c["score"]:.0f}</span></div>'
            f'<ul class="tgchips">{"".join(_chip(k, lbl, c["signals"][k]) for k, lbl in CHIP_ORDER)}</ul></li>')


def section_html(rows, status=''):
    """The Two-Goal Watch card (HTML fragment for v55_ui.html_block)."""
    body = (f'<ol class="tgl">{"".join(row_html(c) for c in rows)}</ol>' if rows
            else f'<p class="tgx">{_e(status or "No skaters on tonight’s slate yet.")}</p>')
    w = ' · '.join(f'{lbl} {WEIGHTS[k] * 100:.0f}%' for k, lbl in CHIP_ORDER)
    return (f'<style>{_css()}</style><section class="tgw" aria-label="Two-Goal Watch"><h4>🎯🎯 Two-Goal Watch</h4>'
            f'<p class="tgcap">{_e(CAPTION)}</p>{body}<p class="tgx">Weights: {_e(w)}. {_e(status)}</p></section>')
