"""V5.8 Home daily accuracy snapshot: yesterday's real goal scorers vs the model's PRE-GAME predictions.

Point-in-time by construction:
  * Predictions are frozen from the precompute workflow's dated slate snapshot (snapshots/YYYY-MM-DD.json) while no
    game of that slate has started (snapshot ``updated_at`` < first puck drop). Rankings in a snapshot are strict
    pre-slate (nhl_data.summarize_games excludes the slate date and later). Once a slate is under way its frozen
    predictions are never rewritten.
  * Model chance = 1 - exp(-lambda_game) from the V5.6 next-goal priors (the same number the Home parlay uses), stored
    at freeze time, so later model changes never rewrite history.
    V5.9: with MODEL_SITUATIONAL on (default) the priors carry the same situational layer as Home / Matchup Center /
    Live Next Goal (situational_v58: PP, goalie, ice time, xG; stats strictly before the slate day). The workflow
    freeze uses the probable starters it can see pre-game; catch-up / backfill / the app's on-the-fly entry have no
    point-in-time starter list, so the goalie part uses each team's goalies weighted by shots against. The entry's
    'model' tag says which model froze it; entries frozen earlier keep their V5.6 numbers.
  * Parlay = rebuilt deterministically from the saved pre-game slate with parlay_v58.build (all games pregame). The
    workflow adds the ESPN 'out' list it can see before puck drop; a git-history backfill has no injury list.
  * Edge Flags need real opening prices. The app only keeps openers in session state and has no odds key, so no flag
    is ever shown (``flags.available`` False, 'n/a (no saved prices)'). If a snapshot ever carries real openers
    (``snapshot['openers'] = {player_id: american_odds}``), flags are recorded with Edge Flags' 3-point rule.
  * Results = real NHL goals (api-web score endpoint, play-by-play fallback), matched to predictions by player ID.
    Shootout goals are excluded (the anytime market ignores them). DEMO data is never read.

Log: one small file per slate in snapshots/accuracy/YYYY-MM-DD.json (well under the 100 KB per-file rule: ~20-40 KB
on a full slate). Audit fix (2026-10): every priced skater's frozen chance is KEPT after scoring (no compaction), so each
night is calibration data: the summary carries Brier score, log loss and a reliability table over every priced skater.
Entries compacted by older versions (``compacted`` True) still load; their calibration metrics are None (incomplete).
The workflow writes it
(``python accuracy_v58.py update``); ``backfill`` reads earlier snapshot versions from git history. The app reads the log
and, if a date's log is missing, computes the same entry on the fly from the saved snapshot + live NHL results.
"""
from __future__ import annotations

import team_names   # V8.4: canonical team abbreviations / names
import json
import math
import os
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
SNAP_DIR = HERE / 'snapshots'
LOG_DIR = Path(os.environ.get('PLAYBOOK_ACCURACY_DIR') or SNAP_DIR / 'accuracy')   # env override: preview/dev only
SCHEMA = 1
TOP_N = 10
TREND_N = 10
REL_EDGES = (0.0, 0.10, 0.20, 0.30, 0.40, 1.0001)   # reliability buckets for P(anytime goal)
P_EPS = 1e-4                                        # log-loss clip
ET = ZoneInfo('America/New_York')
NHL = 'https://api-web.nhle.com/v1/'
FINAL = ('OFF', 'FINAL')
MODEL_TAG = 'V5.6 next-goal prior: 1 - exp(-lambda_game)'
MODEL_TAG_SITU = 'V5.9 next-goal prior + situational layer ({parts}): 1 - exp(-lambda_game)'
UA = {'User-Agent': 'NULL-NHL-V5.9 accuracy'}
FLAG_NA = 'flag n/a (no saved prices)'
PARLAY_NOTE = 'parlay rebuilt from the saved pre-game slate'
# Audit P1.4: every accuracy number sits next to a naive shots-share baseline. Same team goal totals as the model
# (sum of -ln(1-p) over the team's priced skaters), split by each skater's smoothed season shots per game
# ((SOG + 1) / (GP + 1), the backtest's SOG-share weight). The model passes when its log loss <= the baseline's.
BASELINE_TAG = 'shots-share baseline: team model goals split by (SOG+1)/(GP+1)'
# Audit P1.7b: provenance on every frozen entry. content_hash = SHA-256 of the canonical JSON of the frozen prediction
# fields (HASHED_KEYS; results / summary / baseline are added later and are not part of it). model_version names the
# code release; model_source_hash = SHA-256 over the model source files (MODEL_SOURCES). An entry is marked
# final (final=True, final_at=first puck drop) once the slate's first game starts; a final entry is never re-frozen.
MODEL_VERSION = 'V5.9 + audit Phase 1'
MODEL_SOURCES = ('live_nextgoal_v56.py', 'live_state_v56.py', 'situational_v58.py', 'xg_v59.py', 'parlay_v58.py',
                 'feature_flags_v58.py', 'accuracy_v58.py')
HASHED_KEYS = ('schema', 'day', 'source', 'model', 'model_version', 'model_source_hash', 'frozen_at', 'snapshot_at',
               'first_start', 'games', 'n_players', 'mean_p', 'players', 'parlay', 'flags')


# ------------------------------------------------------------------------------------------------ provenance
def model_source_hash(root=HERE, files=MODEL_SOURCES):
    """SHA-256 (hex) over the model source files, in order (name + bytes; a missing file hashes as empty)."""
    import hashlib
    h = hashlib.sha256()
    for f in files:
        p = Path(root) / f
        h.update(f.encode() + b'\0' + (p.read_bytes() if p.is_file() else b'') + b'\0')
    return h.hexdigest()


def content_hash(entry):
    """SHA-256 (hex) of the frozen prediction fields, canonical JSON (sorted keys, no whitespace)."""
    import hashlib
    body = {k: entry.get(k) for k in HASHED_KEYS}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                                     allow_nan=False).encode('utf-8')).hexdigest()


def verify(entry):
    """True / False when the entry carries a content hash, None for older entries (no hash) or compacted ones."""
    if not entry.get('content_hash') or entry.get('compacted'):
        return None
    return content_hash(entry) == entry['content_hash']


def provenance_line(entry):
    """' Model V… · hash abc123… (verified) · final' for the card footer; '' for entries frozen before P1.7b."""
    h = entry.get('content_hash')
    if not h:
        return ''
    ok = verify(entry)
    state = 'verified' if ok else ('unverifiable' if ok is None else 'HASH MISMATCH')
    return (f' {entry.get("model_version", "")} · prediction hash {h[:12]} ({state}) · model source {str(entry.get("model_source_hash", ""))[:12]}'
            f'{" · final at first puck drop" if entry.get("final") else ""}.')


def finalize(entry, now=None):
    """Mark an entry final once its slate's first puck drop has passed (pure; returns the same dict if nothing changes)."""
    if entry.get('final'):
        return entry
    fs = _iso(entry.get('first_start')) if entry.get('first_start') else None
    now = now or datetime.now(timezone.utc)
    if fs is None or now < fs:
        return entry
    return dict(entry, final=True, final_at=fs.isoformat())


