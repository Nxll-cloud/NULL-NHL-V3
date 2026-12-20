"""V5.9 goalie weakness by shooter position on Home goalie rows (display only; the next-goal model is untouched).

Which skater position (C / LW / RW / D) beats a goalie more than the league does. REAL NHL data only:

Data (api-web.nhle.com, cached on disk, never raises, offline -> no chip):
  1. ``player/{goalie}/game-log/{season}/{2|3}`` via goalie_weak_v59.goalie_games (same cache): every game he played.
  2. ``gamecenter/{id}/play-by-play`` for his games in the WINDOW (current + previous season, regular season +
     playoffs, before the slate day): each shot on goal / goal with ``goalieInNetId`` = him, shooter position from the
     game's ``rosterSpots.positionCode``. All strengths (5v5, PP, PK) count; empty-net events (no goalie in net) and
     shootouts are excluded. Per game only compact per-goalie counts are cached (tiny files, schema SCHEMA = 2):
     per shooter {shooter_id: [shots, goals]} (+ his name / position / team in that game) and per opposing club
     {team: [shots, goals]}. Schema-1 files (position counts only) are re-extracted once; if the refetch fails
     their position counts still feed the position chip (the shooter/team tables just skip those games).
  3. V6.9 leaderboard (``leaderboard`` / ``team_table``): the SAME play-by-play summed over every club he faced.

Baseline: LEAGUE = every 2025-26 regular-season game (1312 play-by-plays, same rules): goals / shots by position.
Defensemen score far less per shot (5.9%) than forwards (~12%), so each position is judged against its OWN rate.

Marker (shrinkage, so small samples never trigger):
  shrunk rate(pos) = (G + K x p_pos) / (S + K), ratio(pos) = shrunk / p_pos   (K ghost shots at the league rate)
  overall = his goals / the goals a league-average goalie allows on his position mix
  Weak vs X when S(X) >= MIN_SHOTS, ratio(X) >= MIN_RATIO and ratio(X) >= overall x REL_RATIO (so a goalie who is
  simply bad against everyone is not tagged weak vs one position); the largest qualifying ratio wins.
  'Most G' = the position with the biggest share of his goals (needs MIN_GOALS_SHARE goals) - mostly reflects how many
  shots each position takes, so it is shown as a share, never as a weakness.
"""
from __future__ import annotations

import team_names   # V8.4: canonical team abbreviations / names
import html as _html
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import goalie_weak_v59 as gweak
import h2h_v56 as h2h

API = gweak.API
CACHE_DIR = Path(os.environ.get('PLAYBOOK_GPOS_CACHE', Path(__file__).resolve().parent / 'data' / 'goalie_pos_cache'))
CACHE_CAP_BYTES = 6 * 1024 * 1024      # V6.9: records now carry shooters (~1.5 KB/game, was ~0.3 KB)
SCHEMA = 2
POS = ('C', 'L', 'R', 'D')
LABEL = {'C': 'C', 'L': 'LW', 'R': 'RW', 'D': 'D'}
NAME = {'C': 'centers', 'L': 'left wings', 'R': 'right wings', 'D': 'defensemen'}
# 2025-26 regular season, all 1312 games, shots = SOG + goals, empty net + shootout excluded: (shots, goals)
LEAGUE = {'C': (24911, 2993), 'L': (13637, 1673), 'R': (13852, 1729), 'D': (20144, 1183)}
LEAGUE_SRC = '2025-26 NHL regular season (1312 games)'
K, MIN_SHOTS, MIN_RATIO, REL_RATIO, MIN_GOALS_SHARE = 150, 100, 1.15, 1.05, 20
WINDOW_SEASONS = 2
DONE = ('OFF', 'FINAL')


def _esc(v):
    return _html.escape(str(v if v is not None else ''), quote=True)


def league_rate(pos):
    s, g = LEAGUE[pos]
    return g / s


def window(current_season, n=WINDOW_SEASONS):
    return h2h.seasons_since(current_season, 20002001)[-n:]


