"""Scouting tab: selected slate only, descriptive SOG analysis, no goal-model writes."""
import scouting_reports as _sr
import strong_signals as _sr_signal
import odds_board_v61 as _sr_ob
from nhl_data import get_game_log as _sr_game_log, get_roster as _sr_roster, fetch_json as _sr_fetch
from odds_scorers_v59 import norm_name as _sr_name
from team_names import code_or_raw as _sr_team

@st.cache_data(ttl=1800,show_spinner=False,max_entries=96)
def _sr_logs_cached(player,season,day):
    try:
        return _sr.log_rows(_sr_game_log(player,season),day)
    except Exception:
        return None

@st.cache_data(ttl=1800,show_spinner=False,max_entries=40)
def _sr_roster_cached(team,season):
    try:
        return _sr_roster(team,season)
    except Exception:
        return []

@st.cache_data(ttl=10800,show_spinner=False,max_entries=1)
def _sr_zones_cached(day,season):
    return _sr.load_zones(day,season)

@st.cache_data(ttl=21600,show_spinner=False,max_entries=64)
def _sr_boxes_cached(games):
    def one(gid):
        try:
            return gid,_sr_fetch(f'gamecenter/{gid}/boxscore')
        except Exception:
            return gid,{}
    if not games:
        return []
    with ThreadPoolExecutor(max_workers=min(3,len(games))) as pool:
        return list(pool.map(one,games))

@st.cache_data(ttl=21600,show_spinner=False,max_entries=160)
def _sr_official_game(gid):
    try:
        return _sr.official_game(_sr_fetch(f'gamecenter/{gid}/play-by-play'),_sr_team)
    except Exception:
        return {}

@st.cache_data(ttl=3600,show_spinner=False,max_entries=40)
def _sr_opponent_games(team,day,season):
    from matchups import prior_team_games
    try:
        return tuple(prior_team_games(_sr_fetch(f'club-schedule-season/{team}/{season}'),team,day,limit=7))
    except Exception:
        return ()

@st.cache_data(ttl=3600,show_spinner=False,max_entries=4)
def _sr_reference_games(day):
    from datetime import date,timedelta
    try:
        prior=date.fromisoformat(day)
        found={}
        for offset in (4,8,12):
            payload=_sr_fetch(f'schedule/{(prior-timedelta(days=offset)).isoformat()}')
            for week in payload.get('gameWeek',[]):
                gd=week.get('date','')
                if not gd or gd>=day:
                    continue
                for g in week.get('games',[]):
                    if g.get('gameState') in ('OFF','FINAL') and g.get('gameType')==2 and g.get('id'):
                        found[int(g['id'])]=gd
            if len(found)>=16:
                break
        return tuple(sorted(found,key=lambda gid:(found[gid],gid),reverse=True)[:16])
    except Exception:
        return ()

def _sr_official_fallback(players,candidates,stats,day,season):
    player_games={(candidates[p]['team'],p):tuple(g['id'] for g in (stats.get(p) or [])[:15]) for p in players}
    opponent_games={o:_sr_opponent_games(o,day,season) for o in sorted({candidates[p]['opp'] for p in players})}
    ref=_sr_reference_games(day)
    ids=list(dict.fromkeys([gid for groups in (player_games,opponent_games) for games in groups.values() for gid in games]+list(ref)))
    if not ids:
        return {},opponent_games
    # Bounded NHL PBP requests, cached individual compact records; never fetch all season plays.
    with ThreadPoolExecutor(max_workers=min(6,len(ids))) as pool:
        parsed=list(pool.map(_sr_official_game,ids))
    data=_sr.official_summary(parsed,player_games,opponent_games,ref,day)
    return data if data.get('covered') else {},opponent_games