# ------------------------------------------------------------------------------------------------ dates
def eastern_today(now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(ET).date()


def eastern_yesterday(now=None):
    return eastern_today(now) - timedelta(days=1)


def _iso(s):
    try:
        d = datetime.fromisoformat(str(s).replace('Z', '+00:00'))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def first_start(snapshot):
    starts = [_iso(g.get('Start (UTC)')) for g in (snapshot or {}).get('games') or [] if isinstance(g, dict)]
    starts = [s for s in starts if s]
    return min(starts) if starts else None


def is_pregame(snapshot):
    """True when the snapshot was written before the slate's first puck drop."""
    at, fs = _iso((snapshot or {}).get('updated_at')), first_start(snapshot)
    return bool(at and fs and at < fs)


def short_day(day):
    d = date.fromisoformat(day)
    return f'{d:%b} {d.day}'


# ------------------------------------------------------------------------------------------------ predictions
def season_of(day):
    """'2026-10-22' -> '20262027' (NHL seasons start in the autumn)."""
    d = date.fromisoformat(str(day))
    y = d.year if d.month >= 7 else d.year - 1
    return f'{y}{y + 1}'


def mc_games(games):
    """Snapshot game rows as dicts (start times feed the point-in-time xG cutoff)."""
    return [g for g in (games or ()) if isinstance(g, dict)]


def situ_for(day, games=(), getter=None, starters=False, environ=None, pit=True):
    """V5.9: the app's situational layer for ``day`` without Streamlit (feature_flags_v58 MODEL_SITUATIONAL /
    MODEL_SITUATIONAL_PARTS / MODEL_XG from the environment; off -> None = the V5.6 model exactly). ``getter`` is
    requests.get-like. ``starters`` True -> probable starters for the slate (only meaningful before puck drop).
    Never raises: a failed feed leaves its adjustment neutral.
    Audit fix: the MoneyPuck season file is used only if modified before the slate's first puck drop (from ``games``;
    00:00 ET when unknown). ``pit`` True -> otherwise rebuild point-in-time xG from the per-shot file (workflow paths;
    the app's on-the-fly path passes False to stay light, so a too-new file just leaves xG neutral)."""
    import feature_flags_v58 as ff
    import xg_v59 as xgm
    import situational_v58 as sit
    if not ff.model_situational(None, environ):
        return None
    if getter is None:
        import requests
        getter = requests.get

    def js(url, params=None):
        r = getter(url, params=params, timeout=20, headers=UA)
        r.raise_for_status()
        return r.json()
    parts = ff.model_parts(None, environ)
    try:
        ctx = sit.load_context(day, season_of(day), parts, js,
                               lambda url, params=None: getter(url, params=params, timeout=60, headers=UA),
                               cutoff=xgm.slate_cutoff(day, mc_games(games)), pit_fallback=pit)
    except Exception:
        ctx = sit.context(parts=parts)
    st = {}
    if starters and 'goalie' in parts:
        try:
            import matchup_center_v54 as mc
            import probable_goalies_v54 as pgk
            st = pgk.fetch_starters(day, mc.slate_games(games), getter=js)[0]
        except Exception:
            st = {}
    return sit.layer(ctx, st, ff.model_pp_coherent(None, environ))


def shots_share_baseline(players, rows):
    """[[pid, name, team, p, ...]] + rankings rows -> {str(pid): baseline P(anytime goal)}. Pure."""
    import live_nextgoal_v56 as ng
    pri = ng.priors_from_rankings(rows)
    lam, w = {}, {}
    for pid, _n, team, p, *_ in players or []:
        q = pri.get(int(pid)) or {}
        lam[team] = lam.get(team, 0.0) - math.log(max(1e-9, 1.0 - min(float(p), 1 - 1e-9)))
        w[pid] = ((q.get('sog') or 0.0) + 1.0) / ((q.get('gp') or 0.0) + 1.0)
    tot = {}
    for pid, _n, team, *_ in players or []:
        tot[team] = tot.get(team, 0.0) + w[pid]
    return {str(pid): round(1.0 - math.exp(-lam[team] * w[pid] / tot[team]), 4) for pid, _n, team, *_ in players or [] if tot[team] > 0}


def attach_baseline(entry, snapshot):
    """Older log entries (no 'baseline'): rebuild it from the same saved snapshot; rescore the baseline part if
    the entry is already scored. Returns a new dict (or the entry unchanged when it cannot be rebuilt)."""
    if not entry or entry.get('baseline') or not snapshot or entry.get('compacted'):
        return entry
    e = dict(entry)
    e['baseline'] = {'method': BASELINE_TAG, 'p': shots_share_baseline(e.get('players'), snapshot.get('rankings') or [])}
    if e.get('summary') and e.get('results'):
        e['summary'] = dict(e['summary'], **_baseline_summary(e, {s[0] for s in e['results']['scorers']}))
    return e


def _baseline_summary(e, sids):
    """{'baseline': {calibration, top_hits, top_n}, 'beats_baseline': model log loss <= baseline log loss}."""
    bp = (e.get('baseline') or {}).get('p') or {}
    if not bp or e.get('compacted'):
        return {'baseline': None, 'beats_baseline': None}
    pairs = [(bp[str(p[0])], p[0] in sids) for p in e.get('players') or [] if str(p[0]) in bp]
    top = [int(k) for k, _ in sorted(bp.items(), key=lambda kv: (-kv[1], int(kv[0])))[:TOP_N]]
    cal = calibration(pairs)
    mod = calibration((p[3], p[0] in sids) for p in e.get('players') or [])
    return {'baseline': {'calibration': cal, 'top_hits': sum(1 for p in top if p in sids), 'top_n': len(top)},
            'beats_baseline': (mod['log_loss'] <= cal['log_loss']) if cal and mod else None}


def np_top_ids(entry, snapshot=None):
    """The NP statistical leaderboard's top TOP_N (Statistical rank 1..TOP_N, V3.2 Adjusted Index) by player ID, or None.
    From the entry's own frozen np_rank (players p[5]) when all ranks 1..TOP_N are there; else from the saved slate
    snapshot's rankings; else None (never guessed)."""
    want = set(range(1, TOP_N + 1))
    if not entry.get('compacted'):
        got = {}
        for p in entry.get('players') or []:
            r = p[5] if len(p) > 5 else None
            if isinstance(r, (int, float)) and not (isinstance(r, float) and math.isnan(r)) and int(r) in want:
                got.setdefault(int(r), p[0])
        if set(got) == want:
            return [got[r] for r in sorted(got)]
    got = {}
    for row in (snapshot or {}).get('rankings') or []:
        try:
            r, pid = int(float(row.get('Statistical rank'))), int(float(row.get('Player ID')))
        except (TypeError, ValueError, AttributeError):
            continue
        if r in want:
            got.setdefault(r, pid)
    return [got[r] for r in sorted(got)] if set(got) == want else None


def _np_summary(e, sids, snapshot=None):
    """{'np_top_hits', 'np_top_n'}: NP leaderboard top-TOP_N hits against the same real scorers (None when unknown)."""
    top = np_top_ids(e, snapshot)
    return {'np_top_hits': sum(1 for p in top if p in sids) if top else None, 'np_top_n': len(top) if top else None}


def attach_np(entry, snapshot_fn=None):
    """Scored entries saved before the NP stat existed: add it to the summary on read (summary is outside
    content_hash, frozen fields untouched). ``snapshot_fn(day)`` is only called when the entry alone is not enough."""
    if not entry or not entry.get('summary') or not entry.get('results') or 'np_top_n' in entry['summary']:
        return entry
    sids = {s[0] for s in entry['results']['scorers']}
    np_ = _np_summary(entry, sids)
    if np_['np_top_n'] is None and snapshot_fn:
        try:
            np_ = _np_summary(entry, sids, snapshot_fn(entry['day']))
        except Exception:
            pass
    return dict(entry, summary=dict(entry['summary'], **np_))


def predictions(snapshot, out_ids=(), source='snapshot', now=None, injuries_note=None, situ=None):
    """Saved pre-game slate snapshot -> frozen prediction entry (no network). Every skater the model prices is kept.
    ``situ``: the situational layer (situ_for), the same one the app's surfaces use; None = the V5.6 model."""
    import matchup_center_v54 as mc
    import live_nextgoal_v56 as ng
    import live_state_v56 as lstate
    import parlay_v58 as parlay
    rows = [r for r in snapshot.get('rankings') or [] if isinstance(r, dict)]
    games = mc.slate_games(snapshot.get('games') or [])
    priors = ng.priors_from_rankings(rows)
    pre = [dict(g, status='FUT') for g in games]           # a frozen pre-game view: every game is pregame
    results = lstate.slate_results(pre, priors, {}, {}, {}, situ=situ)   # V5.9: the shared calculation + layer
    cands = parlay.candidates(results, rows)               # model chance + model rank for every priced skater
    pdata = parlay.build(results, rows, set(out_ids or ()), {})
    players = [[c['pid'], c['name'], c['team'], round(c['p'], 4), c['model_rank'],
                int(c['np_rank']) if isinstance(c.get('np_rank'), (int, float)) and not math.isnan(c['np_rank']) else None]
               for c in cands]
    flags = {'available': False, 'note': FLAG_NA, 'flagged': []}
    openers = snapshot.get('openers')
    if isinstance(openers, dict) and openers:               # only real saved opening lines ever count
        import edgelab_v55 as el
        import edgeflags_v56 as ef
        fl = []
        for c in cands:
            o = openers.get(str(c['pid']), openers.get(c['pid']))
            try:
                if o is not None and c['p'] - el.american_to_implied(o) >= ef.MIN_EDGE:
                    fl.append(c['pid'])
            except (TypeError, ValueError):
                continue
        flags = {'available': True, 'note': 'real opening lines saved with the snapshot', 'flagged': fl}
    fs = first_start(snapshot)
    tag = MODEL_TAG_SITU.format(parts=', '.join(situ.ctx.get('parts') or ()) or 'none') if situ is not None else MODEL_TAG
    now = now or datetime.now(timezone.utc)
    ent = {'schema': SCHEMA, 'day': snapshot.get('day'), 'source': source, 'model': tag,
            'model_version': MODEL_VERSION, 'model_source_hash': model_source_hash(),
            'frozen_at': now.isoformat(timespec='seconds'),
            'snapshot_at': snapshot.get('updated_at'), 'first_start': fs.isoformat() if fs else None,
            'games': [g['game_id'] for g in games], 'n_players': len(players),
            'mean_p': round(sum(p[3] for p in players) / len(players), 4) if players else None,
            'players': players,
            'parlay': {'legs': [l['pid'] for l in pdata.get('legs') or []], 'per': pdata.get('per'), 'short': bool(pdata.get('short')),
                       'derived': True, 'note': PARLAY_NOTE + (' · ' + injuries_note if injuries_note else '')},
            'flags': flags, 'baseline': {'method': BASELINE_TAG, 'p': shots_share_baseline(players, rows)},
            'results': None, 'summary': None, 'final': False}
    ent['content_hash'] = content_hash(ent)
    return finalize(ent, now)   # catch-up / backfill entries are frozen after puck drop: final at once


def out_ids_now(snapshot, injuries):
    """ESPN 'out' list (fetched pre-game by the workflow) -> player IDs, matched like the Home parlay does."""
    import storylines_v58 as slx
    outn = slx.out_players(injuries)
    return {r.get('Player ID') and int(float(r['Player ID'])) for r in snapshot.get('rankings') or []
            if (slx.norm(r.get('Player')), r.get('Team')) in outn and r.get('Player ID') is not None}


# ------------------------------------------------------------------------------------------------ results
def _get(getter, path, timeout=12):
    r = getter(NHL + path, timeout=timeout)
    r.raise_for_status()
    return r.json()


def _name(g):
    fn, ln = (g.get('firstName') or {}).get('default'), (g.get('lastName') or {}).get('default')
    return f'{fn} {ln}'.strip() if fn or ln else (g.get('name') or {}).get('default', '')


def positions_from_boxscore(payload):
    """V5.9: boxscore -> {pid: position} from playerByGameStats (forwards / defense / goalies). Real position data only."""
    out = {}
    for side in ('awayTeam', 'homeTeam'):
        t = ((payload or {}).get('playerByGameStats') or {}).get(side) or {}
        for grp, dflt in (('forwards', None), ('defense', 'D'), ('goalies', 'G')):
            for x in t.get(grp) or []:
                pos = x.get('position') or x.get('positionCode') or dflt
                if x.get('playerId') is not None and pos:
                    out[int(x['playerId'])] = str(pos).strip().upper()
    return out


def positions_from_pbp(payload):
    """V5.9: play-by-play rosterSpots -> {pid: positionCode}."""
    return {int(s['playerId']): str(s['positionCode']).strip().upper() for s in (payload or {}).get('rosterSpots') or []
            if s.get('playerId') is not None and s.get('positionCode')}


def goals_from_pbp(payload):
    """Play-by-play -> [(pid, name, team)] per non-shootout goal."""
    teams = {(payload.get(k) or {}).get('id'): team_names.code_or_raw((payload.get(k) or {}).get('abbrev')) for k in ('awayTeam', 'homeTeam')}
    names = {s.get('playerId'): f"{(s.get('firstName') or {}).get('default', '')} {(s.get('lastName') or {}).get('default', '')}".strip()
             for s in payload.get('rosterSpots') or []}
    out = []
    for p in payload.get('plays') or []:
        if p.get('typeDescKey') != 'goal' or (p.get('periodDescriptor') or {}).get('periodType') == 'SO':
            continue
        d = p.get('details') or {}
        pid = d.get('scoringPlayerId')
        if pid is not None:
            out.append((int(pid), names.get(pid, str(pid)), teams.get(d.get('eventOwnerTeamId'), '')))
    return out


def results_from_score(payload, pbp_fn=None, box_fn=None):
    """score/{day} payload -> {'complete', 'n_games', 'scorers': [[pid, name, team, goals]]} (final games only).
    A final game whose goal list does not add up to its non-shootout score is re-read from play-by-play (pbp_fn).
    V5.9: 'positions' = {str(pid): position} for scorers, from that game's boxscore (box_fn) or play-by-play rosterSpots.
    The score feed's goals carry no position; a failed lookup simply leaves the scorer without one."""
    games = [g for g in (payload or {}).get('games') or [] if str(g.get('gameScheduleState', 'OK')) == 'OK']
    final = [g for g in games if str(g.get('gameState')) in FINAL]
    tally, pos, strict_games = {}, {}, {}
    for g in final:
        goals = [x for x in g.get('goals') or [] if (x.get('periodDescriptor') or {}).get('periodType') != 'SO']
        rows = [(int(x['playerId']), _name(x), x.get('teamAbbrev') or '') for x in goals if x.get('playerId') is not None]
        a, h = (g.get('awayTeam') or {}).get('score') or 0, (g.get('homeTeam') or {}).get('score') or 0
        so = 1 if (g.get('periodDescriptor') or {}).get('periodType') == 'SO' or (g.get('gameOutcome') or {}).get('lastPeriodType') == 'SO' else 0
        if len(rows) != a + h - so and pbp_fn is not None:
            try:
                pbp = pbp_fn(g['id'])
                rows = goals_from_pbp(pbp)
                pos.update({k: v for k, v in positions_from_pbp(pbp).items() if k in {r[0] for r in rows}})
            except Exception:
                pass
        _strict_box = None
        if box_fn is not None and any(r[0] not in pos for r in rows):
            try:
                _strict_box = box_fn(g['id'])
                bx = positions_from_boxscore(_strict_box)
                pos.update({r[0]: bx[r[0]] for r in rows if r[0] in bx})
            except Exception:
                pass
        # Additional strategy evidence from the SAME already-fetched final payloads, no extra network call.
        import probable_goalies_v54 as _pg
        _teams = [team_names.code_or_raw((g.get(k) or {}).get('abbrev')) for k in ('awayTeam', 'homeTeam')]
        _counts = {t: sum(r[2] == t for r in rows) for t in _teams}
        _expected = [a - (so if a > h else 0), h - (so if h > a else 0)]
        strict_games[str(g['id'])] = {'final': True, 'verified': all(t and _counts[t] == v for t, v in zip(_teams, _expected)),
            'scorers': [r[0] for r in rows], 'team_goals': _counts, 'total': len(rows),
            'starters': {t: st['goalie_id'] for t, st in _pg.parse_nhl_boxscore(_strict_box).items() if st.get('goalie_id')}}
        for pid, name, team in rows:
            t = tally.setdefault(pid, [pid, name, team, 0])
            t[3] += 1
    return {'complete': bool(games) and len(final) == len(games), 'n_games': len(final),
            'scorers': sorted(tally.values(), key=lambda r: (-r[3], r[1])),
            'positions': {str(k): v for k, v in pos.items() if k in tally}, 'strict_games': strict_games}


def fetch_results(day, getter):
    return results_from_score(_get(getter, f'score/{day}'), lambda gid: _get(getter, f'gamecenter/{int(gid)}/play-by-play'),
                              lambda gid: _get(getter, f'gamecenter/{int(gid)}/boxscore'))


# ------------------------------------------------------------------------------------------------ scoring
def _bucket_label(lo, hi):
    return f'{lo * 100:.0f}%+' if hi > 1 else f'{lo * 100:.0f}-{hi * 100:.0f}%'


def calibration(pairs):
    """[(p, y)] -> {'n', 'brier', 'log_loss', 'reliability': [{bucket, n, mean_pred, observed}]} (None when empty).
    y = 1 when the skater scored at least one (non-shootout) goal. Pure."""
    pairs = [(float(p), int(bool(y))) for p, y in pairs if p is not None]
    if not pairs:
        return None
    n = len(pairs)
    brier = sum((p - y) ** 2 for p, y in pairs) / n
    ll = -sum(math.log(min(max(p, P_EPS), 1 - P_EPS)) if y else math.log(1 - min(max(p, P_EPS), 1 - P_EPS)) for p, y in pairs) / n
    rel = []
    for lo, hi in zip(REL_EDGES, REL_EDGES[1:]):
        b = [(p, y) for p, y in pairs if lo <= p < hi]
        if b:
            rel.append({'bucket': _bucket_label(lo, hi), 'n': len(b), 'mean_pred': round(sum(p for p, _ in b) / len(b), 4),
                        'observed': round(sum(y for _, y in b) / len(b), 4)})
    return {'n': n, 'brier': round(brier, 5), 'log_loss': round(ll, 5), 'reliability': rel}


def score(entry, results, now=None, compact=False):
    """Attach real results + a summary to a frozen prediction entry (pure).
    Audit fix: every priced skater is kept (``compact`` stays only for callers that explicitly want the old trimmed
    entry). Calibration metrics need the FULL priced list, so they are None for an already-compacted entry."""
    e = dict(entry)
    pred = {p[0]: p for p in e.get('players') or []}
    legs = list((e.get('parlay') or {}).get('legs') or [])
    flagged = set((e.get('flags') or {}).get('flagged') or [])
    scorers = results['scorers']
    sids = {s[0] for s in scorers}
    top = [p[0] for p in sorted(pred.values(), key=lambda p: p[4])[:TOP_N]]
    modeled = [pred[s] for s in sids if s in pred]
    e['results'] = {'fetched_at': (now or datetime.now(timezone.utc)).isoformat(timespec='seconds'),
                    'n_games': results['n_games'], 'scorers': scorers}
    if results.get('strict_games'):
        e['results']['strict_games'] = results['strict_games']
    if results.get('positions'):
        e['results']['positions'] = results['positions']   # V5.9: scorer positions by player ID (goalie pill)
    e['summary'] = {'n_scorers': len(scorers), 'n_modeled_scorers': len(modeled),
                    'top_hits': sum(1 for p in top if p in sids), 'top_n': len(top),
                    'parlay_hits': sum(1 for p in legs if p in sids), 'parlay_legs': len(legs),
                    'flag_hits': sum(1 for p in flagged if p in sids) if (e.get('flags') or {}).get('available') else None,
                    'flag_n': len(flagged) if (e.get('flags') or {}).get('available') else None,
                    'avg_p_scorers': round(sum(p[3] for p in modeled) / len(modeled), 4) if modeled else None,
                    'mean_p': e.get('mean_p'), 'n_players': e.get('n_players'),
                    'realized': round(len(modeled) / len(pred), 4) if pred else None}
    full = not e.get('compacted')
    e['summary']['calibration'] = calibration((p[3], p[0] in sids) for p in pred.values()) if full else None
    e['summary'].update(_baseline_summary(e, sids))
    e['summary'].update(_np_summary(e, sids))
    if compact:   # rolling compaction: keep only what the card can show
        keep = sids | set(top) | set(legs) | flagged
        e['players'] = [p for p in e.get('players') or [] if p[0] in keep]
        e['compacted'] = True
    return e


def rows(entry, positions=None):
    """Card rows: one per real scorer, best model rank first (unpriced scorers last).
    V5.9: 'position' by player ID from the stored results positions, else `positions` (e.g. the saved slate's roster
    Position column); None when unknown -> no goalie pill."""
    pred = {p[0]: p for p in entry.get('players') or []}
    known = {str(k): v for k, v in (positions or {}).items()}
    known.update((entry.get('results') or {}).get('positions') or {})
    legs = set((entry.get('parlay') or {}).get('legs') or [])
    fl = entry.get('flags') or {}
    out = []
    for pid, name, team, goals in (entry.get('results') or {}).get('scorers') or []:
        p = pred.get(pid)
        out.append({'pid': pid, 'name': name, 'team': team, 'goals': goals, 'p': p[3] if p else None,
                    'rank': p[4] if p else None, 'np_rank': p[5] if p else None, 'parlay': pid in legs,
                    'flag': (pid in set(fl.get('flagged') or [])) if fl.get('available') else None,
                    'position': known.get(str(pid))})
    return sorted(out, key=lambda r: (r['rank'] is None, r['rank'] or 0, r['name']))


def trend(entries, n=TREND_N):
    """Last n scored nights (oldest first) + pooled totals."""
    done = sorted((e for e in entries if e.get('summary')), key=lambda e: e['day'])[-n:]
    nights = [{'day': e['day'], 'top_hits': e['summary']['top_hits'], 'top_n': e['summary']['top_n'],
               'rate': e['summary']['top_hits'] / e['summary']['top_n'] if e['summary']['top_n'] else None,
               'avg_p_scorers': e['summary']['avg_p_scorers'], 'mean_p': e['summary']['mean_p'],
               'realized': e['summary']['realized'], 'calibration': e['summary'].get('calibration'),
               'baseline': e['summary'].get('baseline'),
               'np_top_hits': e['summary'].get('np_top_hits'), 'np_top_n': e['summary'].get('np_top_n')} for e in done]
    hits, tot = sum(x['top_hits'] for x in nights), sum(x['top_n'] for x in nights)
    npn = [x for x in nights if x.get('np_top_n')]   # nights where the NP leaderboard top 10 is known
    bn = [x for x in nights if x.get('baseline') and x.get('calibration')]   # nights where model AND baseline are scored
    def avg(k):
        v = [x[k] for x in nights if x[k] is not None]
        return sum(v) / len(v) if v else None
    return {'nights': nights, 'top_hits': hits, 'top_n': tot, 'top_rate': hits / tot if tot else None,
            'avg_p_scorers': avg('avg_p_scorers'), 'mean_p': avg('mean_p'), 'realized': avg('realized'),
            'calibration': pooled_calibration(nights),
            'np': {'top_hits': sum(x['np_top_hits'] for x in npn), 'top_n': sum(x['np_top_n'] for x in npn),
                   'nights': len(npn)} if npn else None,
            'baseline': {'top_hits': sum(x['baseline']['top_hits'] for x in bn), 'top_n': sum(x['baseline']['top_n'] for x in bn),
                         'calibration': pooled_calibration([{'calibration': x['baseline']['calibration']} for x in bn]),
                         'model_calibration': pooled_calibration(bn)} if bn else None}


def baseline_check(model_cal, base_cal):
    """Pass/fail rule: model log loss <= shots-share baseline log loss. None when either side is missing."""
    if not model_cal or not base_cal:
        return None
    return model_cal['log_loss'] <= base_cal['log_loss']


def pooled_calibration(nights):
    """Player-weighted pooled Brier / log loss over nights that carry full calibration (compacted nights skipped)."""
    cs = [x['calibration'] for x in nights if x.get('calibration')]
    n = sum(c['n'] for c in cs)
    if not n:
        return None
    rel = {}
    for c in cs:
        for b in c.get('reliability') or []:
            r = rel.setdefault(b['bucket'], [0, 0.0, 0.0])
            r[0] += b['n']; r[1] += b['mean_pred'] * b['n']; r[2] += b['observed'] * b['n']
    order = [_bucket_label(lo, hi) for lo, hi in zip(REL_EDGES, REL_EDGES[1:])]
    return {'nights': len(cs), 'n': n, 'brier': round(sum(c['brier'] * c['n'] for c in cs) / n, 5),
            'log_loss': round(sum(c['log_loss'] * c['n'] for c in cs) / n, 5),
            'reliability': [{'bucket': k, 'n': rel[k][0], 'mean_pred': round(rel[k][1] / rel[k][0], 4),
                             'observed': round(rel[k][2] / rel[k][0], 4)} for k in order if k in rel]}


# ------------------------------------------------------------------------------------------------ log I/O
def log_path(day, root=LOG_DIR):
    date.fromisoformat(day)
    return Path(root) / f'{day}.json'


def load_entry(day, root=LOG_DIR):
    p = log_path(day, root)
    try:
        e = json.loads(p.read_text(encoding='utf-8'))
        return e if isinstance(e, dict) and e.get('schema') == SCHEMA and e.get('day') == day else None
    except (OSError, ValueError):
        return None


def load_all(root=LOG_DIR):
    out = []
    for p in sorted(Path(root).glob('????-??-??.json')) if Path(root).is_dir() else []:
        e = load_entry(p.stem, root)
        if e:
            out.append(e)
    return out


def save_entry(entry, root=LOG_DIR):
    p = log_path(entry['day'], root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(entry, separators=(',', ':'), ensure_ascii=False, allow_nan=False), encoding='utf-8')
    os.replace(tmp, p)
    return p


def _load_snap(day, snap_root):
    import snapshot_store
    return snapshot_store.load_snapshot(day, snap_root)


# ------------------------------------------------------------------------------------------------ workflow
def update(now=None, getter=None, snap_root=SNAP_DIR, root=LOG_DIR, injuries_fn=None, log=print):
    """Precompute step: freeze today's predictions while pre-game, then score every pending slate that is final.
    Never raises (the snapshot commit must not be blocked by a results-feed hiccup)."""
    import requests
    getter = getter or requests.get
    now = now or datetime.now(timezone.utc)
    today = eastern_today(now).isoformat()
    done = []
    try:
        snap = _load_snap(today, snap_root)
        cur = load_entry(today, root)
        fs = first_start(snap) if snap else None
        if (snap and snap.get('rankings') and fs and now < fs and is_pregame(snap) and not (cur and cur.get('results'))
                and not (cur and cur.get('final'))):
            out, note, inj = set(), None, None
            try:
                inj = injuries_fn() if injuries_fn else __import__('storylines_v58').espn_fetch('injuries')
                out = out_ids_now(snap, inj)
                note = f'ESPN out list at freeze time ({len(out)} out)'
            except Exception as exc:
                note = f'no injury list ({type(exc).__name__})'
            _freeze_situ = situ_for(today, snap.get('games'), getter, starters=True)
            _freeze_entry = predictions(snap, out, 'workflow', now, note, _freeze_situ)
            save_entry(_freeze_entry, root)
            # Separate public strategy evidence, sharing existing fetched inputs; accuracy math is unchanged.
            try:
                import strict_card_v60 as strict
                strict.capture_inputs(snap, _freeze_entry, _freeze_situ, Path(root).parent / 'strict_card_inputs', out)
            except Exception as exc:
                log(f'strict card inputs skipped ({type(exc).__name__})')
            # Research capture only: reuse existing inputs and verified injury payload.
            try:
                import adaptive_features_v91 as adaptive_features
                import injury_filter as adaptive_inj
                import pp_lineups as adaptive_pp
                import strict_card_v60 as adaptive_strict
                _capture_at = datetime.now(timezone.utc)
                _pp = adaptive_pp.load(today, snap.get('games') or [], now=_capture_at)
                _ctx = _freeze_situ.ctx if _freeze_situ is not None else {}
                _adaptive_index = adaptive_inj.from_payload(inj)
                _adaptive_root = Path(root).parent
                _adaptive_goalie = lambda c: adaptive_strict.goalie_evidence(c, _ctx)[0]
                _basic = adaptive_features.capture(snap, _freeze_entry, _ctx,
                    _adaptive_index, _adaptive_root, now=_capture_at,
                    pp_lookup=_pp.assignment, goalie_lookup=_adaptive_goalie)
                # The daily public shot download is research-only, after the
                # existing prediction and basic research evidence are saved.
                if _basic and root == LOG_DIR:
                    import zone_profiles_v92 as _zones
                    _z = _zones.prepare(today, season_of(today), _adaptive_root, fs)
                    if _z:
                        adaptive_features.capture(snap, _freeze_entry, _ctx,
                            _adaptive_index, _adaptive_root, now=datetime.now(timezone.utc),
                            pp_lookup=_pp.assignment, goalie_lookup=_adaptive_goalie,
                            zone_lookup=lambda pid, team, opp, goalie: _zones.lookup(
                                _z["profiles"], pid, team, opp, goalie),
                            zone_source={"source": _z["source"], "captured_at": _z["captured_at"],
                                         "profile_hash": _z["hash"], "cutoff": today})
            except Exception as exc:
                log(f'adaptive feature capture skipped ({type(exc).__name__})')
            done.append(f'froze {today}')
    except Exception as exc:
        log(f'accuracy: freeze skipped ({type(exc).__name__}: {exc})')
    # catch-up: a dated snapshot that is still a clean pre-game record but has no log entry yet
    for p in sorted(Path(snap_root).glob('????-??-??.json')):
        day = p.stem
        if day >= today or load_entry(day, root):
            continue
        snap = _load_snap(day, snap_root)
        if snap and snap.get('rankings') and is_pregame(snap):
            save_entry(predictions(snap, (), 'workflow catch-up', now, situ=situ_for(day, snap.get('games'), getter=getter)), root)
            done.append(f'caught up {day}')
    for e in load_all(root):
        f = finalize(e, now)            # audit P1.7b: final at first puck drop
        if f is not e:
            save_entry(f, root)
            done.append(f'final {e["day"]}')
            e = f
        if not e.get('baseline') and not e.get('compacted'):   # audit P1.4: older entries gain the shots-share baseline
            try:
                b = attach_baseline(e, _load_snap(e['day'], snap_root))
                if b is not e:
                    save_entry(b, root)
                    done.append(f'baseline {e["day"]}')
                    e = b
            except Exception as exc:
                log(f'accuracy: baseline for {e["day"]} skipped ({type(exc).__name__})')
        if e.get('results') or e['day'] >= today:
            continue
        try:
            res = fetch_results(e['day'], getter)
        except Exception as exc:
            log(f'accuracy: results for {e["day"]} unavailable ({type(exc).__name__})')
            continue
        if res['complete']:
            save_entry(score(e, res, now), root)
            done.append(f'scored {e["day"]}')
    log('accuracy: ' + (', '.join(done) or 'nothing to do'))
    return done


def history_versions(repo=HERE):
    """Every committed version of snapshots/YYYY-MM-DD.json in git history -> {day: [(commit, snapshot)]}."""
    out = {}
    try:
        commits = subprocess.run(['git', '-C', str(repo), 'log', '--all', '--format=%H', '--', 'snapshots/'],
                                 capture_output=True, text=True, check=True).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        return out
    for c in commits:
        names = subprocess.run(['git', '-C', str(repo), 'ls-tree', '--name-only', c, 'snapshots/'],
                               capture_output=True, text=True).stdout.split()
        for n in names:
            day = Path(n).stem
            if Path(n).suffix != '.json' or len(day) != 10:
                continue
            try:
                date.fromisoformat(day)
                snap = json.loads(subprocess.run(['git', '-C', str(repo), 'show', f'{c}:{n}'], capture_output=True, text=True, check=True).stdout)
            except (ValueError, subprocess.CalledProcessError):
                continue
            if isinstance(snap, dict) and snap.get('day') == day:
                out.setdefault(day, []).append((c, snap))
    return out


def backfill(repo=HERE, root=LOG_DIR, getter=None, now=None, log=print):
    """Freeze predictions for every past date with a saved pre-game snapshot version in git history (latest version
    stamped before first puck drop), then score the ones whose games are final."""
    import requests
    getter = getter or requests.get
    now = now or datetime.now(timezone.utc)
    report = {}
    for day, versions in sorted(history_versions(repo).items()):
        pre = [(c, s) for c, s in versions if s.get('rankings') and is_pregame(s)]
        if not pre:
            report[day] = f'{len(versions)} version(s), none stamped before puck drop'
            continue
        c, snap = max(pre, key=lambda cs: _iso(cs[1]['updated_at']))
        cur = load_entry(day, root)
        if cur and cur.get('results'):
            report[day] = 'already scored'
            continue
        if not cur:
            cur = predictions(snap, (), f'backfill git {c[:7]}', now, 'no injury list in git history', situ_for(day, snap.get('games'), getter=getter))
            save_entry(cur, root)
        msg = f'frozen from {c[:7]} (snapshot {snap["updated_at"][:19]}Z, first puck drop {cur["first_start"]})'
        try:
            res = fetch_results(day, getter)
            if res['complete'] and day < eastern_today(now).isoformat():
                save_entry(score(cur, res, now), root)
                msg += f' · scored {res["n_games"]} final games'
            else:
                msg += f' · results pending ({res["n_games"]} final)'
        except Exception as exc:
            msg += f' · results unavailable ({type(exc).__name__})'
        report[day] = msg
    for d, m in report.items():
        log(f'{d}: {m}')
    return report


# ------------------------------------------------------------------------------------------------ app view
_LIVE = {}
_LIVE_TTL = 900


def _live_entry(day, getter, snap_root):
    """On-the-fly entry when the log is missing: saved pre-game snapshot + live NHL results (cached 15 min)."""
    hit = _LIVE.get(day)
    if hit and time.time() - hit[0] < _LIVE_TTL:
        return hit[1]
    val, why = None, None
    snap = _load_snap(day, snap_root)
    if not snap:
        why = 'no_snapshot'
    elif not is_pregame(snap):
        why = 'not_pregame'
    else:
        try:
            res = fetch_results(day, getter)
            ent = predictions(snap, (), 'app on-the-fly', situ=situ_for(day, snap.get('games'), getter=getter, pit=False))
            val = score(ent, res) if res['complete'] else ent
            why = None if res['complete'] else 'pending'
        except Exception:
            why = 'results_unavailable'
    _LIVE[day] = (time.time(), (val, why))
    return val, why


def view(now=None, getter=None, root=LOG_DIR, snap_root=SNAP_DIR, lookback=7):
    """Which slate the card shows, and why. Pure apart from the log/snapshot reads and (log missing) NHL results."""
    if getter is None:
        import requests
        getter = requests.get
    now = now or datetime.now(timezone.utc)
    y = eastern_yesterday(now).isoformat()
    entries = {e['day']: e for e in load_all(root)}
    for d in sorted(entries)[-(TREND_N + lookback):]:   # audit P1.4: baseline for entries logged before it existed
        if not entries[d].get('baseline'):
            try:
                entries[d] = attach_baseline(entries[d], _load_snap(d, snap_root))
            except Exception:
                pass
    for d in sorted(entries)[-(TREND_N + lookback):]:   # V5.9: NP leaderboard top-10 for entries scored before it existed
        entries[d] = attach_np(entries[d], lambda day: _load_snap(day, snap_root))
    notes = []

    def resolve(day):
        e = entries.get(day)
        if e and e.get('summary'):
            return attach_np(e, lambda day: _load_snap(day, snap_root)), None
        if e:   # frozen, results not stored yet (workflow has not run since the games ended)
            try:
                res = fetch_results(day, getter)
                if res['complete']:
                    return score(e, res), None
            except Exception:
                return None, 'results_unavailable'
            return None, 'pending'
        val, why = _live_entry(day, getter, snap_root)
        return (val, None) if val and val.get('summary') else (None, why)

    shown, why_y = resolve(y)
    if not shown:
        notes.append({'no_snapshot': f'No saved pre-game predictions for {short_day(y)}.',
                      'not_pregame': f'The saved {short_day(y)} snapshot was written after puck drop, so it is not a clean pre-game record.',
                      'pending': f'{short_day(y)} results are not final yet.',
                      'results_unavailable': f'{short_day(y)} results could not be loaded from the NHL feed.'}.get(why_y, f'No {short_day(y)} data.'))
        cands = sorted({d for d in entries if d < y} | {p.stem for p in Path(snap_root).glob('????-??-??.json') if p.stem < y}, reverse=True)
        for d in cands[:lookback]:
            shown, _ = resolve(d)
            if shown:
                notes.append(f'Showing the most recent completed slate: {short_day(d)}.')
                break
    for d, e in entries.items():   # keep scored on-the-fly results in the trend too
        if not e.get('summary') and shown and d == shown['day']:
            entries[d] = shown
    if shown:
        entries[shown['day']] = shown
    pending = [e for d, e in sorted(entries.items()) if not e.get('summary') and d > (shown or {}).get('day', '')]
    return {'yesterday': y, 'shown': shown, 'notes': notes, 'trend': trend(list(entries.values())),
            'pending': pending[-1] if pending else None}


# ------------------------------------------------------------------------------------------------ presentation
CSS = ('<style>.v55 .npacc{margin:14px 0 6px;padding:14px 16px;border-radius:18px;border:1px solid color-mix(in srgb,var(--neon) 30%,transparent);'
       'background:linear-gradient(135deg,rgba(56,225,255,.07),rgba(178,107,255,.08));min-width:0}'
       '.v55 .npacc-h{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px}'
       '.v55 .npacc-h b{color:var(--ink);font:800 .95rem var(--fd);letter-spacing:.08em;text-transform:uppercase}'
       '.v55 .npacc-h span{color:var(--neon);font:700 .86rem var(--fb);font-variant-numeric:tabular-nums}'
       '.v55 .npacc p{margin:6px 0 0;color:var(--mut);font-size:.82rem;line-height:1.45}'
       '.v55 .npacc-tw{margin-top:8px;overflow-x:auto;-webkit-overflow-scrolling:touch}'
       '.v55 .npacc-t{width:100%;border-collapse:collapse;font-size:.82rem;color:var(--ink);font-variant-numeric:tabular-nums}'
       '.v55 .npacc-t th{padding:4px 6px;text-align:left;color:var(--mut);font:700 .76rem var(--fb);letter-spacing:.06em;text-transform:uppercase;white-space:nowrap;border-bottom:1px solid var(--line)}'
       '.v55 .npacc-t td{padding:5px 6px;border-bottom:1px solid var(--line);vertical-align:top}'
       '.v55 .npacc-t td.n{white-space:nowrap;text-align:right}.v55 .npacc-t th.n{text-align:right}'
       '.v55 .npacc-t tr.top td:first-child{box-shadow:inset 2px 0 0 var(--neon)}'
       '.v55 .npacc-t .ok{color:var(--ok);font-weight:800}.v55 .npacc-t .dim{color:var(--dim)}'
       '.v55 .npacc details summary{cursor:pointer;color:var(--neon);font:700 .82rem var(--fb);min-height:44px;display:flex;align-items:center}'
       '.v55 .npacc-tr{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;margin-top:8px;color:var(--mut);font-size:.82rem}'
       '.v55 .npacc-tr svg{flex:none}.v55 .npacc-tr b{color:var(--ink)}'
       '.v55 .npacc-empty{color:var(--mut);font-size:.86rem;text-align:left}.v55 .npacc-h{justify-content:flex-start;text-align:left}'
       '.v55 .npacc-t td:first-child{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:0;width:100%}'
       '.v55 .npacc{display:block;width:100%;box-sizing:border-box;text-align:left;align-self:stretch}.v55 .npacc-tw,.v55 .npacc details{width:100%}.v55 .npacc-t td.n,.v55 .npacc-t td:nth-child(2){width:1%}'
       '.v55 .npacc,.v55 .npacc p{text-align:left}.v55 .npacc-tw{max-width:720px}'
       '.v55 .npacc-tr{justify-content:flex-start}.v55 .npacc-t .sn{display:none}@media (max-width:600px){.v55 .npacc{padding:12px}.v55 .npacc-t th{letter-spacing:0;padding:4px 3px}.v55 .npacc-t td{padding:5px 3px}.v55 .npacc-t .fn{display:none}.v55 .npacc-t .sn{display:inline}}'
       # V5.9 fix (scored-flag report): G column = that night's goals for EVERY row; legend says the cyan edge is the
       # model's pre-game top 10 (it never meant 'scored').
       '.v55 .npacc-t td.g{width:1%;white-space:nowrap;text-align:right;color:var(--ok);font-weight:800}.v55 .npacc-t th.g{text-align:right}'
       '.v55 .npacc p.npacc-lg{margin:6px 0 0;font-size:.76rem}.v55 .npacc-lg i{display:inline-block;width:3px;height:.9em;margin:0 5px -1px 0;background:var(--neon);border-radius:2px}@media (max-width:600px){.v55 .npacc-t .gx{display:none}.v55 .npacc-t th.n{white-space:normal}.v55 .npacc-t td.g{padding-left:1px;font-size:.8rem}}@media (max-width:360px){.v55 .npacc-t td,.v55 .npacc-t th{padding-left:2px;padding-right:2px}}'
       # V5.9: 'Model top 10 (pre-game)' list - rank column narrow, the name column takes the width and ellipsizes
       '.v55 .npacc-top .npacc-t td:first-child{max-width:none;width:1%;overflow:visible}'
       '.v55 .npacc-top .npacc-t td:nth-child(2){white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:0;width:100%}</style>')


def _pct(p):
    return '—' if p is None else f'{p * 100:.0f}%'


def spark(nights, w=96, h=22):
    pts = [x['rate'] for x in nights if x['rate'] is not None]
    if len(pts) < 2:
        return ''
    step = w / (len(pts) - 1)
    xy = ' '.join(f'{i * step:.1f},{h - 2 - v * (h - 4):.1f}' for i, v in enumerate(pts))
    return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Top-10 hit rate, last {len(pts)} nights">'
            f'<polyline points="{xy}" fill="none" stroke="var(--neon)" stroke-width="2" stroke-linejoin="round"/></svg>')