def window_label(current_season, n=WINDOW_SEASONS):
    seasons = window(current_season, n)
    return f'{h2h.season_label(seasons[0])} to {h2h.season_label(seasons[-1])}'


def extract(pbp):
    """play-by-play -> compact schema-2 record.

    {'v': 2, 'game_id', 'state',
     'g': {goalie_id: {'s': {shooter_id: [shots, goals]}, 't': {shooter_team: [shots, goals]}}},
     'p': {shooter_id: [name, position, team]}}      (only shooters who took a counted shot). Shots = SOG + goals."""
    pbp = pbp or {}
    abbr = {}
    for side in ('awayTeam', 'homeTeam'):
        t = pbp.get(side) or {}
        if t.get('id') is not None:
            abbr[t['id']] = team_names.code_or_raw(t.get('abbrev')) or ''
    pos, names, rteam = {}, {}, {}
    for s in pbp.get('rosterSpots') or []:
        try:
            pid = int(s['playerId'])
        except (KeyError, TypeError, ValueError):
            continue
        pos[pid] = s.get('positionCode')
        names[pid] = ' '.join(x for x in ((s.get('firstName') or {}).get('default', ''), (s.get('lastName') or {}).get('default', '')) if x)
        rteam[pid] = abbr.get(s.get('teamId'), '')
    out, who = {}, {}
    for e in pbp.get('plays') or []:
        kind = e.get('typeDescKey')
        if kind not in ('shot-on-goal', 'goal') or (e.get('periodDescriptor') or {}).get('periodType') == 'SO':
            continue
        d = e.get('details') or {}
        goalie = d.get('goalieInNetId')
        shooter = d.get('scoringPlayerId') if kind == 'goal' else d.get('shootingPlayerId')
        if goalie is None or shooter is None:      # empty net / unknown shooter
            continue
        sid = int(shooter)
        p = pos.get(sid)
        if p not in POS:
            continue
        team = abbr.get(d.get('eventOwnerTeamId')) or rteam.get(sid, '')
        g = out.setdefault(str(int(goalie)), {'s': {}, 't': {}})
        is_goal = int(kind == 'goal')
        for bucket, key in ((g['s'], str(sid)), (g['t'], team)):
            if not key:
                continue
            c = bucket.setdefault(key, [0, 0])
            c[0] += 1
            c[1] += is_goal
        who[str(sid)] = [names.get(sid, ''), p, team]
    return {'v': SCHEMA, 'game_id': int(pbp.get('id') or 0), 'state': pbp.get('gameState'), 'g': out, 'p': who}


def migrate(rec):
    """Schema-1 record ({'g': {goalie: {pos: [shots, goals]}}}) -> schema-2 shape that only carries position counts
    ('pos' per goalie, no shooters/teams). Used when the play-by-play cannot be refetched; leaderboards skip such games."""
    g = {gid: {'pos': {p: list(c) for p, c in (pc or {}).items() if p in POS}, 's': {}, 't': {}, 'legacy': True}
         for gid, pc in ((rec or {}).get('g') or {}).items()}
    return {'v': SCHEMA, 'game_id': int((rec or {}).get('game_id') or 0), 'state': (rec or {}).get('state'), 'g': g, 'p': {},
            'legacy': True}


def _cache_path(game_id, root):
    return Path(root) / f'gpos_{int(game_id)}.json'


def game_counts(game_id, getter, root=None, timeout=15):
    """Cached per-goalie counts for one finished game. Returns (record or None, error or None).
    A schema-1 file on disk is refetched once (and overwritten); if that fails its position counts are kept via migrate()."""
    root = Path(root or CACHE_DIR)
    rec = gweak._read(_cache_path(game_id, root))
    if isinstance(rec, dict) and rec.get('v') == SCHEMA:
        return rec, None
    legacy = rec if isinstance(rec, dict) and isinstance(rec.get('g'), dict) else None
    try:
        r = getter(f'{API}gamecenter/{int(game_id)}/play-by-play', timeout=timeout)
        r.raise_for_status()
        rec = extract(r.json())
    except Exception as exc:
        err = f'pbp {game_id}: {type(exc).__name__}'
        return (migrate(legacy), err) if legacy else (None, err)
    rec['game_id'] = int(game_id)
    if rec.get('state') in DONE:
        gweak._write(_cache_path(game_id, root), rec)
    return rec, None


