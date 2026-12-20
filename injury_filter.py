"""Shared data-layer injury exclusion for Null's Playbook / EdgeLab.

Source: the public ESPN NHL injuries feed already used across the app
(storylines_v58.espn_fetch('injuries'), 15-minute TTL cache).

Statuses treated as injured: every injury status returned by
storylines_v58.injured_players (Out, Day-To-Day, Injured Reserve,
Long-Term Injured Reserve, and any other non-suspension listing on the feed).
Suspensions are not injuries.

Name matching: reuses odds_scorers_v59.parse_name_suffix and
odds_scorers_v59.norm_name alongside storylines_v58.norm so sportsbook
formats like "Horvat, Bo (NYI)", "McDavid, Connor #97", diacritics,
and known name variants all match reliably.

Synchronization: upstream raw caches remain unfiltered; callers apply the
current InjuryIndex at the shared data layer on every rerun so a newly
injured player disappears and a recovered player reappears automatically when
the ESPN injury feed refreshes. Historical records on disk are never modified.
"""
from __future__ import annotations

import logging
import re

import pandas as pd

import frame_attrs_v79 as _fa
import odds_scorers_v59 as oddsc
import storylines_v58 as slx
import team_names

LOG = logging.getLogger('nulls.injury_filter')

_PLAYER_COLS = ('Player', 'player', 'Skater', 'skater', 'Goalie', 'goalie', 'Name', 'name')
_TEAM_COLS = ('Team', 'team')
_NON_PLAYER_MARKETS = frozenset({'h2h', 'moneyline', 'spreads', 'spread', 'puck_line', 'puckline', 'totals', 'total'})
_EVENT_SPLIT_RE = re.compile(r"\s+(?:@|at|vs\.?|v\.?)\s+", re.IGNORECASE)


def _norm_team(value) -> str:
    """Normalize an NHL abbreviation, ESPN abbreviation, or full team name to a 3-letter NHL code."""
    raw = str(value or '').strip()
    if not raw:
        return ''
    code = team_names.canonical_abbr(raw)   # V8.4: shared alias table (abbreviations, ESPN codes, cities, full names, mishears)
    if code:
        return code
    up = raw.upper()
    if len(up) <= 4 and up.isalpha():
        mapped = slx.espn_team(up)
        return mapped if mapped in slx.TEAM_NAMES else oddsc.suffix_team_code(raw) or mapped
    return slx.team_abbr(raw) or oddsc.suffix_team_code(raw) or up


def _event_teams(row) -> tuple[str, ...]:
    """Extract (away, home) NHL team codes from a quote row when its team column is blank."""
    teams = []
    if isinstance(row, dict):
        get = row.get
    else:
        get = lambda k, d=None: getattr(row, k, d)
    for key in ('away_team', 'home_team', 'away', 'home', 'Away', 'Home'):
        code = _norm_team(get(key, ''))
        if code and code in slx.TEAM_NAMES and code not in teams:
            teams.append(code)
    if not teams:
        ev = str(get('event', '') or get('Game', '') or get('game', '') or '').strip()
        if ev:
            for part in _EVENT_SPLIT_RE.split(ev):
                code = _norm_team(part)
                if code and code in slx.TEAM_NAMES and code not in teams:
                    teams.append(code)
    return tuple(teams)


