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

def _join_player_names(df):
    """Canonicalize names for the Odds page, within an exact event and prop contract."""
    import odds_scorers_v59 as names
    from home_pricegap_v61 import _team

    identities = {}
    for i, (event, market, selection, line, raw, team) in enumerate(
            df[['event_id', 'market', 'selection', 'line', 'player', 'team']].itertuples(index=False, name=None)):
        _, suffix_team, jersey = names.parse_name_suffix(raw)
        name = names.book_player_name(raw)
        team = _team(team) or team.upper() or suffix_team
        scope = identities.setdefault((event, market, selection, line), {})
        # Collapse identically labeled source quotes before considering variants.
        scope.setdefault((names.norm_name(name) or name.casefold(), team, jersey), []).append((i, name or raw))

    def compatible(a, b):
        (an, at, aj), _ = a
        (bn, bt, bj), _ = b
        return ((not at or not bt or at == bt) and (aj is None or bj is None or aj == bj)
                and (an == bn or names.names_alias(an, bn) or names.initial_surname_match(an, bn)))

    labels, teams, groups = [''] * len(df), [''] * len(df), [-1] * len(df)
    group_id = 0
    for scope in identities.values():
        for cluster in names.name_groups(list(scope.items()), compatible):
            rows = [r for _, group in cluster for r in group]
            label = names.display_name(*(name for _, name in rows))
            team = next((key[1] for key, _ in cluster if key[1]), '')
            for i, _ in rows:
                labels[i], teams[i], groups[i] = label, team, group_id
            group_id += 1
    return df.assign(player=labels, team=teams, _player_group=groups,
                     sportsbook=df['sportsbook'].map(names.book_name))


_COMPARE_MEMO = None


def compare_odds(frame, *, join_player_names=False):
    """V7.9 load time: bounded content-keyed memo (memo_v79) around the unchanged comparison below. The same quotes
    are compared on every rerun by app.py, Home / Matchup (home_pricegap_v61.scope) and Odds; copies are returned."""
    global _COMPARE_MEMO
    import memo_v79
    if _COMPARE_MEMO is None:
        _COMPARE_MEMO = memo_v79.Memo(size=6)
    key = (memo_v79.frame_digest(frame), bool(join_player_names))
    if key[0] is None:
        return _compare_odds(frame, join_player_names=join_player_names)
    df, out = _COMPARE_MEMO.get(key, lambda: _compare_odds(frame, join_player_names=join_player_names),
                                clone=memo_v79.clone_frames)
    from copy import deepcopy
    df.attrs = deepcopy(frame.attrs)   # attrs are not part of the comparison: always this call's, as before
    return df, out


def _compare_odds(frame, *, join_player_names=False):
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
        df = _join_player_names(df)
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