def snapshot_positions(day, snap_root=SNAP_DIR):
    """V5.9: {pid: Position} from that day's saved slate rankings (roster data). {} if missing."""
    try:
        snap = _load_snap(day, snap_root) or {}
        return {str(int(float(r['Player ID']))): str(r['Position']).strip().upper() for r in snap.get('rankings') or []
                if isinstance(r, dict) and r.get('Player ID') not in (None, '') and r.get('Position')}
    except Exception:
        return {}


def calib_html(night, pooled, base=None):
    """Brier / log loss line + reliability table (every priced skater; lower Brier / log loss = better)."""
    import v55_ui as v5
    esc = v5.esc
    if not night and not pooled:
        return ('<p class="npacc-cal">Calibration (Brier, log loss): n/a for this night (logged before every priced '
                'skater was kept).</p>')
    parts = []
    if night:
        parts.append(f'Night: Brier <b>{night["brier"]:.3f}</b> · log loss <b>{night["log_loss"]:.3f}</b> ({night["n"]} skaters)')
    if pooled:
        parts.append(f'Last {pooled["nights"]} scored night{"s" if pooled["nights"] != 1 else ""}: Brier <b>{pooled["brier"]:.3f}</b> · '
                     f'log loss <b>{pooled["log_loss"]:.3f}</b> ({pooled["n"]} skaters)')
    rel = (pooled or night or {}).get('reliability') or []
    if base is not None:
        parts.append(_baseline_line(night, pooled, base))
    rows_ = ''.join(f'<tr><td>{esc(b["bucket"])}</td><td class="n">{b["n"]}</td><td class="n">{_pct(b["mean_pred"])}</td>'
                    f'<td class="n">{_pct(b["observed"])}</td></tr>' for b in rel)
    table = (f'<details><summary>Reliability table (predicted vs actually scored)</summary><div class="npacc-tw"><table class="npacc-t">'
             f'<thead><tr><th>Model chance</th><th class="n">Skaters</th><th class="n">Avg predicted</th><th class="n">Scored</th></tr></thead>'
             f'<tbody>{rows_}</tbody></table></div></details>') if rel else ''
    return f'<p class="npacc-cal">{" · ".join(parts)}. Lower is better.</p>{table}'