def _goalie_pos_counts(gd, who):
    """One goalie entry of a record -> {pos: [shots, goals]} (schema 2 derives it from the shooters, legacy has it)."""
    if 'pos' in gd:
        return gd['pos']
    out = {}
    for sid, (s, g) in (gd.get('s') or {}).items():
        p = (who.get(sid) or ['', '', ''])[1]
        if p in POS:
            c = out.setdefault(p, [0, 0])
            c[0] += int(s)
            c[1] += int(g)
    return out


def split(records, goalie_id):
    """Sum per-game records -> {pos: {'shots', 'goals'}} for this goalie."""
    out = {p: {'shots': 0, 'goals': 0} for p in POS}
    gid = str(int(goalie_id))
    for rec in records or []:
        gd = (rec.get('g') or {}).get(gid)
        if not gd:
            continue
        pc = _goalie_pos_counts(gd, rec.get('p') or {}) if rec.get('v') == SCHEMA else gd
        for p, (s, g) in pc.items():
            if p in out:
                out[p]['shots'] += int(s)
                out[p]['goals'] += int(g)
    return out


def aggregate(records, goalie_id):
    """Per-game schema-2 records -> every shooter and every club that took shots on this goalie.

    {'shooters': {id: {'id','name','pos','team','shots','goals','games','multi'}}, 'teams': {abbrev: {'shots','goals','games'}}, 'games': n}
    ``team`` is the shooter's club in his most recent game vs this goalie (as-of team); the totals span all clubs.
    Records without shooter detail (schema-1 leftovers) are skipped and not counted in 'games'."""
    gid = str(int(goalie_id))
    shooters, teams, games = {}, {}, 0
    for rec in sorted((r for r in records or [] if r.get('v') == SCHEMA), key=lambda r: int(r.get('game_id') or 0)):
        gd = (rec.get('g') or {}).get(gid)
        if not gd or gd.get('legacy') or not gd.get('s'):
            continue
        games += 1
        who = rec.get('p') or {}
        for sid, (s, g) in gd['s'].items():
            name, pos, team = (who.get(sid) or ['', '', ''])[:3]
            d = shooters.setdefault(sid, {'id': int(sid), 'name': '', 'pos': '', 'team': '', 'shots': 0, 'goals': 0, 'games': 0,
                                          'multi': 0})
            d['shots'] += int(s)
            d['goals'] += int(g)
            d['games'] += 1
            d['multi'] += int(int(g) >= 2)     # V7.4: games with 2+ goals on him (Two-Goal Watch)
            d['name'], d['pos'], d['team'] = name or d['name'], pos or d['pos'], team or d['team']   # later games overwrite
        for team, (s, g) in (gd.get('t') or {}).items():
            t = teams.setdefault(team, {'shots': 0, 'goals': 0, 'games': 0})
            t['shots'] += int(s)
            t['goals'] += int(g)
            t['games'] += 1
    return {'shooters': {int(k): v for k, v in shooters.items()}, 'teams': teams, 'games': games}


def load(goalie_id, day, current_season, getter, root=None, gweak_root=None, workers=6, timeout=15):
    """Goalie id -> {'goalie_id', 'split', 'games', 'window', 'errors'}. Never raises."""
    errors = []
    try:
        seasons = window(current_season)
        games, errs = gweak.goalie_games(goalie_id, day, current_season, getter, root=gweak_root, timeout=timeout)
        errors += errs
        keep = {str(s)[:4] for s in seasons}
        ids = sorted({g['game_id'] for g in games if str(g['game_id'])[:4] in keep})
        with ThreadPoolExecutor(max(1, workers)) as ex:
            got = list(ex.map(lambda i: game_counts(i, getter, root, timeout), ids))
        recs = [r for r, _ in got if r]
        errors += [e for _, e in got if e]
        try:
            h2h.prune(root or CACHE_DIR, CACHE_CAP_BYTES)
        except Exception:
            pass
        agg = aggregate(recs, goalie_id)
        return {'goalie_id': int(goalie_id), 'split': split(recs, goalie_id), 'games': len(recs), 'games_listed': len(ids),
                'shooters': agg['shooters'], 'teams': agg['teams'], 'detail_games': agg['games'],
                'window': window_label(current_season), 'day': str(day), 'errors': errors}
    except Exception as exc:
        return {'goalie_id': goalie_id, 'split': split([], goalie_id or 0), 'games': 0, 'shooters': {}, 'teams': {},
                'detail_games': 0, 'window': '', 'errors': errors + [f'goalie pos: {type(exc).__name__}']}