class InjuryIndex:
    """Immutable lookup of currently injured players."""

    __slots__ = ('pairs', 'by_pair', 'by_name', 'verified')

    def __init__(self, pairs=(), *, verified: bool = False):
        by_pair: set[tuple[str, str]] = set()
        by_name: dict[str, set[str]] = {}
        canonical: set[tuple[str, str]] = set()
        for raw_name, raw_team in pairs or ():
            clean, suffix_team, _ = oddsc.parse_name_suffix(raw_name)
            team = _norm_team(raw_team) or suffix_team
            n1 = oddsc.norm_name(clean)
            n2 = slx.norm(clean)
            if not n1 and not n2:
                continue
            canonical.add((n2 or n1, team))
            for n in (n1, n2):
                if not n:
                    continue
                by_pair.add((n, team))
                by_name.setdefault(n, set()).add(team)
        self.pairs = frozenset(canonical)
        self.by_pair = frozenset(by_pair)
        self.by_name = {k: frozenset(v) for k, v in by_name.items()}
        self.verified = bool(verified)

    def __bool__(self) -> bool:
        return bool(self.by_pair)

    def __len__(self) -> int:
        return len(self.pairs)

    def is_injured(self, name, team='', *, teams=None) -> bool:
        """True when name (with optional team or event teams) is currently listed as injured."""
        if not self.by_pair or name is None:
            return False
        raw = str(name).strip()
        if not raw:
            return False
        clean, suffix_team, _ = oddsc.parse_name_suffix(raw)
        n1 = oddsc.norm_name(clean)
        n2 = slx.norm(clean)
        if not n1 and not n2:
            return False
        resolved_team = _norm_team(team) or suffix_team
        if resolved_team:
            for n in (n1, n2):
                if n and ((n, resolved_team) in self.by_pair or (n, '') in self.by_pair):
                    return True
            return False
        if teams:
            norm_teams = tuple(_norm_team(t) for t in teams if t)
            for n in (n1, n2):
                if not n:
                    continue
                if (n, '') in self.by_pair:
                    return True
                for t in norm_teams:
                    if t and (n, t) in self.by_pair:
                        return True
            return False
        return (bool(n1) and n1 in self.by_name) or (bool(n2) and n2 in self.by_name)


EMPTY = InjuryIndex((), verified=False)


def from_payload(payload) -> InjuryIndex:
    """Build an InjuryIndex from a raw ESPN injuries JSON payload."""
    verified = isinstance(payload, dict) and isinstance(payload.get('injuries'), list)
    if not verified:
        return EMPTY
    return InjuryIndex(slx.injured_players(payload), verified=True)


def from_pairs(pairs, *, verified: bool = True) -> InjuryIndex:
    """Build an InjuryIndex from {(name, team)} pairs."""
    if isinstance(pairs, InjuryIndex):
        return pairs
    if not pairs:
        return InjuryIndex((), verified=verified)
    return InjuryIndex(pairs, verified=verified)


def _as_index(injured) -> InjuryIndex:
    if isinstance(injured, InjuryIndex):
        return injured
    if not injured:
        return EMPTY
    return from_pairs(injured)


def current_injured(fetch=None, log=LOG) -> InjuryIndex:
    """Fetch the current ESPN injury list (15-min TTL via storylines_v58.espn_fetch). Never raises."""
    try:
        payload = fetch() if fetch is not None else slx.espn_fetch('injuries')
        return from_payload(payload)
    except Exception:
        log.exception('Shared injury filter unavailable; leaving results unfiltered')
        return EMPTY


def _row_player_team(row) -> tuple[str, str]:
    if not isinstance(row, dict):
        return '', ''
    name = ''
    for k in _PLAYER_COLS:
        v = row.get(k)
        if v:
            name = str(v)
            break
    team = ''
    for k in _TEAM_COLS:
        v = row.get(k)
        if v:
            team = str(v)
            break
    return name, team


def is_record_injured(row, injured) -> bool:
    idx = _as_index(injured)
    if not idx or not isinstance(row, dict):
        return False
    name, team = _row_player_team(row)
    if not name:
        return False
    teams = None if team else _event_teams(row)
    return idx.is_injured(name, team, teams=teams)


def filter_records(rows, injured):
    """Return a list of player dicts excluding anyone currently listed as injured."""
    idx = _as_index(injured)
    if not rows or not idx:
        return rows
    return [r for r in rows if not is_record_injured(r, idx)]


