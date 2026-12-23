"""V6.3 Paper log (t251u): engine chance vs no-vig price for every pre-game skater, frozen at puck drop, scored after.

PAPER ONLY. No bet placement, no stakes, no Kelly, no numerology. Never feeds the Model / NP / engine / accuracy logs.

What one workflow run does (``python paper_log_v63.py update``, a non-fatal step in precompute.yml, every 30 min
plus the extra late-morning / afternoon / early-evening crons):
  * Window: every not-yet-started game on today's Eastern slate (no 3-hour gate). The first scan's price is 'open'
    (its scan timestamp is stored); each later pre-game scan replaces 'close'; a game is frozen once it starts.
  * Credit guard: the same game is not re-fetched within MIN_GAP_MIN (75 min), except one final scan allowed once
    the start is inside FINAL_WINDOW_MIN (45 min). When no game is due, no PropLine request is sent.
  * Engine: scorer_patterns_v62 (build_patterns -> tonight_rows -> update_tonight -> predict), the same chain as the
    EdgeLab tab; the app Model input comes from tonight's frozen accuracy_v58 entry (no Streamlit state in Actions).
  * Prices (V6.8): PropLine anytime goal (market player_goals, kept internally as player_goal_scorer_anytime) through
    odds_api_v45.fetch_odds: ONE bulk request covers every game, every book PropLine carries (PAPER_ODDS_BOOKMAKERS
    narrows the books). Key: the PROPLINE_API_KEY Actions secret. When it is missing, on any feed error
    (401/403/429/timeout) or when the workflow's daily budget guard says stop, the free ESPN DraftKings props
    (odds_scorers_v59.fetch_espn, one book). Rows are aggregated by odds_scorers_v59.aggregate (fair = median of
    implied x FAIR_FACTOR 0.86 across books).
  * Request budget: 1 request per scan that has a due game. propline_api_v68.WorkflowBudget (snapshots/propline/
    budget.json, shared with the first-goal log) caps the workflow at PROPLINE_WORKFLOW_DAILY_CAP (default 250)
    requests per UTC day and stops when PropLine reports fewer than PROPLINE_WORKFLOW_RESERVE (default 100) left, so
    the app keeps its share of the free 1,000/day. Typical night: ~10-20 paper requests.
  * Flags: 'few' (< MIN_BOOKS books), 'disc' (odds_board_v61.flag(spread_cents) == 'disc'), 'stale' (newest provider
    update older than STALE_MIN before the scan).
  * Injured players (storylines_v58.injured_players, ESPN injuries feed) are dropped before anything is logged; a
    player who turns up injured before his game starts is removed again.
  * Closing price: the latest observation taken before the game's start. Once a game has started its players are frozen
    ('closed') and never rewritten.
  * Results: once a logged game is final, res = 1 (1+ non-shootout goal), 0, or 'void' (not in the boxscore = did not play),
    from accuracy_v58.results_from_score + the game boxscore (official NHL api-web).
Store: snapshots/paper/<day>.json (upserted every run, compact arrays; column names in rec['cols']). backtest() reads a date range of those files.
"""
from __future__ import annotations

import base64
import json
import zlib
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import accuracy_v58 as acc
import odds_scorers_v59 as oddsc

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get('PLAYBOOK_PAPER_DIR') or HERE / 'snapshots' / 'paper')   # env override: tests only
SCHEMA = 1
MARKET = 'player_goal_scorer_anytime'
WINDOW_H = None             # kept as a name so older tests/comments can refer to the retired 3-hour gate
MIN_GAP_MIN = 75            # do not re-fetch a game within this many minutes
FINAL_WINDOW_MIN = 45       # one extra scan is allowed once puck drop is this close
MIN_BOOKS = 3
STALE_MIN = 60
CLOSE_GAP_MIN = 45      # a "closing" price taken more than 45 min before puck drop is not a true close (backtest flag)
KEEP_DAYS = 180
RESULT_DAYS = 3         # look back this many days for games still waiting on a result
MAX_BYTES = 95 * 1024
CONF = {'few': 0.5, 'disc': 0.75, 'stale': 0.75}   # confidence multiplier per flag (product); edge x confidence = rank score
FLAG_LABEL = {'few': f'<{MIN_BOOKS} books', 'disc': 'Books disagree', 'stale': 'Stale price'}
# Older scans used the generic 'api' label, including before the PropLine switch.
SRC_API, SRC_ESPN = 'propline', 'espn'
METHOD = ('paper v1: engine = scorer_patterns_v62 pre-game chance; fair = median(implied x 0.86) across books '
          '(odds_scorers_v59); edge = engine - fair; close = last pre-puck-drop scan; res from NHL score + boxscore')
CAVEAT = ('Paper log only: no bets are placed and no stakes are suggested. The engine was tuned for ranking (AUC), not '
          'checked against prices yet; this log exists to test whether its edges are real. Fair % uses a fixed 0.86 '
          'margin because the anytime market only posts “Yes” prices.')
_NAME = re.compile(r'^(\d{4}-\d{2}-\d{2})\.json$')


def _now(now=None):
    now = now or datetime.now(timezone.utc)
    return now if now.tzinfo else now.replace(tzinfo=timezone.utc)