# ---- V7.9 load time: warm every slate goalie's disk cache at once ----------------------------------------------------
_WARMED = {}              # (goalie_id, day, season) -> True; bounded below
_WARMED_CAP = 512


def prefetch(goalie_ids, day, current_season, getter, root=None, gweak_root=None, workers=12, timeout=15):
    """Fill the SAME disk caches load() reads (goalie game logs + finished-game play-by-play) for several goalies at
    once: their logs in parallel, then the union of their window games (goalies of the same clubs share most games)
    in one pool. load() then reads disk instead of fetching each goalie's ~40-80 games one goalie after another.
    Cache warm-up only: outputs are unchanged. Already-warmed goalies are skipped. Returns the number of games
    checked. Never raises."""
    try:
        ids = []
        for g in goalie_ids or ():
            s = str(g or '').strip().removesuffix('.0')
            if s.isdigit() and (int(s), str(day), str(current_season)) not in _WARMED and int(s) not in ids:
                ids.append(int(s))
        if not ids:
            return 0
        keep = {str(s)[:4] for s in window(current_season)}
        with ThreadPoolExecutor(max(1, min(workers, len(ids)))) as ex:
            logs = list(ex.map(lambda gid: gweak.goalie_games(gid, day, current_season, getter, root=gweak_root,
                                                               timeout=timeout)[0], ids))
        game_ids = sorted({g['game_id'] for games in logs for g in games if str(g['game_id'])[:4] in keep})
        if game_ids:
            with ThreadPoolExecutor(max(1, min(workers, len(game_ids)))) as ex:
                list(ex.map(lambda i: game_counts(i, getter, root, timeout), game_ids))
        if len(_WARMED) > _WARMED_CAP:
            _WARMED.clear()
        for gid in ids:
            _WARMED[(gid, str(day), str(current_season))] = True
        return len(game_ids)
    except Exception:
        return 0


# ---- V6.9 "who scores most on this goalie" ----------------------------------------------------------------------------
MIN_SHOTS_RATE = 10        # per-shot ranking floor: a shooter needs this many SOG vs him (shrinkage does the rest)
TOP_N = 10
TEAM_TOP = 6


def shrink_player(goals, shots, pos):
    """(shrunk goals per shot, league rate used). Same shrinkage as goalie_weak_v59.player_marker (K_PLAYER ghost shots),
    but pulled toward the league rate of the shooter's OWN position (D score ~5.9%/shot, forwards ~12%)."""
    p0 = league_rate(pos) if pos in POS else gweak.P0
    return (goals + gweak.K_PLAYER * p0) / (shots + gweak.K_PLAYER), p0