def _baseline_line(night, pooled, base):
    """'Shots-share baseline: log loss X (night) / Y (pooled) · model PASS|FAIL (model log loss <= baseline)'."""
    nb, pb = (base.get('night') or {}).get('calibration'), (base.get('pooled') or {}).get('calibration')
    if not nb and not pb:
        return 'Shots-share baseline: n/a for this night (logged before the baseline was saved)'
    bits = []
    if nb:
        bits.append(f'night log loss <b>{nb["log_loss"]:.3f}</b>')
    if pb:
        bits.append(f'last {pb["nights"]} log loss <b>{pb["log_loss"]:.3f}</b>')
    chk = baseline_check(night, nb) if nb else None
    pchk = baseline_check((base.get('pooled') or {}).get('model_calibration'), pb) if pb else None
    verdict = pchk if pchk is not None else chk
    tag = '' if verdict is None else (' · model <b class="ok">PASS</b>' if verdict else ' · model <b>FAIL</b>')
    return f'Shots-share baseline: {" · ".join(bits)}{tag} (rule: model log loss ≤ baseline)'


def top10_html(shown):
    """V5.9: collapsed 'Model top 10 (pre-game)' list: the frozen pre-game model-rank 1..TOP_N picks with rank, name,
    team, Model % and a check on those who scored (player-id match, the same rule as the top-10 hit count). Rows carry
    no class (the scorer-table rows keep theirs) and names use &nbsp; like the scorer table, so the page-wide
    scored-tonight pass never badges this past night."""
    import v55_ui as v5
    esc = v5.esc
    top = sorted((p for p in shown.get('players') or [] if p[4] is not None), key=lambda p: p[4])[:TOP_N]
    if not top:
        return ''
    goals = {int(x[0]): int(x[3]) for x in ((shown.get('results') or {}).get('scorers') or [])}
    hit = sum(1 for p in top if int(p[0]) in goals)

    def tr_(p):
        nm = str(p[1] or '')
        short = (nm.split(' ', 1)[0][:1] + '. ' + nm.split(' ', 1)[1]) if ' ' in nm else nm
        g = goals.get(int(p[0]))
        mark = (f'<span class="ok" title="Scored {g} goal{"s" if g != 1 else ""}">✓</span>' if g
                else '<span class="dim" title="Did not score">·</span>')
        return (f'<tr><td class="n">#{p[4]}</td><td><span class="fn">{esc(nm).replace(" ", "&nbsp;")}</span>'
                f'<span class="sn" title="{esc(nm)}">{esc(short)}</span></td><td>{esc(p[2])}</td>'
                f'<td class="n">{_pct(p[3])}</td><td class="n">{mark}</td></tr>')
    return (f'<details class="npacc-top"><summary>Model top {len(top)} (pre-game) · {hit} scored</summary><div class="npacc-tw">'
            '<table class="npacc-t"><thead><tr><th class="n">Rank</th><th>Player</th><th>Team</th><th class="n">Model %</th>'
            f'<th class="n" title="Scored that night">Scored</th></tr></thead><tbody>{"".join(tr_(p) for p in top)}</tbody></table></div></details>')


