"""Source-labeled, exact-market sportsbook price comparisons; no fabricated odds."""
import numpy as np
import pandas as pd

REQUIRED = {'player','team','market','selection','sportsbook','american_odds','updated_at'}
# V5.3: real newline (V5.2 shipped a literal backslash-n inside the header row).
CSV_TEMPLATE = 'player,team,market,selection,sportsbook,american_odds,updated_at,event_id,line\n'

def implied_probability(american):
    a=int(american)
    if a==0: raise ValueError('Zero American odds invalid')
    return 100/(a+100) if a>0 else -a/(-a+100)

def decimal_odds(american):
    a=int(american)
    if a==0: raise ValueError('Zero American odds invalid')
    return 1+a/100 if a>0 else 1+100/(-a)

def _join_player_names(df, roster=None):
    """Canonicalize names for the Odds page, within an exact event and prop contract."""
    import odds_scorers_v59 as names
    from home_pricegap_v61 import _team

    ri = names.RosterIndex(roster) if roster else None
    has_teams = 'away_team' in df.columns and 'home_team' in df.columns
    cols = ['event_id', 'market', 'selection', 'line', 'player', 'team'] + (['away_team', 'home_team'] if has_teams else [])
    identities = {}
    scope_game_teams = {}
    for i, rec in enumerate(df[cols].itertuples(index=False, name=None)):
        event, market, selection, line, raw, team = rec[:6]
        _, suffix_team, jersey = names.parse_name_suffix(raw)
        name = names.book_player_name(raw)
        team = _team(team) or team.upper() or suffix_team
        sk = (event, market, selection, line)
        if has_teams and sk not in scope_game_teams:
            gt = tuple(t for t in (_team(rec[6]), _team(rec[7])) if t)
            if gt:
                scope_game_teams[sk] = gt
        scope = identities.setdefault(sk, {})
        # Collapse identically labeled source quotes before considering variants.
        scope.setdefault((names.norm_name(name) or name.casefold(), team, jersey), []).append((i, name or raw))

    labels, teams, groups = [''] * len(df), [''] * len(df), [-1] * len(df)
    group_id = 0
    for sk, scope in identities.items():
        gt = scope_game_teams.get(sk, ())

        def compatible(a, b):
            (an, at, aj), _ = a
            (bn, bt, bj), _ = b
            if (at and bt and at != bt) or (aj is not None and bj is not None and aj != bj):
                return False
            if an == bn or names.names_alias(an, bn):
                return True
            if names.initial_surname_match(an, bn):
                return not (ri and ri.initial_ambiguous(an, bn, at or bt, game_teams=gt))
            if ri:
                ra, rb = ri.resolve(an, at, game_teams=gt), ri.resolve(bn, bt, game_teams=gt)
                if ra is not None and rb is not None:
                    return names._entry_id(ra) == names._entry_id(rb)
            return names.surname_typo_match(an, bn)

        clusters = list(names.name_groups(list(scope.items()), compatible))
        # Runtime guard: merge any remaining clusters in this scope resolving to the same roster identity.
        if ri and len(clusters) > 1:
            by_rid = {}
            guarded = []
            for cluster in clusters:
                team_c = next((key[1] for key, _ in cluster if key[1]), '')
                rep_name = cluster[0][1][0][1]
                entry = ri.resolve(rep_name, team_c, game_teams=gt)
                if entry is not None:
                    rid = names._entry_id(entry)
                    prev = by_rid.get(rid)
                    if prev is not None:
                        prev_team = next((key[1] for key, _ in prev if key[1]), '')
                        prev_j = next((key[2] for key, _ in prev if key[2] is not None), None)
                        cur_j = next((key[2] for key, _ in cluster if key[2] is not None), None)
                        if (not prev_team or not team_c or prev_team == team_c) and (prev_j is None or cur_j is None or prev_j == cur_j):
                            prev.extend(cluster)
                            continue
                    by_rid[rid] = cluster
                guarded.append(cluster)
            clusters = guarded

        for cluster in clusters:
            rows = [r for _, group in cluster for r in group]
            label = names.display_name(*(name for _, name in rows))
            team = next((key[1] for key, _ in cluster if key[1]), '')
            if ri:
                entry = ri.resolve(label, team, game_teams=gt)
                if entry is not None:
                    official = entry.get('name') or ''
                    if official and (names.norm_name(official) != names.norm_name(label) or sum(ord(ch) > 127 for ch in official) >= sum(ord(ch) > 127 for ch in label)):
                        label = official
                    if not team and entry.get('team'):
                        team = entry['team']
            for i, _ in rows:
                labels[i], teams[i], groups[i] = label, team, group_id
            group_id += 1
    return df.assign(player=labels, team=teams, _player_group=groups,
                     sportsbook=df['sportsbook'].map(names.book_name))