def leaderboard(data, by='goals', top=TOP_N, min_shots=MIN_SHOTS_RATE):
    """load() output -> ranked rows of the shooters who scored on this goalie (>= 1 G), across EVERY club he faced.

    by='goals': goals desc, then shrunk rate, then fewer shots, then name.
    by='rate' : shrunk goals/shot desc among shooters with >= ``min_shots`` SOG, then goals, fewer shots, name.
    Row: rank, id, name, pos, label, team (as-of), goals, shots, games, rate (raw), adj (shrunk), p0, ratio (adj / p0)."""
    rows = []
    for d in ((data or {}).get('shooters') or {}).values():
        if d['goals'] < 1 or d['shots'] < 1:
            continue
        adj, p0 = shrink_player(d['goals'], d['shots'], d['pos'])
        rows.append({'id': d['id'], 'name': d['name'] or f'#{d["id"]}', 'pos': d['pos'], 'label': LABEL.get(d['pos'], '—'),
                     'team': d['team'], 'goals': d['goals'], 'shots': d['shots'], 'games': d['games'],
                     'rate': d['goals'] / d['shots'], 'adj': adj, 'p0': p0, 'ratio': adj / p0})
    if by == 'rate':
        rows = [r for r in rows if r['shots'] >= min_shots]
        rows.sort(key=lambda r: (-r['adj'], -r['goals'], r['shots'], r['name']))
    else:
        rows.sort(key=lambda r: (-r['goals'], -r['adj'], r['shots'], r['name']))
    for i, r in enumerate(rows[:top], 1):
        r['rank'] = i
    return rows[:top]


def team_table(data, top=TEAM_TOP):
    """load() output -> clubs ranked by goals scored on him: goals, shots against, save %, and the shrunk ratio of that
    club's goals/shot against HIS OWN overall rate (K_TEAM ghost shots, same as the Home team marker)."""
    teams = (data or {}).get('teams') or {}
    shots = sum(t['shots'] for t in teams.values())
    goals = sum(t['goals'] for t in teams.values())
    if shots <= 0 or goals <= 0:
        return []
    own = goals / shots
    rows = [{'team': k, 'goals': t['goals'], 'shots': t['shots'], 'games': t['games'], 'sv': 1 - t['goals'] / t['shots'],
             'ratio': ((t['goals'] + gweak.K_TEAM * own) / (t['shots'] + gweak.K_TEAM)) / own} for k, t in teams.items() if t['shots']]
    rows.sort(key=lambda r: (-r['goals'], -r['ratio'], r['team']))
    return rows[:top]


def team_split(data, team):
    """Per-club numbers in the shape goalie_weak_v59.team_marker expects (from this goalie's play-by-play, all clubs)."""
    teams = (data or {}).get('teams') or {}
    t = teams.get(team) or {'shots': 0, 'goals': 0, 'games': 0}
    return {'sa': t['shots'], 'ga': t['goals'], 'gp': t['games'], 'sa_all': sum(x['shots'] for x in teams.values()),
            'ga_all': sum(x['goals'] for x in teams.values()), 'gp_all': (data or {}).get('detail_games', 0)}


def shooter_h2h(data):
    """{shooter_id: {'sog', 'goals', 'games'}} in the shape goalie_weak_v59.annotate / h2h_v56 expect, all clubs."""
    return {int(k): {'sog': d['shots'], 'goals': d['goals'], 'games': d['games']}
            for k, d in ((data or {}).get('shooters') or {}).items()}


def pairs_for(data):
    """{(shooter_id, goalie_id): {'sog','goals','games'}} (h2h_v56.aggregate shape) from this goalie's all-club data."""
    gid = int((data or {}).get('goalie_id') or 0)
    return {(sid, gid): h for sid, h in shooter_h2h(data).items()} if gid else {}


def marker(data):
    """load() output -> chip data or None (no shots at all)."""
    sp = (data or {}).get('split') or {}
    shots = sum(sp.get(p, {}).get('shots', 0) for p in POS)
    goals = sum(sp.get(p, {}).get('goals', 0) for p in POS)
    if shots <= 0:
        return None
    expected = sum(sp.get(p, {}).get('shots', 0) * league_rate(p) for p in POS)
    overall = goals / expected if expected else 1.0
    rows = {}
    for p in POS:
        s, g = sp.get(p, {}).get('shots', 0), sp.get(p, {}).get('goals', 0)
        lg = league_rate(p)
        shrunk = (g + K * lg) / (s + K)
        rows[p] = {'shots': s, 'goals': g, 'sv': (1 - g / s) if s else None, 'league_sv': 1 - lg,
                   'ratio': shrunk / lg, 'share': g / goals if goals else 0.0}
    ok = [p for p in POS if rows[p]['shots'] >= MIN_SHOTS and rows[p]['ratio'] >= MIN_RATIO
          and rows[p]['ratio'] >= overall * REL_RATIO]
    weak = max(ok, key=lambda p: rows[p]['ratio']) if ok else None
    most = max(POS, key=lambda p: (rows[p]['goals'], -rows[p]['shots'])) if goals >= MIN_GOALS_SHARE else None
    return {'weak': weak, 'ratio': rows[weak]['ratio'] if weak else None, 'most': most,
            'most_share': rows[most]['share'] if most else None, 'rows': rows, 'shots': shots, 'goals': goals,
            'overall': overall, 'games': data.get('games', 0), 'window': data.get('window', '')}