def filter_dataframe(df, injured, *, player_col=None, team_col=None):
    """Return a DataFrame without injured players, preserving SharedAttr df.attrs in O(1)."""
    idx = _as_index(injured)
    if df is None or not idx or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    pcol = player_col or next((c for c in _PLAYER_COLS if c in df.columns), None)
    if pcol is None:
        return df
    tcol = team_col or next((c for c in _TEAM_COLS if c in df.columns), None)
    _fa.share_attrs(df)
    names = df[pcol].tolist()
    teams = df[tcol].tolist() if tcol is not None else [''] * len(df)
    has_event_cols = any(c in df.columns for c in ('away_team', 'home_team', 'away', 'home', 'event', 'Game'))
    if has_event_cols:
        away_s = df['away_team'].tolist() if 'away_team' in df.columns else (df['away'].tolist() if 'away' in df.columns else None)
        home_s = df['home_team'].tolist() if 'home_team' in df.columns else (df['home'].tolist() if 'home' in df.columns else None)
        ev_s = df['event'].tolist() if 'event' in df.columns else (df['Game'].tolist() if 'Game' in df.columns else None)
    else:
        away_s = home_s = ev_s = None
    market_s = df['market'].tolist() if 'market' in df.columns else None

    keep = []
    for i, (nm, tm) in enumerate(zip(names, teams)):
        if market_s is not None and str(market_s[i] or '').strip().lower() in _NON_PLAYER_MARKETS:
            keep.append(True)
            continue
        tm_str = '' if pd.isna(tm) else str(tm).strip()
        ev_teams = None
        if not tm_str and has_event_cols:
            cands = []
            if away_s is not None and not pd.isna(away_s[i]):
                c = _norm_team(away_s[i])
                if c in slx.TEAM_NAMES:
                    cands.append(c)
            if home_s is not None and not pd.isna(home_s[i]):
                c = _norm_team(home_s[i])
                if c in slx.TEAM_NAMES and c not in cands:
                    cands.append(c)
            if not cands and ev_s is not None and not pd.isna(ev_s[i]):
                for part in _EVENT_SPLIT_RE.split(str(ev_s[i])):
                    c = _norm_team(part)
                    if c in slx.TEAM_NAMES and c not in cands:
                        cands.append(c)
            if cands:
                ev_teams = tuple(cands)
        nm_str = '' if pd.isna(nm) else str(nm)
        keep.append(not idx.is_injured(nm_str, tm_str, teams=ev_teams))
    if all(keep):
        return df
    out = df.loc[keep].copy()
    _fa.share_attrs(out)
    return out


def compact_statistical_ranks(ranked):
    """Renumber 'Statistical rank' 1..n (in existing rank order) after injured rows were removed.

    Home / Research / Storylines validate that Statistical rank is unique and spans 1..player count
    (ranking_integrity_v3871.validate_statistical_ranks). Dropping injured rows leaves gaps, which made the
    whole Home tab fail. Only renumbers when the existing ranks are unique positive integers (otherwise the
    input is returned unchanged so genuine corruption is still reported). Never mutates the input.
    Accepts a DataFrame or a list of row dicts and returns the same type.
    """
    col = 'Statistical rank'
    if isinstance(ranked, pd.DataFrame):
        if ranked.empty or col not in ranked.columns:
            return ranked
        ranks = pd.to_numeric(ranked[col], errors='coerce')
        if ranks.isna().any():
            return ranked
        vals = ranks.tolist()
        if any(float(v) != int(v) or int(v) < 1 for v in vals):
            return ranked
        ints = [int(v) for v in vals]
        if len(set(ints)) != len(ints):
            return ranked
        if sorted(ints) == list(range(1, len(ints) + 1)):
            return ranked
        order = sorted(range(len(ints)), key=lambda i: ints[i])
        new = [0] * len(ints)
        for pos, i in enumerate(order, 1):
            new[i] = pos
        out = ranked.copy()
        _fa.share_attrs(out)
        try:
            out[col] = pd.Series(new, index=out.index).astype(ranked[col].dtype)
        except (TypeError, ValueError):
            out[col] = new
        return out
    if isinstance(ranked, list) and ranked:
        if not all(isinstance(r, dict) and col in r for r in ranked):
            return ranked
        try:
            ints = []
            for r in ranked:
                v = float(r[col])
                if v != int(v) or int(v) < 1:
                    return ranked
                ints.append(int(v))
        except (TypeError, ValueError):
            return ranked
        if len(set(ints)) != len(ints) or sorted(ints) == list(range(1, len(ints) + 1)):
            return ranked
        order = sorted(range(len(ints)), key=lambda i: ints[i])
        new = [0] * len(ints)
        for pos, i in enumerate(order, 1):
            new[i] = pos
        return [dict(r, **{col: new[i]}) for i, r in enumerate(ranked)]
    return ranked