_COMPARE_MEMO = None


def _roster_sig(roster):
    if not roster:
        return ''
    if isinstance(roster, (list, tuple)):
        n = len(roster)
        first = roster[0] if n else {}
        last = roster[-1] if n else {}
        return (n, first.get('Player') or first.get('name'), last.get('Player') or last.get('name')) if isinstance(first, dict) and isinstance(last, dict) else n
    return id(roster)


def compare_odds(frame, *, join_player_names=False, roster=None):
    """V7.9 load time: bounded content-keyed memo (memo_v79) around the unchanged comparison below. The same quotes
    are compared on every rerun by app.py, Home / Matchup (home_pricegap_v61.scope) and Odds; copies are returned."""
    global _COMPARE_MEMO
    import memo_v79
    if _COMPARE_MEMO is None:
        _COMPARE_MEMO = memo_v79.Memo(size=6)
    key = (memo_v79.frame_digest(frame), bool(join_player_names), _roster_sig(roster))
    if key[0] is None:
        return _compare_odds(frame, join_player_names=join_player_names, roster=roster)
    df, out = _COMPARE_MEMO.get(key, lambda: _compare_odds(frame, join_player_names=join_player_names, roster=roster),
                                clone=memo_v79.clone_frames)
    from copy import deepcopy
    df.attrs = deepcopy(frame.attrs)   # attrs are not part of the comparison: always this call's, as before
    return df, out


def _compare_odds(frame, *, join_player_names=False, roster=None):
    missing=REQUIRED-set(frame.columns)
    if missing: raise ValueError('Missing required columns: '+', '.join(sorted(missing)))
    df=frame.copy()
    # V7.9 load time: work on an attrs-free copy (pandas deep-copied the PropLine attrs into every groupby group /
    # .loc row: ~15 s per call live); the returned frame carries the same attrs as before.
    _attrs=df.attrs
    df.attrs={}
    if join_player_names:
        df['team'] = df['team'].fillna('')
    df=df.dropna(subset=list(REQUIRED))
    df['american_odds']=pd.to_numeric(df['american_odds'],errors='coerce')
    df['updated_at']=pd.to_datetime(df['updated_at'],utc=True,errors='coerce')
    df=df.dropna(subset=['american_odds','updated_at'])
    df=df[np.isfinite(df['american_odds'].astype(float))]  # V5.3: reject inf
    df=df[(df['american_odds']!=0) & ((df['american_odds']>=100) | (df['american_odds']<=-100))].copy()
    if 'event_id' not in df: df['event_id']=''
    if 'line' not in df: df['line']=''
    for col in ['player','team','market','selection','sportsbook','event_id','line']:
        df[col]=df[col].fillna('').astype(str).str.strip()
    # No cross-event comparisons when an event ID is missing: group unknown events separately by team.
    df.loc[df['event_id']=='','event_id']='unknown-team:'+df.loc[df['event_id']=='','team'].str.casefold()
    df=df[(df['player']!='') & (df['market']!='') & (df['sportsbook']!='') & (df['selection']!='')]
    if join_player_names:
        df = _join_player_names(df, roster=roster)
    df['decimal_odds']=df['american_odds'].apply(decimal_odds)
    df['implied_probability']=df['american_odds'].apply(implied_probability)
    # A single market/selection/line/event may be compared; distinct lines never mix.
    keys=['event_id','player','market','selection','line']
    if join_player_names:
        keys += ['_player_group', 'team']
    df=df.sort_values('updated_at',kind='stable').drop_duplicates(keys+['sportsbook'],keep='last')
    summaries=[]
    for key,group in df.groupby(keys,dropna=False):
        if group['sportsbook'].nunique()<2: continue
        high=group.loc[group['decimal_odds'].idxmax()]
        low=group.loc[group['decimal_odds'].idxmin()]
        summaries.append(dict(zip(keys,key)) | {
            'best_sportsbook':high['sportsbook'], 'best_odds':int(high['american_odds']),
            'worst_sportsbook':low['sportsbook'], 'worst_odds':int(low['american_odds']),
            'american_points_gap':int(high['american_odds']-low['american_odds']),
            'decimal_price_improvement_pct':round((high['decimal_odds']/low['decimal_odds']-1)*100,2),
            'implied_probability_gap_pp':round((low['implied_probability']-high['implied_probability'])*100,2),
            'sportsbooks_compared':group['sportsbook'].nunique(),
            'best_updated_at':high['updated_at'].isoformat(),
        })
    out=pd.DataFrame(summaries)
    if not out.empty: out=out.sort_values(['decimal_price_improvement_pct','sportsbooks_compared'],ascending=[False,False]).reset_index(drop=True)
    from copy import deepcopy
    df.attrs=deepcopy(_attrs)
    return df,out