def _sr_render():
    st.markdown(v5.tab_head('NULL’S PLAYBOOK · SHOT INTELLIGENCE','Scouting Reports',
        'Compare skaters, shot volume, shooting locations, and matchup context.'),unsafe_allow_html=True)
    # Old Streamlit versions may execute every tab; never make scouting network calls in that fallback.
    if _np_active_tab!='scouting':
        if not st.checkbox('Load scouting reports',key='sr_eager_load',value=False):
            return
    if globals().get('_V56_DIR'):
        st.info('Scouting reports require real NHL data, not preview fixtures.')
        return
    st.caption(f'{np_day} · Pregame SOG only · Selected slate from the app date picker')
    if not getattr(_np_injured,'verified',False):
        st.warning('Current injury report unavailable. Player availability is not verified.')
    if np_day!=np_eastern_today().isoformat():
        st.caption('Injury filter uses the current report, not a historical or future confirmed lineup.')
    games=(np_snapshot or {}).get('games') or []
    if not games:
        try:
            games=schedule_cached(np_day) or []
        except Exception:
            st.warning('The NHL schedule is temporarily unavailable.')
            return
    if not games:
        _sr_signal.render(st,'Strongest signal · Shot volume and matchup',None,_sr_signal.SCOUT_RULE,'Selected slate',getattr(_np_injured,'verified',False),empty_reason='No scheduled games loaded for this date.')
        st.info('No NHL games scheduled for the selected date. Choose another slate date above.')
        return
    matchups={}
    for g in games:
        away=_sr_team(g.get('Away') or g.get('away'))
        home=_sr_team(g.get('Home') or g.get('home'))
        if away and home and away!=home:
            matchups[f'{away} @ {home}']=(away,home,g)
    if not matchups:
        st.info('No valid games found for this slate.')
        return
    ranked=list((np_snapshot or {}).get('rankings') or [])
    if st.session_state.get('signals_day')==np_day:
        frame=st.session_state.get('signals_ranked')
        if isinstance(frame,pd.DataFrame) and not frame.empty:
            ranked=frame.to_dict('records')
    ranked=injf.filter_records(ranked,_np_injured)
    choices=(['All matchups'] if ranked else [])+list(matchups)
    game=st.selectbox('Matchup',choices,key=f'sr_game_{np_day}')
    selected=matchups if game=='All matchups' else {game:matchups[game]}
    candidates={}
    for label,(away,home,g) in selected.items():
        for team in (away,home):
            records=[r for r in ranked if _sr_team(r.get('Team'))==team]
            # When no slate snapshot exists, restrict the fallback to the chosen game.
            if not records and game!='All matchups' and np_day>=np_eastern_today().isoformat():
                records=injf.filter_records(_sr_roster_cached(team,SEASON),_np_injured)
            for r in records:
                p=_sr.pid(r.get('Player ID') or r.get('id'))
                name=r.get('Player')
                position=str(r.get('Position') or '')
                if not p or not isinstance(name,str) or not name or not _sr.posgroup(position):
                    continue
                avg=_sr.number(r.get('Season SOG/G'))
                if avg is None:
                    avg=_sr.number(r.get('Shots/G L10'))
                candidates[p]=dict(id=p,name=name,team=team,position=position,away=away,home=home,
                    opp=home if team==away else away,start=g.get('Start (UTC)') or g.get('start'),
                    order=avg if avg is not None else -1,season_shots=_sr.number(r.get('Season SOG')))
    if not candidates:
        st.info('No eligible skaters in this selection. Load the slate on Home or select an individual matchup; past slates require a saved ranking snapshot.')
        return
    options=sorted(candidates,key=lambda p:(-candidates[p]['order'],candidates[p]['name']))
    pkey=f'sr_players_{np_day}_{game}'
    if pkey in st.session_state and any(p not in candidates for p in st.session_state[pkey]):
        st.session_state[pkey]=[p for p in st.session_state[pkey] if p in candidates]
    players=st.multiselect('Compare up to three skaters',options,default=options[:min(3,len(options))],
        max_selections=3,format_func=lambda p:f"{candidates[p]['name']} · {candidates[p]['team']}",key=pkey)
    if not players:
        st.info('Select at least one skater.')
        return
    st.caption('Injured players excluded when reported; roster eligibility is not confirmation of tonight’s lineup.')
    d1,d2=st.columns(2)
    detail=d1.checkbox('Detailed rink and opponent analysis',key='sr_detail',value=False,
        help='Loads a bounded, cached MoneyPuck shot archive and up to seven completed opponent boxscores.')
    get_prices=d2.checkbox('Refresh SOG prices',key='sr_prices',value=True,
        help='Uses the existing 30-minute PropLine budget/cache and uploaded quotes when enabled.')
    canon=[]
    frames=[]
    if isinstance(_np_shared_quotes,pd.DataFrame) and not _np_shared_quotes.empty:
        frames.append(_np_shared_quotes[_np_shared_quotes['market']=='player_shots_on_goal'] if 'market' in _np_shared_quotes else pd.DataFrame())
    if get_prices and _np_key and _np_source in ('Automatic API','Combine both') and np_day>=np_eastern_today().isoformat():
        try:
            frame,_=np_live_odds_cached(_np_key,_np_regions,'player_shots_on_goal',key_pool=_np_key_pool)
            if isinstance(frame,pd.DataFrame) and not frame.empty:
                frames.append(injf.filter_quotes(frame,_np_injured))
        except Exception:
            st.caption('SOG sportsbook feed is unavailable. No prices will be fabricated.')
    if frames:
        canon,_=_sr_ob.normalize(pd.concat(frames,ignore_index=True),games,np_day,market_filter='All player props')
    stats={}
    with ThreadPoolExecutor(max_workers=min(3,len(players))) as pool:
        jobs={pool.submit(_sr_logs_cached,p,SEASON,np_day):p for p in players}
        for job in as_completed(jobs):
            try:
                stats[jobs[job]]=job.result()
            except Exception:
                stats[jobs[job]]=None
    data={}
    opponent_ids={}
    if detail:
        with st.spinner('Loading cached pre-slate shot map and opponent context…'):
            data=_sr_zones_cached(np_day,SEASON)
        if not data:
            with st.spinner('MoneyPuck unavailable; loading bounded official NHL recent-game sample…'):
                data,opponent_ids=_sr_official_fallback(players,candidates,stats,np_day,SEASON)
            if data:
                st.caption(f'Official NHL fallback: selected skaters’ last 15 games; opponents’ last seven; league reference up to 16 recent games ({data["reference_games"]} loaded). Not season-wide.')
            else:
                st.warning('Detailed shot data unavailable or incomplete; the NHL game-log reports remain available.')
        else:
            st.caption(f'Shot-map data: MoneyPuck.com · {len(data["covered"])} covered regular-season games before the slate.')
    else:
        st.caption('Enable detailed rink and opponent analysis for the seven-area maps, man-advantage shot share and comparable-shooter samples.')
    totals=_sr.shot_totals(data,np_day) if data else {}
    opponents={}
    if data:
        for opp in {candidates[p]['opp'] for p in players}:
            ids=opponent_ids.get(opp,()) if data.get('fallback') else sorted((gid for gid,(d,a,h) in data['covered'].items() if opp in (a,h)),
                key=lambda gid:(data['covered'][gid][0],gid),reverse=True)[:7]
            opponents[opp]=_sr_boxes_cached(tuple(ids))
    html=[]
    signal_rows=[]
    for p in players:
        r=candidates[p]
        unique=sum(1 for other in candidates.values() if other['away']==r['away'] and other['home']==r['home'] and _sr_name(other['name'])==_sr_name(r['name']))==1
        prices=_sr.best_prices(canon,r['name'],r['team'],r['away'],r['home'],unique)
        available=sorted(prices)
        default=max(available,key=lambda line:(len(prices[line]),-abs(line-2.5))) if available else (1.5 if r['position']=='D' else 2.5)
        opts=sorted(set([.5,1.5,2.5,3.5,4.5,5.5,6.5,7.5,8.5,9.5]+available))
        line=st.selectbox(f"{r['name']} · SOG threshold",opts,index=opts.index(default),format_func=lambda value:f'Over {value:g}'+(' · quoted' if value in prices else ' · analysis only'),key=f'sr_line_{np_day}_{p}')
        z=_sr.player_zone(data,r['team'],p,r['opp']) if data else None
        group=_sr.posgroup(r['position'])
        cohort=[other for other in candidates.values() if other['team']==r['team'] and _sr.posgroup(other['position'])==group]
        rank=None
        if data and totals.get((r['team'],p),0)>0:
            score=totals[(r['team'],p)]
            above=sum(totals.get((r['team'],o['id']),0)>score for o in cohort)
            tied=sum(totals.get((r['team'],o['id']),0)==score for o in cohort)
            if tied==1:
                rank=above+1
        if data.get('fallback'):
            r={**r,'fallback':True}
            if cohort and all(o['season_shots'] is not None for o in cohort) and r['season_shots'] is not None:
                score=r['season_shots']
                if sum(o['season_shots']==score for o in cohort)==1:
                    rank=1+sum(o['season_shots']>score for o in cohort)
            tiers=_sr.position_peers(r['opp'],group,opponents.get(r['opp'],[]),np_day)
            tiers['archived'],tiers['archived_games']=_sr.snapshot_tiers(r['opp'],group,opponents.get(r['opp'],[]),np_day,load_snapshot)
            failed=tiers['failed']
        else:
            tiers,failed=_sr.comparable(data,r['opp'],group,opponents.get(r['opp'],[])) if data else (None,0)
        opp_rates=data.get('rates',{}).get(r['opp'],{})
        lg=data.get('league',{})
        opp_rate=sum(opp_rates.values()) if opp_rates else None
        league_rate=sum(lg.values()) if lg else None
        if stats.get(p) is None:
            st.warning(f"{r['name']}: official NHL game log unavailable.")
        signal_rows.append(dict(name=r['name'],game=f"{r['away']} @ {r['home']}",start=r['start'],
            metrics=_sr.metrics(stats.get(p) or [],line,opp_rate,league_rate),zones=z))
        html.append(_sr.report_html(r,stats.get(p) or [],line,prices.get(line,{}),z,tiers,rank,group,
            _sr.pp_share(data,r['team'],p),opp_rate,league_rate,format_game_time(r['start']),failed))
    _sr_signal.render(st,'Strongest signal · Shot volume and matchup',_sr_signal.scouting_screen(signal_rows),
        _sr_signal.SCOUT_RULE,'Among the selected skaters, independent of SOG threshold',getattr(_np_injured,'verified',False),
        empty_reason='No selected pregame skater has usable shot-volume data. Choose an upcoming game and check the game logs.')
    st.markdown(_sr.CSS+'<div class="sr-grid">'+''.join(html)+'</div>',unsafe_allow_html=True)
    st.caption('Loaded-roster ranks may be incomplete before the slate snapshot finishes. NHL official regular-season game logs and boxscores; only games before the chosen date. Shot outlook is an uncalibrated Poisson estimate (65% season, 35% last 10; capped opponent adjustment when covered), not the anytime-goal model. Prices require an exact Over line, matching event and player name, pregame state, and a quote updated within two hours. Thresholds without a price are analysis-only. No selection is a guarantee.')
_sr_render()