def filter_quotes(df, injured):
    """Filter sportsbook quote/prop DataFrames while preserving SharedAttr metadata."""
    return filter_dataframe(df, injured)


def filter_odds_scorers(data, injured):
    """Filter odds_scorers_v59.load result dict without mutating cached inputs."""
    idx = _as_index(injured)
    if not isinstance(data, dict) or not idx:
        return data
    out = dict(data)
    if isinstance(out.get('rows'), list):
        out['rows'] = filter_records(out['rows'], idx)
    if isinstance(out.get('quotes'), list):
        out['quotes'] = filter_records(out['quotes'], idx)
    return out


def filter_firstgoal(data, injured):
    """Filter firstgoal_v60.fetch_board result dict without mutating cached inputs."""
    idx = _as_index(injured)
    if not isinstance(data, dict) or not idx:
        return data
    out = dict(data)
    for key in ('board', 'rows', 'quotes'):
        if isinstance(out.get(key), list):
            out[key] = filter_records(out[key], idx)
    if isinstance(out.get('frame'), pd.DataFrame):
        out['frame'] = filter_quotes(out['frame'], idx)
    return out


def filter_first_goal_forecast(record, injured):
    """Filter a copy of first_goal_prediction.load(day) for tonight's UI display."""
    idx = _as_index(injured)
    if not isinstance(record, dict) or not idx:
        return record
    forecast = record.get('forecast')
    if not isinstance(forecast, dict) or not isinstance(forecast.get('games'), dict):
        return record
    new_games = {}
    for gid, g in forecast['games'].items():
        if not isinstance(g, dict) or not isinstance(g.get('picks'), list):
            new_games[gid] = g
            continue
        ng = dict(g)
        ng['picks'] = [p for p in g['picks'] if not (len(p) >= 3 and idx.is_injured(p[1], p[2]))]
        new_games[gid] = ng
    out = dict(record)
    out['forecast'] = dict(forecast, games=new_games)
    return out


def filter_goalies(rows, injured):
    """Filter goalies_cached rows (each has Goalie and Team)."""
    return filter_records(rows, injured)


def filter_starters(starters, injured):
    """Replace any injured probable/confirmed starter with probable_goalies_v54.unknown."""
    idx = _as_index(injured)
    if not isinstance(starters, dict) or not idx:
        return starters
    import probable_goalies_v54 as pgk
    out = {}
    for gkey, per_team in starters.items():
        if not isinstance(per_team, dict):
            out[gkey] = per_team
            continue
        new_per = {}
        for team, st_rec in per_team.items():
            if isinstance(st_rec, dict) and st_rec.get('goalie') and idx.is_injured(st_rec.get('goalie'), st_rec.get('team') or team):
                new_per[team] = pgk.unknown(st_rec.get('game_id'), st_rec.get('team') or team,
                                            source='injury_filtered', fetched_at=st_rec.get('fetched_at'))
            else:
                new_per[team] = st_rec
        out[gkey] = new_per
    return out


def filter_live_result(res, injured):
    """Filter live_nextgoal_v56.model result dict, re-normalizing p_next across healthy skaters."""
    idx = _as_index(injured)
    if not isinstance(res, dict) or not idx or not isinstance(res.get('players'), list):
        return res
    players = res['players']
    kept = [p for p in players if not is_record_injured(p, idx)]
    if len(kept) == len(players):
        return res
    total_p = sum(float(p.get('p_next') or 0.0) for p in kept)
    if total_p > 0:
        kept = [dict(p, p_next=float(p.get('p_next') or 0.0) / total_p) for p in kept]
    out = dict(res)
    out['players'] = kept
    return out