def card_html(v, max_rows=8, snap_root=SNAP_DIR):
    import position_badge_v59 as pb
    import v55_ui as v5
    esc = v5.esc
    shown, tr = v.get('shown'), v.get('trend') or {}
    notes = ' '.join(esc(n) for n in v.get('notes') or [])
    pend = v.get('pending')
    pend_line = (f'<p>{esc(short_day(pend["day"]))} is logged pre-game ({pend.get("n_players", 0)} skaters priced, '
                 f'{len((pend.get("parlay") or {}).get("legs") or [])}-leg parlay); it is scored once its games are final.</p>') if pend else ''
    if not shown:
        return (f'{CSS}<section class="npacc" aria-label="Daily accuracy snapshot"><div class="npacc-h"><b>Model accuracy · yesterday</b></div>'
                f'<p class="npacc-empty">{notes + " " if notes else ""}No completed slate with saved pre-game predictions yet, so there is '
                f'nothing to score. The running trend starts with the first scored night.</p>{pend_line}</section>')
    s = shown['summary']
    flags_on = s.get('flag_n') is not None
    sb = s.get('baseline') or {}
    head = (f'{short_day(shown["day"])} · {s["n_scorers"]} scorers · model top-{s["top_n"]} hit {s["top_hits"]}/{s["top_n"]}'
            + (f' (shots-share {sb["top_hits"]}/{sb["top_n"]})' if sb.get('top_n') else '')
            + (f' · NP leaderboard top-{s["np_top_n"]} hit {s["np_top_hits"]}/{s["np_top_n"]}' if s.get('np_top_n') else '')
            + (f' · parlay {s["parlay_hits"]}/{s["parlay_legs"]} legs' if s['parlay_legs'] else ''))
    rs = rows(shown, snapshot_positions(shown['day'], snap_root))
    top = {p[0] for p in sorted(shown.get('players') or [], key=lambda p: p[4])[:TOP_N]}

    def tr_(r):
        rank = f'#{r["rank"]}' if r['rank'] else '<span class="dim">—</span>'
        tip = f' title="NP statistical rank #{r["np_rank"]}"' if r.get('np_rank') else ''
        nm = r['name'] or ''
        short = (nm.split(' ', 1)[0][:1] + '. ' + nm.split(' ', 1)[1]) if ' ' in nm else nm
        # V5.9 fix: the full name uses &nbsp; so the page-wide 'scored tonight' name pass (scorers_tonight_v58.mark_html,
        # keyed on the SELECTED slate) never badges these rows: the card is a past night, its own G column says who scored.
        name = (f'<span class="fn">{esc(nm).replace(" ", "&nbsp;")}</span><span class="sn" title="{esc(nm)}">{esc(short)}</span>'
                + pb.goalie_badge(pb.position_of(r)))
        flag = (f'<td class="n">{"<span class=ok>✓</span>" if r["flag"] else "·"}</td>') if flags_on else ''
        return (f'<tr class="{"top" if r["pid"] in top else ""}"><td>{name}</td><td>{esc(r["team"])}</td>'
                f'<td class="g" title="Scored {r["goals"]} goal{"s" if r["goals"] != 1 else ""} on {esc(short_day(shown["day"]))}">✓<span class="gx"> </span>{r["goals"]}G</td>'
                f'<td class="n">{_pct(r["p"])}</td>'
                f'<td class="n"{tip}>{rank}</td><td class="n">{"<span class=ok>✓</span>" if r["parlay"] else "·"}</td>{flag}</tr>')
    th = ('<tr><th>Scorer</th><th>Team</th><th class="g" title="Goals that night">G</th><th class="n">Model %</th><th class="n">Rank</th>'
          f'<th class="n" title="{esc(PARLAY_NOTE)}">Parlay ✓</th>{"<th class=n>Flag</th>" if flags_on else ""}</tr>')
    body = ''.join(tr_(r) for r in rs[:max_rows])
    more = ''.join(tr_(r) for r in rs[max_rows:])
    legend = (f'<p class="npacc-lg">Every row scored on {esc(short_day(shown["day"]))} (G = goals). '
              f'<i aria-hidden="true"></i>Cyan edge = model pre-game top {s["top_n"]}, not a scored marker.</p>')
    table = legend + f'<div class="npacc-tw"><table class="npacc-t"><thead>{th}</thead><tbody>{body}</tbody></table></div>'
    if more:
        table += (f'<details><summary>Show all {len(rs)} scorers</summary><div class="npacc-tw"><table class="npacc-t"><thead>{th}</thead>'
                  f'<tbody>{more}</tbody></table></div></details>')
    table += top10_html(shown)
    n = tr.get('nights') or []
    trend_line = ''
    tb = tr.get('baseline') or {}
    tnp = tr.get('np')
    if n:
        trend_line = (f'<div class="npacc-tr"><span>Last {len(n)} night{"s" if len(n) != 1 else ""}: top-10 hit <b>{tr["top_hits"]}/{tr["top_n"]}</b>'
                      f' ({_pct(tr["top_rate"])})'
                      + (f' · NP leaderboard <b>{tnp["top_hits"]}/{tnp["top_n"]}</b>'
                         + (f' ({tnp["nights"]} night{"s" if tnp["nights"] != 1 else ""})' if tnp['nights'] != len(n) else '')
                         if tnp else '')
                      + (f' · shots-share baseline <b>{tb["top_hits"]}/{tb["top_n"]}</b>' if tb.get('top_n') else '')
                      + f'</span>{spark(n)}<span>scorers averaged <b>{_pct(tr["avg_p_scorers"])}</b> model chance vs '
                      f'<b>{_pct(tr["mean_p"])}</b> slate average · <b>{_pct(tr["realized"])}</b> of priced skaters scored</span></div>')
    trend_line += calib_html(s.get('calibration'), tr.get('calibration'), {'night': sb, 'pooled': tb})
    unpriced = s['n_scorers'] - s['n_modeled_scorers']
    foot = (f'<p class="npacc-f">Pre-game chances frozen from the saved slate ({esc(str(shown.get("snapshot_at", ""))[:16].replace("T", " "))} UTC); '
            f'real NHL goals matched by player ID; marked rows = model top {s["top_n"]}. '
            f'{"Parlay ✓ = " + esc(PARLAY_NOTE) + ". " if s["parlay_legs"] else ""}'
            f'{"" if flags_on else esc(FLAG_NA.capitalize()) + ". "}'
            f'{f"{unpriced} unpriced (under 3 GP / not on slate)." if unpriced else ""}'
            f'{provenance_line(shown)}</p>')
    return (f'{CSS}<section class="npacc" aria-label="Daily accuracy snapshot"><div class="npacc-h"><b>Model accuracy</b><span>{esc(head)}</span></div>'
            f'{f"<p>{notes}</p>" if notes else ""}{table}{trend_line}{foot}{pend_line}</section>')


def home_html(now=None, getter=None):
    """Card entry point (never raises). V5.9: shown on the Prediction Models tab (tabs/predmodels.py), no longer on
    Home; the name is kept so existing callers and tests stay valid."""
    try:
        return card_html(view(now, getter))
    except Exception as exc:
        return (f'{CSS}<section class="npacc"><div class="npacc-h"><b>Model accuracy</b></div>'
                f'<p class="npacc-empty">Accuracy snapshot unavailable ({type(exc).__name__}).</p></section>')


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='V5.8 Home accuracy log')
    ap.add_argument('command', choices=['update', 'backfill', 'show'])
    a = ap.parse_args()
    if a.command == 'update':
        update()
    elif a.command == 'backfill':
        backfill()
    else:
        print(json.dumps({k: v for k, v in view().items() if k != 'shown'}, indent=1, default=str)[:4000])
    sys.exit(0)

