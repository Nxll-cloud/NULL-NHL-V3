import dashboard_recreation as _dash_live
@st.fragment(run_every=('30s' if _v56_live_n else None))
def _dash_live_fragment():
    if globals().get('_V56_DIR'):
        st.info('Live high-volume board does not use demo game data.')
        return
    _scores, _ = v56_scores_cached(np_day)
    _pbp, _ = v56_collect(False, scores=_scores)
    _results = v56_slate_results(scores=_scores, pbp=_pbp, memory={})
    _dash_live.render_live(_results, globals().get('_mc_pp_index'))
with safe_section('Live high-volume skaters'):
    _dash_live_fragment()

import zero_goal_skaters as _zg
import strong_signals as _zg_signal
import odds_intelligence_v46 as _zg_oi
def _zg_render():
    st.markdown(v5.tab_head('NULL’S PLAYBOOK · FIRST OF THE SEASON','Zero Goal Skaters','Skaters without a goal before the selected slate, with model chances and available anytime-goal prices.'),unsafe_allow_html=True)
    st.caption(f'{np_day} · Selected slate from Home · Existing 30-minute refresh')
    games=(np_snapshot or {}).get('games') or schedule_cached(np_day) or []
    ranked=list((np_snapshot or {}).get('rankings') or [])
    if st.session_state.get('signals_day')==np_day:
        active=st.session_state.get('signals_ranked')
        if isinstance(active,pd.DataFrame) and not active.empty: ranked=active.to_dict('records')
    # Optional exact season shot totals for older snapshots; reuse cached NHL team data.
    if st.button('Load exact season shot totals',key='zg_load_shots'):
        teams=sorted({r.get('Team') for r in ranked if r.get('Team') and _zg.number(r.get('Goals/G Prior'))==0 and _zg.number(r.get('Prior GP'))})
        totals={}
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures={pool.submit(team_cached,t,np_day):t for t in teams}
            for f in as_completed(futures):
                try:
                    records,_=f.result()
                    for r in records:
                        if r.get('Data status')=='Historical log available' and r.get('GP') and r.get('Goals')==0:
                            totals[str(int(r['id']))]=(r['GP'],r['Shots'])
                except Exception: continue
        st.session_state['zg_shots']=(np_day,totals)
    saved=st.session_state.get('zg_shots')
    if saved and saved[0]==np_day:
        ranked=[dict(r) for r in ranked]
        for r in ranked:
            try:
                gp,shots=saved[1][str(int(float(r['Player ID'])))]
                if gp==r.get('Prior GP'):
                    r.update({'Season SOG':shots,'Season SOG/G':shots/gp})
            except (KeyError,ValueError,TypeError): pass
    quotes=_np_shared_quotes
    extra=globals().get('_obd_sgo_props')
    if isinstance(extra,pd.DataFrame) and not extra.empty and _np_source in ('Automatic API','Combine both'):
        quotes=pd.concat([quotes,extra],ignore_index=True)
    chances=_zg_oi.load_model_chances(np_day,globals().get('_v56_results'),ranked)
    scorer=sctn.active(st.session_state,np_day) or {}
    scored={str(k) for k in scorer.get('players',{})} if not scorer.get('demo') else set()
    f=_zg.build(ranked,games,quotes,np_day,chances,scored)
    if f.empty:
        _zg_signal.render(st,'Strongest signal · First goal of the season',None,_zg_signal.ZERO_RULE,'Selected slate',getattr(_np_injured,'verified',False),empty_reason='No scheduled games loaded for this date.' if not games else ('Building the player rankings. This signal updates automatically.' if globals().get('np_live_rank_status') in ('loading','busy') else 'Waiting for verified slate rankings. Check shared ranking status.') if not ranked else 'No verified season-zero skaters in loaded rankings.')
        st.info('No verified zero-goal skaters in the loaded slate rankings. The shared ranking job supplies this table automatically.')
        return
    st.caption(f'{len(f)} qualifying skaters before filters · Current roster/ranking coverage only (not confirmed dressed lineups).')
    game_options=['All games']+sorted(f['Game'].unique())
    game=st.radio('Quick select',game_options,horizontal=True,key='zg_game')
    c1,c2,c3=st.columns(3)
    min_gp=c1.selectbox('Minimum games played',[3,5,10,15,20,25,30],index=1,key='zg_gp')
    pos=c2.selectbox('Position',['All']+sorted(f['Pos'].dropna().unique()),key='zg_pos')
    team=c3.selectbox('Team',['All']+sorted(f['Team'].dropna().unique()),key='zg_team')
    search=st.text_input('Search skaters',key='zg_search')
    hide_scored=st.checkbox('Hide players who already scored on this slate',value=True,key='zg_hide_scored')
    f=f[f['GP']>=min_gp]
    if game!='All games': f=f[f['Game']==game]
    if pos!='All': f=f[f['Pos']==pos]
    if team!='All': f=f[f['Team']==team]
    if search: f=f[f['Skater'].str.contains(search,case=False,regex=False)]
    if hide_scored: f=f[~f['Scored on slate']]
    sort=st.selectbox('Sort by',['Goal prob %','L5 SOG/G','SOG/G','SOG','GP','Best odds'],key='zg_sort')
    f=f.sort_values(sort,ascending=False,na_position='last')
    _zg_signal.render(st,'Strongest signal · First goal of the season',_zg_signal.zero_screen(f.to_dict('records')),
        _zg_signal.ZERO_RULE,'Current matchup and table filters',getattr(_np_injured,'verified',False),
        empty_reason='No eligible pregame season-zero skater with model or recent shot data. Check filters and shared ranking status.')
    st.caption(f'{len(f)} skaters matching filters')
    st.dataframe(f.drop(columns=['Player ID']),hide_index=True,use_container_width=True,
        column_config={'Skater':st.column_config.TextColumn(pinned=True),
        'Goal prob %':st.column_config.NumberColumn(format='%.1f%%'),
        'SOG/G':st.column_config.NumberColumn(format='%.2f'),
        'L5 SOG/G':st.column_config.NumberColumn(format='%.2f'),
        'L10 SOG/G':st.column_config.NumberColumn(format='%.2f')})
    st.caption('Zero goals means zero prior regular-season goals, not zero career goals. Blank fields are unavailable; iFF, HD, shot quality and TOI/G are not yet supplied. Odds use pregame quotes only and name-only matches are provisional. Model probabilities are estimates, not guarantees.')
_zg_render()