def filter_accuracy_entry(entry, injured):
    """Filter a shallow copy of today's accuracy_v58 entry (for display only; never writes to disk)."""
    idx = _as_index(injured)
    if not isinstance(entry, dict) or not idx or not isinstance(entry.get('players'), list):
        return entry
    out = dict(entry)
    out['players'] = [
        row for row in entry['players']
        if not (isinstance(row, (list, tuple)) and len(row) >= 3 and idx.is_injured(row[1], row[2]))
    ]
    return out


def filter_books_entry(entry, injured):
    """Filter a shallow copy of today's books_picks_v59 entry (for display only; never writes to disk)."""
    idx = _as_index(injured)
    if not isinstance(entry, dict) or not idx:
        return entry
    out = dict(entry)
    if isinstance(out.get('rows'), list):
        kept = []
        for r in out['rows']:
            if isinstance(r, dict):
                if not is_record_injured(r, idx):
                    kept.append(r)
            elif isinstance(r, (list, tuple)) and len(r) >= 4 and isinstance(r[2], str):
                if not idx.is_injured(r[2], r[3] if isinstance(r[3], str) else ''):
                    kept.append(r)
            else:
                kept.append(r)
        out['rows'] = kept
    if isinstance(out.get('top'), list):
        out['top'] = filter_records(out['top'], idx)
    return out


def filter_paper_log(paper, injured):
    """Filter a shallow copy of today's paper_log_v63 dict (for tonight's EdgeLab views only)."""
    idx = _as_index(injured)
    if not isinstance(paper, dict) or not idx or not isinstance(paper.get('games'), dict):
        return paper
    new_games = {}
    for gid, g in paper['games'].items():
        if not isinstance(g, dict) or not isinstance(g.get('players'), dict):
            new_games[gid] = g
            continue
        kept_players = {}
        for pid, row in g['players'].items():
            if isinstance(row, (list, tuple)) and len(row) >= 2 and idx.is_injured(row[0], row[1]):
                continue
            kept_players[pid] = row
        new_games[gid] = dict(g, players=kept_players)
    return dict(paper, games=new_games)


def filter_longshot_card(card, injured):
    """Filter a shallow copy of a Numbers Longshot Home card's picks list."""
    idx = _as_index(injured)
    if not isinstance(card, dict) or not idx or not isinstance(card.get('picks'), list):
        return card
    kept = filter_records(card['picks'], idx)
    if len(kept) == len(card['picks']):
        return card
    return dict(card, picks=kept)


def filter_challenger_forecast(experiment, injured):
    """Filter anytime_challenger.forecast result dict ({'rows': [(pid, name, team, p), ...]})."""
    idx = _as_index(injured)
    if not isinstance(experiment, dict) or not idx or not isinstance(experiment.get('rows'), list):
        return experiment
    kept = [
        r for r in experiment['rows']
        if not (isinstance(r, (list, tuple)) and len(r) >= 3 and idx.is_injured(r[1], r[2]))
    ]
    if len(kept) == len(experiment['rows']):
        return experiment
    return dict(experiment, rows=kept)


def filter_goalie_board_data(data, injured):
    """Filter goalie_board_v69 per-team shooter maps/lists (Who scores most on him)."""
    idx = _as_index(injured)
    if not isinstance(data, dict) or not idx:
        return data
    out = {}
    for team, entry in data.items():
        if not isinstance(entry, dict):
            out[team] = entry
            continue
        ne = dict(entry)
        for key in ('shooters', 'rows', 'players'):
            val = ne.get(key)
            if isinstance(val, list):
                ne[key] = filter_records(val, idx)
            elif isinstance(val, dict):
                ne[key] = {k: v for k, v in val.items() if not is_record_injured(v, idx)}
        out[team] = ne
    return out