def tooltip(m, name=''):
    lines = [f'{name + ": " if name else ""}goals / shots on goal by shooter position, {m["window"]} '
             f'({m["games"]} GP, reg. season + playoffs, all strengths, empty net + shootout excluded)']
    for p in POS:
        r = m['rows'][p]
        sv = f'{r["sv"]:.3f}' if r['sv'] is not None else '-'
        lines.append(f'{LABEL[p]}: {r["goals"]} G / {r["shots"]} SOG, SV% {sv} vs league {r["league_sv"]:.3f}, '
                     f'shrunk {r["ratio"]:.2f}x league, {r["share"] * 100:.0f}% of his goals')
    lines.append(f'Overall {m["overall"]:.2f}x league goals for his shot mix. League baseline: {LEAGUE_SRC}.')
    lines.append(f'Weak = shrunk ({K} league-rate ghost shots) >= {MIN_RATIO:.2f}x league, >= {MIN_SHOTS} shots and '
                 f'{REL_RATIO:.2f}x his overall. Most G share needs {MIN_GOALS_SHARE}+ goals.')
    return '\n'.join(lines)


def chip(m, name=''):
    """Compact HTML chip for a Home goalie row ('' when there is nothing to say)."""
    if not m:
        return ''
    parts = []
    if m.get('weak'):
        parts.append(f'<b><i>WEAK</i> vs {LABEL[m["weak"]]} · {m["ratio"]:.2f}×</b>')
    elif any(r['shots'] >= MIN_SHOTS for r in m['rows'].values()):   # tested, nothing above threshold
        parts.append('<em>no clear split</em>')
    if m.get('most'):
        parts.append(f'<em>{"· " if parts else ""}most G: {LABEL[m["most"]]} {m["most_share"] * 100:.0f}%</em>')
    if not parts:
        return ''
    cls = 'gpos weak' if m.get('weak') else 'gpos'
    return f'<span class="{cls}" title="{_esc(tooltip(m, name))}">{" ".join(parts)}</span>'


def home_marks(state, loader):
    """Featured-game goalies (listed starters + team leakiest) -> state['goalies'][team]['pos_marks'][id] = marker.
    Returns {'shown', 'errors'}. ``loader(goalie_id)`` -> load() output. Never raises."""
    stat = {'shown': 0, 'errors': []}
    cache = {}
    for team, g in ((state or {}).get('goalies') or {}).items():
        marks = {}
        for row in (g.get('starter_stats'), g.get('leakiest')):
            gid = str((row or {}).get('Player ID') or '')
            if not gid.isdigit():
                continue
            try:
                if gid not in cache:
                    data = loader(int(gid))
                    stat['errors'] += (data or {}).get('errors') or []
                    cache[gid] = marker(data)
                if cache[gid]:
                    marks[gid] = cache[gid]
                    stat['shown'] += 1
            except Exception as exc:
                stat['errors'].append(f'goalie pos {gid}: {type(exc).__name__}')
        g['pos_marks'] = marks
    return stat


def row_chip(g, stats_row):
    """v55_ui hook: chip for the goalie in ``stats_row`` using g['pos_marks'] (set by home_marks)."""
    try:
        gid = str((stats_row or {}).get('Player ID') or '')
        return chip(((g or {}).get('pos_marks') or {}).get(gid), (stats_row or {}).get('Goalie') or '')
    except Exception:
        return ''
