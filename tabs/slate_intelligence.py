import slate_intelligence as _si
import strong_signals as _si_signal
def _si_render():
    st.markdown(v5.tab_head('NULL’S PLAYBOOK · SLATE INTELLIGENCE','Slate Intelligence','Daily goal probability, market value and scoring history.'),unsafe_allow_html=True)
    ranked=list((np_snapshot or {}).get('rankings') or [])
    if st.session_state.get('signals_day')==np_day:
        current=st.session_state.get('signals_ranked')
        if isinstance(current,pd.DataFrame) and not current.empty:
            ranked=current.to_dict('records')
    games=(np_snapshot or {}).get('games') or schedule_cached(np_day) or []
    quotes=_np_shared_quotes
    extra=globals().get('_obd_sgo_props')
    if isinstance(extra,pd.DataFrame) and not extra.empty and _np_source in ('Automatic API','Combine both'):
        quotes=pd.concat([quotes,extra],ignore_index=True)
    chances=_si.load_model_chances(np_day,globals().get('_v56_results'),ranked)
    frame,audit=_si.build(quotes,games,np_day,ranked,chances)
    st.caption(f'{np_day} · Shared odds feed · 30-minute app refresh · Pregame model only; no live EV.')
    if frame.empty:
        _si_signal.render(st,'Strongest signal · Goal probability and price',None,_si_signal.SLATE_RULE,'Selected slate',getattr(_np_injured,'verified',False),empty_reason='No scheduled games loaded for this date.' if not games else 'Waiting for validated anytime-goal odds. Check the Odds tab.')
        st.info('No validated anytime-goal quotes for this slate. Check the Odds tab and selected feed.')
        return
    c1,c2,c3=st.columns(3)
    game=c1.selectbox('Game',['All games']+sorted(frame['Game'].unique()),key='si_game')
    pre=c2.checkbox('Pregame only',value=True,key='si_pre')
    pos=c3.checkbox('Positive model EV only',key='si_positive')
    if game!='All games': frame=frame[frame['Game']==game]
    if pre: frame=frame[frame['State']=='pre']
    if pos: frame=frame[frame['Model EV %']>0]
    search=st.text_input('Search player',key='si_search')
    if search: frame=frame[frame['Player'].str.contains(search,case=False,regex=False)]
    sort=st.selectbox('Sort by',['Model %','Model EV %','Gap (cents)','L5 SOG/game','Books'],key='si_sort')
    frame=frame.sort_values(sort,ascending=False,na_position='last')
    _si_signal.render(st,'Strongest signal · Goal probability and price',_si_signal.slate_screen(frame.to_dict('records')),
        _si_signal.SLATE_RULE,'Current matchup and table filters',getattr(_np_injured,'verified',False),
        empty_reason=('Building the player rankings. This signal updates automatically when the shared ranking job finishes.' if not ranked and globals().get('np_live_rank_status') in ('loading','busy') else 'No eligible pregame player with matched identity and model or shot data. Check the ranking status and filters.'))
    if frame.empty:
        st.info('No players match these filters.')
        return
    st.caption(f'{len(frame)} players · {frame["Model %"].notna().sum()} with model estimates. Fair odds are model-derived, not market no-vig odds. Name-only matches are provisional.')
    st.dataframe(frame.drop(columns=['Player ID','Opponent']),hide_index=True,use_container_width=True,
        column_config={'Player':st.column_config.TextColumn(pinned=True),
                       'Model %':st.column_config.NumberColumn(format='%.1f%%'),
                       'Model EV %':st.column_config.NumberColumn(format='%.2f%%'),
                       'Break-even %':st.column_config.NumberColumn(format='%.1f%%')})
    st.caption('Blank cells mean unavailable. Market gaps are not proof of scoring. Model EV uses the best posted price and the model probability.')
    st.subheader('Player history')
    options={f"{r['Player']} · {r['Game']}":r for r in frame.to_dict('records') if r['Player ID']}
    if options:
        selected=st.selectbox('Inspect player',list(options),key='si_history_player')
        r=options[selected]
        key=(np_day,r['Player ID'],r['Opponent'])
        if st.button('Load verified game history',key='si_history_load'):
            st.session_state['si_history_result']=(key,_si.history(r['Player ID'],np_day,r['Opponent']))
        saved=st.session_state.get('si_history_result')
        if saved and saved[0]==key:
            h=saved[1]
            st.dataframe(pd.DataFrame([{k:v for k,v in h.items() if k!='Recent goals (old → new)'}]),hide_index=True,use_container_width=True)
            st.bar_chart(h['Recent goals (old → new)'])
            st.caption('Regular season, before slate date. Four-season rate is not career rate. Opponent sample size and available seasons shown.')
    st.caption('Experimental numbers and storyline indicators remain in their existing tabs; unavailable data is not inferred.')
_si_render()