def _z(t):
    return t.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%MZ') if t else ''


def _r(x, nd=4):
    return None if x is None else round(float(x), nd)


# ------------------------------------------------------------------------------------------------ compact store
# One file per night must stay under the repo's 100 KB rule with ~700 skaters on a 16-game slate, so rows are arrays.
# expand() turns a stored player back into a plain dict; every reader below goes through it.
P_COLS = ('name', 'team', 'pos', 'eng', 'mdl', 'open', 'close', 'res')
OPEN_COLS = ('scan', 'fair', 'best_odds')
CLOSE_COLS = ('scan', 'fair', 'best_odds', 'book', 'n_books', 'spread_cents', 'age_min', 'flags')
FLAG_CODE = {'few': 'f', 'disc': 'd', 'stale': 's'}
_CODE_FLAG = {v: k for k, v in FLAG_CODE.items()}
P = {k: i for i, k in enumerate(P_COLS)}


def book_code(rec, name):
    """Short code for a book name (odds_scorers_v59.BOOK_SHORT, else the name); legend kept in rec['books']."""
    code = oddsc.BOOK_SHORT.get(name, name)
    rec.setdefault('books', {})[code] = name
    return code


def obs(rec, row, scan_i, at, stale_min=STALE_MIN):
    """odds_scorers_v59.aggregate row -> (open list, close list) in OPEN_COLS / CLOSE_COLS order."""
    import odds_board_v61 as ob
    prices = list((row.get('books') or {}).values())
    n = int(row.get('n_books') or len(prices))
    spread = ob.spread_cents(prices)
    flags = []
    if n < MIN_BOOKS:
        flags.append('few')
    if ob.flag(spread, n) == 'disc':
        flags.append('disc')
    up = acc._iso(row.get('updated'))
    age = None if up is None else max(0, int((at - up).total_seconds() // 60))
    if age is None or age > stale_min:
        flags.append('stale')
    best = row.get('best') or {}
    fair, odds = _r(row.get('consensus')), oddsc.parse_american(best.get('american'))
    return ([scan_i, fair, odds],
            [scan_i, fair, odds, book_code(rec, best.get('book') or ''), n, spread, age, ''.join(FLAG_CODE[f] for f in flags)])


def _scan(rec, i):
    sc = rec.get('scans') or []
    return sc[i] if isinstance(i, int) and 0 <= i < len(sc) else ['', None]


def expand(rec, pid):
    """Stored player -> {'pid','name','team','pos','eng','mdl','gid','open','close','res'} (open / close as dicts with
    'at' + 'source' from the scan list, full book name, flag list)."""
    row = (rec.get('players') or {}).get(str(pid))
    if not row:
        return None
    p = dict(zip(P_COLS, row))
    p['pid'] = str(pid)
    p['gid'] = team_games(rec).get(p['team'])
    for k, cols in (('open', OPEN_COLS), ('close', CLOSE_COLS)):
        if p[k]:
            d = dict(zip(cols, p[k]))
            d['at'], d['source'] = _scan(rec, d['scan'])
            if 'flags' in d:
                d['flags'] = [_CODE_FLAG[c] for c in d['flags'] or '' if c in _CODE_FLAG]
                d['book'] = (rec.get('books') or {}).get(d['book'], d['book'])
            p[k] = d
    if p.get('close'):
        stored = (rec.get('book_prices') or {}).get(str(pid)) or {}
        p['close']['book_prices'] = {(rec.get('books') or {}).get(code, code): price
                                     for code, price in stored.items()}
        meta = (rec.get('ev_prices') or {}).get(str(pid)) or {}
        p['close']['ev_prices'] = {(rec.get('books') or {}).get(code, code): quote
                                   for code, quote in meta.items()}
    return p


def expanded(rec):
    return [expand(rec, k) for k in (rec.get('players') or {})]


def team_games(rec):
    return {t: gid for gid, m in (rec.get('games') or {}).items() for t in (m.get('away'), m.get('home')) if t}


def confidence(flags):
    c = 1.0
    for f in flags or ():
        c *= CONF.get(f, 1.0)
    return c


def edge_of(p):
    """Expanded player -> (edge, confidence, score) from the closing observation, or (None, 0, None) without a price."""
    o = p.get('close')
    if not o or o.get('fair') is None or p.get('eng') is None:
        return None, 0.0, None
    e = p['eng'] - o['fair']
    c = confidence(o['flags'])
    return e, c, e * c


# ------------------------------------------------------------------------------------------------ inputs
def open_games(snapshot, now):
    """Every not-yet-started snapshot game on this slate -> {gid: game dict}."""
    out = {}
    for g in (snapshot or {}).get('games') or []:
        t = acc._iso(g.get('Start (UTC)'))
        if not t or not g.get('Game ID') or str(g.get('Status') or '').upper() in ('LIVE', 'CRIT', 'OFF', 'FINAL', 'OVER'):
            continue
        if now < t:
            out[str(g['Game ID'])] = g
    return out


def window_games(snapshot, now, hours=None):
    """Backward-compatible alias: whole-day pre-game coverage (the 3-hour gate was removed)."""
    return open_games(snapshot, now)


def due_games(rec, games, now, min_gap=MIN_GAP_MIN, final_window=FINAL_WINDOW_MIN):
    """Subset of open games that should be fetched this run (credit guard).

    A game is due if it has never been scanned, or its last scan was at least `min_gap` minutes ago,
    or puck drop is inside `final_window` minutes and the last scan was from before that window.
    Closed games are never due.
    """
    out = {}
    meta = (rec or {}).get('games') or {}
    for gid, g in (games or {}).items():
        m = meta.get(gid) or {}
        if m.get('closed'):
            continue
        t = acc._iso(g.get('Start (UTC)') or m.get('start'))
        last = acc._iso(m.get('scanned_at'))
        if last is None:
            out[gid] = g
            continue
        gap_ok = (now - last).total_seconds() >= min_gap * 60
        in_final = bool(t) and 0 < (t - now).total_seconds() <= final_window * 60
        last_before_final = bool(t) and last < (t - timedelta(minutes=final_window))
        if gap_ok or (in_final and last_before_final):
            out[gid] = g
    return out


def injured_set(fetch=None, log=print):
    """{(norm name, team)} or None when the ESPN injury feed cannot be read (then nothing is dropped)."""
    try:
        import storylines_v58 as slx
        payload = fetch() if fetch else slx.espn_fetch('injuries')
        # An error object or malformed list is not a verified empty injury report.
        if not isinstance(payload, dict) or not isinstance(payload.get('injuries'), list):
            return None
        for team in payload['injuries']:
            if not isinstance(team, dict) or not isinstance(team.get('injuries'), list):
                return None
            for entry in team['injuries']:
                if not isinstance(entry, dict) or not isinstance(entry.get('athlete'), dict):
                    return None
                a = entry['athlete']
                if not slx.norm(a.get('displayName')) or not slx.espn_team((a.get('team') or {}).get('abbreviation')):
                    return None
        return slx.injured_players(payload) | slx.out_players(payload)
    except Exception as exc:
        log(f'paper: injury feed unavailable ({type(exc).__name__}); nothing dropped')
        return None


def is_injured(name, team, injured):
    import storylines_v58 as slx
    return bool(injured) and (slx.norm(name), str(team or '').upper()) in injured


def engine_rows(day, snapshot, patterns=None, feed=None, frozen=None):
    """scorer_patterns_v62 pre-game chances for tonight's slate -> {pid: row} (phase pregame only)."""
    import scorer_patterns_v62 as sp
    pat = patterns if patterns is not None else sp.build_patterns(day)
    if pat.get('status') != 'ok':
        return {}, pat.get('status') or 'insufficient'
    lv = sp.tonight_live(feed if feed is not None else sp.fetch_score(day))
    rows = sp.tonight_rows(snapshot.get('rankings') or [], snapshot.get('games') or [], pat, lv, [],
                           frozen if frozen is not None else acc.load_entry(day))
    w = sp.update_tonight(pat, rows)
    preds, _info = sp.predict(rows, w, lv, top=None)
    return {r['pid']: r for r in preds if r['phase'] == 'pregame'}, 'ok'


def _near(t, starts, tol_min=20):
    return bool(t) and any(s and abs((t - s).total_seconds()) <= tol_min * 60 for s in starts)


def price_scope(regions=None):
    """Book scope token for this run: PAPER_ODDS_BOOKMAKERS (PropLine book keys), else 'all'."""
    import odds_board_v61 as obd
    if regions:
        return regions
    bk = os.environ.get('PAPER_ODDS_BOOKMAKERS', '').strip()
    return obd.scope_token(obd.feed_scope(bookmakers_secret=bk or None))


def price_rows(key, day, snapshot, games, fetch_api=None, fetch_espn=None, regions=None, log=print, key_pool=None):
    """-> (aggregate rows for due games, source, note). PropLine first (only with a key), then ESPN DK."""
    idx = oddsc.slate_index(snapshot.get('games') or [], snapshot.get('rankings') or [])
    want = {f'{g.get("Away")} @ {g.get("Home")}' for g in games.values()}
    starts = {acc._iso(g.get('Start (UTC)')) for g in games.values()}
    note = ''
    scope = price_scope(regions)
    if key or fetch_api:
        try:
            if fetch_api:
                df = fetch_api(key, scope)
            else:
                import odds_api_v45 as oapi
                import propline_api_v68 as pl
                keep = lambda ev: _near(acc._iso(ev.get('commence_time')), starts)   # noqa: E731  due events only
                df, _w = oapi.fetch_odds(key, regions=scope, markets=MARKET, keep_event=keep, key_pool=key_pool,
                                         budget=pl.WorkflowBudget())
            q = [x for x in oddsc.quotes_from_odds_api(df, idx) if x.get('game') in want]
            if q:
                return oddsc.aggregate(q), SRC_API, ''
            note = 'PropLine returned no anytime prices for the window'
        except Exception as exc:   # OddsFeedError (auth / quota 429 / timeout) or anything else: fall back, never raise
            note = f'PropLine unavailable ({getattr(exc, "code", None) or type(exc).__name__})'
    else:
        note = 'no PROPLINE_API_KEY in the workflow'
    try:
        q, _w = (fetch_espn or oddsc.fetch_espn)(day, idx)
        q = [x for x in q or [] if x.get('game') in want]
    except Exception as exc:
        q, note = [], note + f'; ESPN unavailable ({type(exc).__name__})'
    if q:
        return oddsc.aggregate(q), SRC_ESPN, note + '; ESPN DraftKings fallback (one book)'
    return [], None, note + '; no ESPN prices'


# ------------------------------------------------------------------------------------------------ record
def empty(day):
    return {'schema': SCHEMA, 'day': day, 'method': METHOD,
            'cols': {'players': list(P_COLS), 'open': list(OPEN_COLS), 'close': list(CLOSE_COLS), 'scans': ['at', 'source'],
                     'flags': {v: k for k, v in FLAG_CODE.items()}, 'res': '1 scored, 0 no goal, "void" did not play, null pending'},
            'updated_at': '', 'scans': [], 'books': {}, 'last_note': '', 'games': {}, 'players': {}}


def merge(rec, games, eng, prices, source, now, injured=None):
    """Upsert one scan into rec (pure). games {gid: snapshot game} (in window, not closed); eng {pid: engine row};
    prices = odds_scorers_v59.aggregate rows (matched by NHL id)."""
    gmeta = rec.setdefault('games', {})
    players = rec.setdefault('players', {})
    book_prices = rec.setdefault('book_prices', {})
    ev_prices = rec.setdefault('ev_prices', {})
    live = {}
    for gid, g in games.items():
        m = gmeta.get(gid)
        if m and m.get('closed'):
            continue
        prev = gmeta.get(gid) or {}
        gmeta[gid] = {'away': g.get('Away'), 'home': g.get('Home'), 'start': g.get('Start (UTC)'),
                      'closed': False, 'final': False, 'scanned_at': _z(now),
                      **({k: prev[k] for k in ('final',) if prev.get(k)})}
        live[g.get('Away')] = live[g.get('Home')] = gid
    rec.setdefault('scans', []).append([_z(now), source])
    scan_i = len(rec['scans']) - 1
    by_pid = {}
    for r in prices or []:
        try:
            by_pid[int(float(r.get('pid')))] = r
        except (TypeError, ValueError):
            continue
    # Remove a previously logged injured player even if the latest engine omitted them.
    # Only games currently being scanned are mutable; closed games stay frozen.
    for k, row in list(players.items()):
        if injured and row[P['team']] in live and is_injured(row[P['name']], row[P['team']], injured):
            players.pop(k, None)
            book_prices.pop(k, None)
            ev_prices.pop(k, None)
    for pid, r in eng.items():
        if r['team'] not in live:
            continue
        k = str(pid)
        if injured and is_injured(r['name'], r['team'], injured):
            players.pop(k, None)
            book_prices.pop(k, None)
            ev_prices.pop(k, None)
            continue
        row = players.get(k) or [r['name'], r['team'], r.get('pos') or '', None, None, None, None, None]
        row[P['eng']], row[P['mdl']] = _r(r['p']), _r(r.get('mp'))
        pr = by_pid.get(pid)
        if pr is not None:
            o, c = obs(rec, pr, scan_i, now)
            row[P['open']] = row[P['open']] or o
            row[P['close']] = c     # latest pre-start observation; frozen once the game starts (close_started)
            book_prices[k] = {book_code(rec, book): odds
                              for book, raw in (pr.get('books') or {}).items()
                              if (odds := oddsc.parse_american(raw)) is not None}
            ev_meta = {book_code(rec, book): [q.get('yes'), q.get('no'), q.get('updated')]
                       for book, q in (pr.get('ev_quotes') or {}).items()
                       if oddsc.parse_american(q.get('yes')) is not None}
            if ev_meta:
                ev_prices[k] = ev_meta
            else:
                ev_prices.pop(k, None)
        players[k] = row
    rec['updated_at'] = _z(now)
    return rec


def close_started(rec, now, states=None):
    """Mark games whose start has passed (or whose score state is live / final) as closed. Returns closed gids."""
    out = []
    for gid, m in (rec.get('games') or {}).items():
        t = acc._iso(m.get('start'))
        st = str((states or {}).get(gid) or '').upper()
        if not m.get('closed') and ((t and now >= t) or st in ('LIVE', 'CRIT', 'OFF', 'FINAL', 'OVER')):
            m['closed'] = True
            m['closed_at'] = _z(now)
            out.append(gid)
    return out


def settle(rec, score_payload, box_fn=None):
    """Write res for players of closed, final games. box_fn(gid) -> boxscore (dressed list; missing -> 'void')."""
    res = acc.results_from_score(score_payload)
    done = []
    for gid, info in (res.get('strict_games') or {}).items():
        m = (rec.get('games') or {}).get(str(gid))
        if not m or not m.get('closed') or m.get('final') or not info.get('final'):
            continue
        dressed = None
        if box_fn is not None:
            try:
                dressed = set(acc.positions_from_boxscore(box_fn(gid)))
            except Exception:
                dressed = None
        scorers = set(info.get('scorers') or ())
        teams = {m.get('away'), m.get('home')}
        for k, row in (rec.get('players') or {}).items():
            if row[P['team']] not in teams:
                continue
            pid = int(k)
            row[P['res']] = 1 if pid in scorers else ('void' if dressed is not None and pid not in dressed else 0)
        m['final'] = True
        m['participation_verified'] = dressed is not None
        done.append(str(gid))
    return done


def _json(rec):
    return json.dumps(rec, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def _packed(rec):
    # Keeping this delta compact preserves the workflow's per-file size limit.
    payload = dict(rec)
    for field in ('book_prices', 'ev_prices'):
        quotes = payload.pop(field, None)
        if quotes:
            payload[field + '_z1'] = base64.b64encode(zlib.compress(_json(quotes).encode('utf-8'),9)).decode('ascii')
    return _json(payload)


def compact_size(rec):
    return len(_packed(rec).encode('utf-8'))


def path_for(day, root=None):
    date.fromisoformat(day)
    return Path(root or ROOT) / f'{day}.json'


def load(day, root=None):
    try:
        r = json.loads(path_for(day, root).read_text(encoding='utf-8'))
        if not isinstance(r, dict) or r.get('schema') != SCHEMA or r.get('day') != day:
            return None
        for field in ('book_prices', 'ev_prices'):
            packed = r.pop(field + '_z1', None)
            if packed:
                decoded = zlib.decompressobj().decompress(base64.b64decode(packed, validate=True), max_length=2_000_000)
                quote_map = json.loads(decoded)
                if not isinstance(quote_map, dict) or any(not isinstance(v, dict) for v in quote_map.values()):
                    return None
                r[field] = quote_map
        return r
    except (OSError, TypeError, ValueError, zlib.error):
        return None


def load_range(start, end, root=None):
    r = Path(root or ROOT)
    out = []
    for p in sorted(r.glob('????-??-??.json')) if r.is_dir() else []:
        if str(start) <= p.stem <= str(end):
            x = load(p.stem, root)
            if x:
                out.append(x)
    return out


def save(rec, root=None):
    if compact_size(rec) > MAX_BYTES and rec.get('ev_prices'):
        rec.pop('ev_prices', None)  # never sacrifice existing historical fields for optional EV metadata
        rec['ev_prices_trimmed'] = True
    if compact_size(rec) > MAX_BYTES and rec.get('injury_check'):
        rec.pop('injury_check', None)  # EV flags pending instead of sacrificing historical fields
    if compact_size(rec) > MAX_BYTES:   # keep the repo file rule: drop opening quotes first, then unpriced players
        for row in rec['players'].values():
            row[P['open']] = None
        if compact_size(rec) > MAX_BYTES:
            rec['players'] = {k: row for k, row in rec['players'].items() if row[P['close']]}
            if rec.get('book_prices'):
                rec['book_prices'] = {k: q for k, q in rec['book_prices'].items() if k in rec['players']}
        rec['trimmed'] = True
        if compact_size(rec) > MAX_BYTES:
            raise ValueError('paper record too large')
    p = path_for(rec['day'], root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(_packed(rec), encoding='utf-8')
    os.replace(tmp, p)
    return p


# ------------------------------------------------------------------------------------------------ workflow step
def update(now=None, root=None, snap_root=None, api_key=None, fetch_api=None, fetch_espn=None, injuries_fetch=None,
           engine=None, getter=None, log=print):
    """One scan + results pass. Never raises (each part is isolated)."""
    now = _now(now)
    today = acc.eastern_today(now).isoformat()
    key_pool = None
    if api_key is not None:
        key = api_key.strip() if isinstance(api_key, str) else api_key
    else:
        try:
            from deploy_info_v61 import odds_key_entries
            from odds_api_v45 import KeyPool
            _entries = odds_key_entries(secrets=None, environ=os.environ)
        except Exception:
            _entries = []
        key = _entries[0]['value'] if _entries else ''
        key_pool = KeyPool(_entries) if _entries else None
    regions = price_scope()
    done = []
    if getter is None:
        import requests
        getter = lambda url, timeout=12: requests.get(url, timeout=timeout, headers=acc.UA)   # noqa: E731
    # 1) freeze games that have started (before any new observation could touch them)
    try:
        rec = load(today, root)
        if rec and close_started(rec, now):
            save(rec, root)
            done.append('closed started games')
    except Exception as exc:
        log(f'paper: close skipped ({type(exc).__name__}: {exc})')
    # 2) scan games in the window
    try:
        snap = acc._load_snap(today, snap_root or acc.SNAP_DIR)
        open_ = open_games(snap, now) if snap else {}
        rec = load(today, root) or empty(today)
        open_ = {gid: g for gid, g in open_.items() if not (rec['games'].get(gid) or {}).get('closed')}
        games = due_games(rec, open_, now)
        if not snap:
            done.append(f'{today}: no slate snapshot')
        elif not open_:
            done.append(f'{today}: no pre-game games on the slate; no odds calls')
        elif not games:
            done.append(f'{today}: {len(open_)} pre-game game{"s" if len(open_) != 1 else ""} skipped '
                        f'(scanned within {MIN_GAP_MIN} min); no odds calls')
        else:
            eng, status = engine(today, snap) if engine else engine_rows(today, snap)
            if not eng:
                done.append(f'{today}: engine {status}; nothing logged')
            else:
                rows, source, note = price_rows(key, today, snap, games, fetch_api, fetch_espn, regions, log, key_pool=key_pool)
                injured = injured_set(injuries_fetch, log)
                # A failed refresh is not proof of recovery; retain the last verified exclusions.
                effective = injured if injured is not None else {tuple(x) for x in (rec.get('injury_check') or {}).get('excluded', []) if isinstance(x, (list, tuple)) and len(x) == 2}
                merge(rec, games, eng, rows, source, now, effective)
                rec['last_note'] = note.strip('; ')
                rec['last_source'] = source
                rec['injury_filter'] = 'ok' if injured is not None else 'unavailable'
                # Keep the last good report when the existing injury request fails.
                # A verified empty list is valid and clears old exclusions; a failure never does.
                if injured is not None:
                    rec['injury_check'] = {'at': _z(now), 'excluded': [list(x) for x in sorted(injured)]}
                save(rec, root)
                tg = team_games(rec)
                done.append(f'{today}: logged {sum(1 for row in rec["players"].values() if tg.get(row[1]) in games)} skaters, '
                            f'{len(rows)} priced rows ({source or "no prices"})' + (f' [{rec["last_note"]}]' if rec['last_note'] else ''))
    except Exception as exc:
        log(f'paper: scan skipped ({type(exc).__name__}: {exc})')
    # 3) results for closed games (today and the last RESULT_DAYS days)
    d0 = date.fromisoformat(today)
    for i in range(RESULT_DAYS + 1):
        day = (d0 - timedelta(days=i)).isoformat()
        try:
            rec = load(day, root)
            if not rec:
                continue
            newly_closed = close_started(rec, now)
            if newly_closed:
                save(rec, root)  # persist the freeze even when no result is available yet
            pending = [g for g, m in rec['games'].items() if m.get('closed') and not m.get('final')]
            if not pending:
                continue
            got = settle(rec, acc._get(getter, f'score/{day}'), lambda gid: acc._get(getter, f'gamecenter/{int(gid)}/boxscore'))
            if got:
                save(rec, root)
                done.append(f'{day}: results for {len(got)} games')
        except Exception as exc:
            log(f'paper: results {day} skipped ({type(exc).__name__}: {exc})')
    log('paper: ' + (', '.join(done) or 'nothing to do'))
    return done


def prune(keep_days=KEEP_DAYS, today=None, root=None, dry_run=False):
    r = Path(root or ROOT).resolve()
    if r.parts[-2:] != ('snapshots', 'paper'):
        raise ValueError(f'paper prune only runs in snapshots/paper/, not {r}')
    cutoff = (today or acc.eastern_today()) - timedelta(days=int(keep_days))
    out = []
    for p in sorted(r.iterdir()) if r.is_dir() else []:
        m = _NAME.match(p.name)
        if m and p.is_file() and date.fromisoformat(m.group(1)) < cutoff:
            out.append(p)
            if not dry_run:
                p.unlink()
    return out


# ------------------------------------------------------------------------------------------------ backtest
def picks(rec, top_n=10, min_edge=0.0):
    """One night's top N priced, settled-or-not players by edge x confidence (edge > min_edge)."""
    out = []
    for p in expanded(rec):
        e, c, s = edge_of(p)
        if s is None or e <= min_edge:
            continue
        out.append({**p, 'edge': e, 'conf': c, 'score': s})
    out.sort(key=lambda x: (-x['score'], -x['edge'], x['name']))
    return out[:top_n] if top_n else out


def backtest(start, end, top_n=10, min_edge=0.0, root=None, recs=None):
    """Top N per night by edge x confidence over [start, end] -> hits at the closing price, win rate, flat $1 P&L.
    Price used = the closing observation's best book price. When that 'close' was taken more than CLOSE_GAP_MIN before
    puck drop (missed scans, delayed cron) it is still used but counted in 'fallback_prices' (best price, not a true close).
    Voids (did not play) are refunded and left out of the stake; unsettled picks are skipped."""
    recs = recs if recs is not None else load_range(start, end, root)
    tot = {'nights': 0, 'picks': 0, 'hits': 0, 'losses': 0, 'voids': 0, 'pending': 0, 'staked': 0.0, 'pnl': 0.0,
           'fallback_prices': 0, 'exp_hits_fair': 0.0, 'exp_hits_engine': 0.0, 'avg_edge': None, 'win_rate': None,
           'roi': None, 'per_night': [], 'top_n': top_n, 'start': str(start), 'end': str(end)}
    edges = []
    for rec in recs:
        if not (str(start) <= rec.get('day', '') <= str(end)):
            continue
        night = {'day': rec['day'], 'picks': 0, 'hits': 0, 'pnl': 0.0}
        for pk in picks(rec, top_n, min_edge):
            res = pk.get('res')
            if res is None:
                tot['pending'] += 1
                continue
            if res == 'void':
                tot['voids'] += 1
                continue
            o = pk['close']
            dec = oddsc.decimal(o['best_odds'])
            if dec is None:
                continue
            g = (rec.get('games') or {}).get(pk['gid']) or {}
            st, at = acc._iso(g.get('start')), acc._iso(o['at'])
            if not (st and at) or st - at > timedelta(minutes=CLOSE_GAP_MIN):
                tot['fallback_prices'] += 1
            win = res == 1
            pl = (dec - 1.0) if win else -1.0
            tot['picks'] += 1
            tot['hits' if win else 'losses'] += 1
            tot['staked'] += 1.0
            tot['pnl'] += pl
            tot['exp_hits_fair'] += o['fair'] or 0.0
            tot['exp_hits_engine'] += pk['eng'] or 0.0
            edges.append(pk['edge'])
            night['picks'] += 1
            night['hits'] += win
            night['pnl'] += pl
        if night['picks']:
            tot['nights'] += 1
            night['pnl'] = round(night['pnl'], 2)
            tot['per_night'].append(night)
    if tot['picks']:
        tot['win_rate'] = tot['hits'] / tot['picks']
        tot['roi'] = tot['pnl'] / tot['staked']
        tot['avg_edge'] = sum(edges) / len(edges)
    tot['pnl'] = round(tot['pnl'], 2)
    tot['exp_hits_fair'] = round(tot['exp_hits_fair'], 2)
    tot['exp_hits_engine'] = round(tot['exp_hits_engine'], 2)
    return tot


# ------------------------------------------------------------------------------------------------ display (read only)
def _e(x):
    import html
    return html.escape(str(x if x is not None else ''))


def _pct(x, nd=1):
    return '—' if x is None else f'{100 * x:.{nd}f}%'


def _et(iso):
    t = acc._iso(iso)
    return t.astimezone(acc.ET).strftime('%-I:%M %p ET') if t else '—'


CSS = """<style>
.v55 .ppl{margin:10px 0;padding:12px 14px;border-radius:18px;border:1px solid var(--line);
 background:var(--bg2);min-width:0;overflow-wrap:anywhere;container-type:inline-size}
.v55 .ppl h4{margin:4px 0;color:var(--ink);font:800 .95rem var(--fd);letter-spacing:.06em;text-transform:uppercase}
.v55 .ppl p{margin:6px 0;color:var(--mut);font-size:.85rem;line-height:1.5}
.v55 .ppl b{color:var(--ink)}
.v55 .ppl .spk{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.v55 .ppl .spk span{padding:3px 9px;border-radius:999px;font-size:.8rem;color:var(--ink);border:1px solid var(--line);max-width:100%;box-sizing:border-box}
.v55 .ppl .sps{width:100%;max-width:100%;overflow-x:auto}
.v55 .ppl table{width:100%;border-collapse:collapse;font-size:.875rem;color:var(--ink);font-variant-numeric:tabular-nums}
.v55 .ppl th{padding:6px;text-align:left;color:var(--mut);font:700 .78rem var(--fb);border-bottom:1px solid var(--line)}
.v55 .ppl td{padding:6px;border-bottom:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere}
.v55 .ppl td.n{text-align:right}
.v55 .ppl td small{display:block;color:var(--mut);font-size:.8rem}
.v55 .ppl .pos{color:var(--ok);font-weight:800}
.v55[data-theme=light] .ppl .pos{color:#046a48}
.v55 .ppl .neg{color:var(--mut)}
.v55 .ppl .fl{display:inline-block;margin:0 3px 2px 0;padding:1px 6px;border-radius:999px;font-size:.8rem;
 color:var(--ink);border:1px solid var(--line);max-width:100%;box-sizing:border-box}
.v55 .ppl .ppl-label{display:none}
@container (max-width:48em){
 .v55 .ppl table,.v55 .ppl tbody{display:block}
 .v55 .ppl thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
 .v55 .ppl tbody tr{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px 10px;
   position:relative;margin:0 0 8px;padding:10px;border:1px solid var(--line);border-radius:12px}
 .v55 .ppl td,.v55 .ppl td.n{min-width:0;padding:0;border:0;text-align:left}
 .v55 .ppl .ppl-label{display:block;color:var(--mut);font-size:.78rem;font-weight:600}
 .v55 .ppl td.ppl-player{grid-column:1/-1;padding-right:3rem;padding-bottom:4px}
 .v55 .ppl td.ppl-rank{position:absolute;top:10px;right:10px;color:var(--mut)}
 .v55 .ppl td.ppl-rank::before{content:"#"}
 .v55 .ppl td.ppl-flags{grid-column:1/-1}
}
</style>"""


def _legacy_note(text):
    """V6.8: logs written before the PropLine switch name the retired key; show the current secret name instead."""
    return re.sub(r'(?i)\b(?:PAID_)?ODDS_API_KEY\b', 'PROPLINE_API_KEY', str(text or ''))


def table_rows(rec, limit=25):
    """Priced players sorted by edge x confidence (best first) -> display dicts; plus the count of unpriced players."""
    rows, unpriced = [], 0
    for p in expanded(rec):
        e, c, s = edge_of(p)
        if s is None:
            unpriced += 1
            continue
        o = p['close']
        k = p['pid']
        g = (rec.get('games') or {}).get(p.get('gid')) or {}
        status = ('Scored' if p.get('res') == 1 else 'No goal' if p.get('res') == 0 else 'Void' if p.get('res') == 'void'
                  else 'Closed' if g.get('closed') else 'Open')
        rows.append({'pid': k, 'player': p['name'], 'team': p['team'], 'pos': p.get('pos') or '', 'engine': p['eng'],
                     'fair': o['fair'], 'edge': e, 'conf': c, 'score': s, 'flags': list(o['flags'] or ()),
                     'book': o['book'], 'odds': o['best_odds'], 'n_books': o['n_books'], 'status': status, 'source': o['source']})
    rows.sort(key=lambda r: (-r['score'], -r['edge'], r['player']))
    return (rows[:limit] if limit else rows), unpriced


def section_html(rec, day, limit=25, summary=None):
    if not rec or not rec.get('players'):
        return (f'{CSS}<section class="ppl" aria-label="Paper log"><h4>Paper log · tonight</h4><p>No paper-log entries for '
                f'{_e(acc.short_day(day))} yet. The scan runs with the slate workflow on any game-day run and covers every '
                'not-yet-started game (refetch at most about every 75 min, plus one scan in the last 45 min). Without the '
                'PROPLINE_API_KEY Actions secret it logs the free ESPN DraftKings prices only (one book).</p>'
                f'<p>{_e(CAVEAT)}</p></section>')
    rows, unpriced = table_rows(rec, limit)
    gm = rec.get('games') or {}
    src = {SRC_API: 'PropLine', 'api': 'Historical API', SRC_ESPN: 'ESPN DraftKings (fallback)'}.get(rec.get('last_source'), 'no prices')
    head = (f'<div class="spk"><span>Last scan <b>{_e(_et(rec.get("updated_at")))}</b></span><span>Source: <b>{_e(src)}</b></span>'
            f'<span><b>{len(rec["players"])}</b> skaters · <b>{len(gm)}</b> games ({sum(1 for m in gm.values() if m.get("closed"))} closed)</span>'
            f'<span><b>{unpriced}</b> without a price</span></div>')
    note = f'<p>{_e(_legacy_note(rec["last_note"]))}</p>' if rec.get('last_note') else ''

    def cell(label, value, cls=''):
        hint = f'<span class="ppl-label" aria-hidden="true">{label}</span>' if label else ''
        return f'<td role="cell" class="{cls}">{hint}{value}</td>'

    def tr(i, r):
        cls = 'pos' if r['edge'] > 0 else 'neg'
        fl = ''.join(f'<span class="fl">{_e(FLAG_LABEL.get(f, f))}</span>' for f in r['flags']) or '—'
        player = f'<b>{_e(r["player"])}</b><small>{_e(r["pos"])} · {_e(r["team"])} · {_e(r["status"])}</small>'
        edge = f'{"+" if r["edge"] > 0 else ""}{100 * r["edge"]:.1f}<small>conf {r["conf"]:.2f}</small>'
        best = f'{_e(oddsc.price_label(r["odds"]))}<small>{_e(r["book"])} · {r["n_books"]} bk</small>'
        return ('<tr role="row">' + cell('', i, 'n ppl-rank') + cell('', player, 'ppl-player')
                + cell('Chance to Score', _pct(r['engine']), 'n') + cell('Fair', _pct(r['fair']), 'n')
                + cell('Edge pp', edge, f'n {cls}') + cell('Best price', best, 'n')
                + cell('Flags', fl, 'ppl-flags') + '</tr>')

    columns = ''.join(f'<th scope="col" role="columnheader">{label}</th>'
                      for label in ('#', 'Player', 'Chance to Score', 'Fair', 'Edge pp', 'Best price', 'Flags'))
    table = ('<div class="sps"><table role="table" aria-label="Paper log players"><thead role="rowgroup">'
             f'<tr role="row">{columns}</tr></thead><tbody role="rowgroup">'
             + ''.join(tr(i, r) for i, r in enumerate(rows, 1)) + '</tbody></table></div>') if rows else '<p>No priced skaters logged yet.</p>'
    sm = ''
    if summary and summary.get('picks'):
        sm = (f'<p>So far (top {summary["top_n"]} per night, {summary["nights"]} nights): <b>{summary["hits"]}/{summary["picks"]}</b> hit '
              f'({_pct(summary["win_rate"])}), flat $1 P&amp;L at closing best price <b>{summary["pnl"]:+.2f}</b>'
              + (f', {summary["fallback_prices"]} not a true close' if summary.get('fallback_prices') else '') + '.</p>')
    return (f'{CSS}<section class="ppl" aria-label="Paper log"><h4>Paper log · tonight · chance to score vs fair price</h4>{head}{note}'
            f'{table}{sm}<p>Chance to Score = the Playbook’s estimate of at least one goal. Edge = Chance to Score minus Fair (median book implied × 0.86). Ranked by edge × confidence; confidence is '
            f'lowered for fewer than {MIN_BOOKS} books, books disagreeing (20¢+ spread) or a price not updated in {STALE_MIN} min. '
            f'Closed = frozen at puck drop (closing price).</p><p>{_e(CAVEAT)}</p></section>')


if __name__ == '__main__':   # python paper_log_v63.py update | prune [--keep-days N] | backtest START END [TOP_N]
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'update'
    if cmd == 'update':
        update()
    elif cmd == 'prune':
        kd = int(sys.argv[sys.argv.index('--keep-days') + 1]) if '--keep-days' in sys.argv else KEEP_DAYS
        print('paper prune:', [p.name for p in prune(kd)])
    elif cmd == 'backtest':
        print(json.dumps(backtest(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 10), indent=1))


