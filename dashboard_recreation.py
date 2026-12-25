"""Slate dashboard extensions: source-first, display only, no changes to scoring models."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from statistics import median
import math

import pandas as pd
import streamlit as st
import odds_board_v61 as board
import edgelab_prices_v60 as elp
import vulnerability_advanced as va
import live_nextgoal_v56 as ng
import strong_signals as _live_signal
from odds_intelligence_v46 import normalized_name, load_model_chances
from nhl_data import get_game_log

SHARP_BOOKS = ('Pinnacle', 'Circa Sports', 'FanDuel', 'Novig', 'ProphetX', 'Kalshi')
ZONE_COLORS = ('#f05261', '#f5ab36', '#2499d3')


def price_label(x):
    return f'{x:+d}' if x is not None else 'N/A'


def live_rows(results, pp=None):
    """Only validated live games. All shot counts are for this game, not this season."""
    rows = []
    for entry in results or []:
        result, game, slate = entry['result'], entry['game'], entry['slate']
        if result.get('phase') != 'live' or result.get('display_phase') != 'live':
            continue
        if result.get('feed_warning') or not result.get('candidates_active') or not ng.goal_totals_match(game):
            continue
        events = defaultdict(list)
        for event in game.get('events', []):
            events[event['shooter']].append(event)
        for p in result['players']:
            ev = events[p['pid']]
            if p.get('goals') != 0 or any(e['kind'] == 'goal' for e in ev):
                continue
            unblocked = [e for e in ev if e['kind'] in ('sog', 'miss')]
            if not unblocked:
                continue
            zones = [va.zone({'xCordAdjusted': e.get('x'), 'yCordAdjusted': e.get('y')}) for e in unblocked]
            xg = sum(e['xg'] for e in unblocked) if all(z is not None for z in zones) else None
            hd = zones.count('Slot') if all(z is not None for z in zones) else None
            md = zones.count('Inner flank') if all(z is not None for z in zones) else None
            unit = pp.assignment(slate, p['team'], p['pid']) if pp else None
            rows.append({'Skater': p['name'], 'Portrait': p.get('headshot') or None,
                         'Jersey': p.get('number'), 'Team': p['team'], 'Pos': p['pos'],
                         'Game': f"{game['away']} @ {game['home']}", 'Game status': result['pbp_clock'],
                         'PP (projected)': f'PP{unit[0]}' if unit else None,
                         'Next goal %': 100*p['p_next'], 'xG (heuristic)': xg,
                         'iFF': len(unblocked), 'SOG': sum(e['kind']=='sog' for e in unblocked),
                         'HD (slot)': hd, 'MD (inner flank)': md,
                         'TOI': None, 'Since last shift': None})
    return rows


def render_live(results, pp):
    st.subheader('Due: High Volume, 0 Goals')
    st.caption('Live skaters with no goal in their current game. Sorted by the existing next-goal model, not a proprietary live score.')
    rows = live_rows(results, pp)
    if not rows:
        _live_signal.render(st,'Strongest live signal · Next goal',None,_live_signal.LIVE_RULE,'Verified live games',empty_reason='No verified live skaters yet. This signal only runs during games.')
        st.info('No qualifying skaters in verified live play-by-play. Pregame and final games are excluded.')
        return
    f = pd.DataFrame(rows)
    c1,c2,c3 = st.columns(3)
    game = c1.selectbox('Live matchup', ['All games']+sorted(f.Game.unique()), key='dash_live_game')
    minimum = c2.selectbox('Minimum shots on goal', [0,1,2,3,4,5], index=2, key='dash_live_min')
    sort = c3.selectbox('Rank by', ['Next goal %','xG (heuristic)','SOG','iFF','HD (slot)'], key='dash_live_sort')
    if game != 'All games':
        f = f[f.Game == game]
    f = f[f.SOG >= minimum].sort_values(sort, ascending=False, na_position='last')
    _live_signal.render(st,'Strongest live signal · Next goal',_live_signal.live_screen(f.to_dict('records')),
        _live_signal.LIVE_RULE,'Current live matchup and shots filter',empty_reason='No verified live skaters match the current filters.')
    st.dataframe(f, hide_index=True, use_container_width=True,
                 column_config={'Portrait': st.column_config.ImageColumn('Photo',width='small'),
                                'Skater':st.column_config.TextColumn(pinned=True),
                                'Next goal %':st.column_config.NumberColumn(format='%.2f%%'),
                                'xG (heuristic)':st.column_config.NumberColumn(format='%.2f')})
    st.caption('iFF = unblocked attempts; HD and MD use the existing coordinate-zone definitions. Missing coordinates, live TOI and last-shift tracking are unavailable, not zero. High volume does not guarantee a goal.')


def sharp_rows(quotes, games, day, ranked, chances):
    """Compare same affirmative contract to a separate reference book. No fabricated no-vig prices."""
    canon, _ = board.normalize(quotes, games, day, market_filter=board.ANYTIME_GOAL)
    # Require an actual timestamp on the quote. Shared board provides identity consolidation.
    canon = [c for c in canon if elp.stamp(c.get('updated')) is not None]   # V7.9: memoized, same test
    rows = board.build_rows(canon, jerseys=board.jersey_index(ranked))
    out = []
    for row in rows:
        if row['state'] != 'pre':
            continue
        matches = [p for p in ranked if normalized_name(p.get('Player','')) == normalized_name(row['label'])
                   and p.get('Team') in (row['away'],row['home'])
                   and (not row['team_code'] or p.get('Team') == row['team_code'])]
        if len(matches) != 1:
            continue
        p = matches[0]
        try:
            pid = str(int(float(p['Player ID'])))
        except (ValueError,TypeError,KeyError,OverflowError):
            continue
        prices = row['prices']
        for reference in SHARP_BOOKS:
            if reference not in prices:
                continue
            base = prices[reference]
            for book, offered in prices.items():
                if book == reference or board.cents_scale(offered) <= board.cents_scale(base):
                    continue
                q = board.implied_prob(base)
                prob = chances.get(pid)
                dec = 1/q if q else None
                # Reference price is raw, not fair. Only the independent model supports model EV.
                implied = board.implied_prob(offered)
                ev = 100*(prob/implied-1) if prob is not None and 0<prob<1 and implied else None
                out.append({'Player':p['Player'],'Team':p['Team'],'Pos':p.get('Position'),
                            'Game':f"{row['away']} @ {row['home']}",'Book':book,'Odds':offered,
                            'Reference':reference,'Reference odds':base,
                            'Price gap (cents)':board.cents_gap(base,offered),
                            'Raw implied gap (pp)':100*(q-implied),
                            'Model %':100*prob if prob is not None else None,'Model EV %':ev})
    return out


def render_sharp(quotes, games, day, ranked, results):
    st.subheader('Sharp Opportunities')
    st.caption('Pregame anytime-goal price comparisons against available reference books; model EV is separate from the raw market gap.')
    chances = load_model_chances(day, results, ranked)
    rows = sharp_rows(quotes, games, day, ranked, chances)
    if not rows:
        st.info('No comparable reference-book prices with a unique slate player match. No estimates are manufactured.')
        return
    f = pd.DataFrame(rows)
    c1,c2,c3 = st.columns(3)
    reference = c1.selectbox('Reference book', ['All']+sorted(f.Reference.unique()), key='dash_sharp_ref')
    game = c2.selectbox('Game', ['All games']+sorted(f.Game.unique()),key='dash_sharp_game')
    book = c3.selectbox('Offered at', ['All']+sorted(f.Book.unique()),key='dash_sharp_book')
    search = st.text_input('Find a skater',key='dash_sharp_search')
    if reference != 'All': f = f[f.Reference == reference]
    if game != 'All games': f = f[f.Game == game]
    if book != 'All': f = f[f.Book == book]
    if search: f = f[f.Player.str.contains(search,case=False,regex=False)]
    f = f.sort_values(['Price gap (cents)','Player'],ascending=[False,True])
    st.dataframe(f,hide_index=True,use_container_width=True,
                 column_config={'Player':st.column_config.TextColumn(pinned=True),
                                'Odds':st.column_config.NumberColumn(format='%+d'),
                                'Reference odds':st.column_config.NumberColumn(format='%+d'),
                                'Model %':st.column_config.NumberColumn(format='%.1f%%'),
                                'Model EV %':st.column_config.NumberColumn(format='%.2f%%'),
                                'Raw implied gap (pp)':st.column_config.NumberColumn(format='%.2f')})
    st.caption('Reference quotes are not true no-vig odds. Two-sided synchronized quotes, liquidity, stake sizing and historical ROI/CLV are not supplied by the shared feed. Prices may be delayed; model estimates are uncalibrated.')


@st.cache_data(ttl=1800, show_spinner=False, max_entries=512)
def point_record(pid, day, season):
    """Empirical pre-slate 1+ point frequency, never called a projection."""
    try:
        logs = get_game_log(pid, season)
        prior = {}
        actual = None
        for row in logs:
            d = date.fromisoformat(row['gameDate']).isoformat()
            if d > day: continue
            gid = int(row['gameId'])
            points = int(row['points'])
            if gid <= 0 or points < 0: return None
            if d == day:
                if actual is not None: return None
                actual = points
            else:
                if gid in prior: return None
                prior[gid] = points
        n = len(prior)
        return (sum(v>0 for v in prior.values())/n, n, actual) if n >= 10 else None
    except (TypeError,ValueError,KeyError,ZeroDivisionError,RuntimeError):
        return None
    except Exception:
        return None


def render_producers(ranked, games, day, season, advanced, eligible=None, final_games=()):
    st.subheader('Open Ice Producer')
    st.caption('Historical 1+ point hit rate ≥55% · Opponent unblocked attempts allowed ≥0.5% above covered slate average · Primary shot zone at least neutral. This is a descriptive screen, not a point-probability model.')
    defense = (advanced or {}).get('defense', {})
    eligible_def = [d['iff'] for d in defense.values() if d.get('games',0)>=6 and d.get('games')==d.get('expected') and d.get('iff') is not None]
    if len(eligible_def)<4:
        st.info('Requires at least four teams with complete recent shot coverage.')
        return
    avg = sum(eligible_def)/len(eligible_def)
    pairs = {t:o for g in games for t,o in ((g['away'],g['home']),(g['home'],g['away']))}
    candidates = {}
    for p in ranked:
        t = p.get('Team')
        opp = pairs.get(t)
        d = defense.get(opp,{})
        if eligible and not eligible(p): continue
        if d.get('games',0)<6 or d.get('games')!=d.get('expected') or not avg or d.get('iff',0)/avg<1.005: continue
        try:
            pid = int(float(p['Player ID']))
        except (KeyError,ValueError,TypeError,OverflowError): continue
        zone = va.matchup(advanced,t,opp,pid)
        # va.matchup() returns a truthy 'Insufficient data' dict without 'ratio' when zone data is missing;
        # such a skater has no verified primary-zone ratio, so it does not pass the zone gate.
        ratio = zone.get('ratio') if isinstance(zone, dict) else None
        if isinstance(ratio, (int, float)) and not isinstance(ratio, bool) and math.isfinite(ratio) and ratio >= 1:
            candidates[pid] = (p,t,opp,zone,d['iff']/avg-1)
    if not candidates:
        st.info('No skaters meet the verified matchup rules before the point-history check.')
        return
    # Explicit opt-in avoids a full-slate burst of NHL requests on every app rerun.
    key = (day,season,tuple(sorted(candidates)))
    st.caption(f'{len(candidates)} skaters pass the matchup gates; load their official game logs to check point history.')
    if st.button('Evaluate point producers',key='dash_producers_load'):
        with st.spinner('Checking official NHL point histories'):
            with ThreadPoolExecutor(max_workers=4) as pool:
                records = dict(zip(candidates,pool.map(lambda pid:point_record(pid,day,season),candidates)))
        st.session_state['dash_producers_result'] = (key,records)
    saved = st.session_state.get('dash_producers_result')
    if not saved or saved[0]!=key:
        return
    rows = []
    for pid, record in saved[1].items():
        if not record or record[0]<.55: continue
        p,t,opp,z,delta = candidates[pid]
        rows.append({'Skater':p['Player'],'Team':t,'Opponent':opp,'Prior 1+ point %':100*record[0],
                     'Prior GP':record[1],'Opp iFF above avg %':100*delta,
                     'Primary zone':z['zone'],'Zone ratio':z['ratio'],
                     'Slate points (final only)':record[2] if (t,opp) in final_games else None})
    st.caption(f'{len(rows)} matching skaters · {sum(v is not None for v in saved[1].values())}/{len(candidates)} usable point histories')
    if rows:
        st.dataframe(pd.DataFrame(rows).sort_values('Prior 1+ point %',ascending=False),hide_index=True,use_container_width=True,
                     column_config={'Prior 1+ point %':st.column_config.NumberColumn(format='%.1f%%'),
                                    'Opp iFF above avg %':st.column_config.NumberColumn(format='%.1f%%'),
                                    'Zone ratio':st.column_config.NumberColumn(format='%.2f')})
    else: st.info('No verified skater meets every rule.')


def render_profiles(games, advanced):
    st.subheader('Team Profile · Shot Zones')
    st.caption('Offense versus opponent defense, last 12 completed games before the selected slate; non-empty-net unblocked attempts only.')
    if not games or not advanced or advanced.get('error'):
        st.info('Team shot profiles are unavailable.')
        return
    pairs = {f"{g['away']} @ {g['home']}": (g['away'],g['home']) for g in games}
    pair = pairs[st.selectbox('Select matchup', list(pairs),key='dash_profile_game')]
    offense, defense = advanced.get('offense',{}), advanced.get('defense',{})
    for col, team, opp in zip(st.columns(2),pair,pair[::-1]):
        with col:
            with st.container(border=True):
                st.markdown(f'### {team}')
                a,d = offense.get(team,{}),defense.get(opp,{})
                st.caption(f"FOR {a.get('games',0)}/{a.get('expected',0)} games · {opp} ALLOWED {d.get('games',0)}/{d.get('expected',0)} games")
                rows = [{'Rate / game':label, f'{team} FOR':a.get(k), f'{opp} ALLOWED':d.get(k)}
                        for label,k in [('Shots on goal','sog'),('Goals','ga'),('Unblocked attempts','iff'),('Expected goals','xga')]]
                rows.append({'Rate / game':'Slot attempts',f'{team} FOR':a.get('zones',{}).get('Slot'),f'{opp} ALLOWED':d.get('zones',{}).get('Slot')})
                st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
                for label, rec in ((f'{team} SHOT MIX',a),(f'{opp} ALLOWED MIX',d)):
                    st.markdown(f'**{label}**')
                    zones = rec.get('zones',{})
                    total = sum(zones.values())
                    if not total:
                        st.caption('Zone coverage unavailable.')
                        continue
                    parts = [zones.get(z,0)/total for z in va.ZONES]
                    bar = ''.join(f'<div style="width:{100*v:.4f}%;background:{c};height:10px"></div>' for v,c in zip(parts,ZONE_COLORS))
                    st.markdown(f'<div style="display:flex;border-radius:8px;overflow:hidden">{bar}</div>',unsafe_allow_html=True)
                    st.caption(' · '.join(f'{z} {v:.0%} ({zones.get(z,0):.1f}/G)' for z,v in zip(va.ZONES,parts)))
    st.caption('Per-game, not per-60 rates. All strengths combined; blocked shots, exact strength-specific ice time and season shot mix are not available in this data path.')
