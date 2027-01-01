"""Null's Playbook V5.6 · odds tab. Executed by tabs.run_tab() inside the app's namespace (split from app.py, unchanged logic)."""
import html as _odds_html
import odds_intelligence_v46 as oddsc_mb
_odds_src_now=st.session_state.get('v46_source','Automatic API')
st.markdown(v5.tab_head('NULL’S PLAYBOOK · ODDS INTELLIGENCE','Odds Intelligence','Find the strongest prices. Compare the market. Follow your model.',
    chips=[(f'Source · {_odds_src_now}','odds'),('API connected' if _np_key else 'No API key · CSV import available','ok' if _np_key else 'warn'),('Anytime goal scorer','muted')],tone='odds'),unsafe_allow_html=True)
if _np_odds_scorers is not None:
    v5.html_block(st,oddsc.compact_html(_np_odds_scorers),extra_class='v59-osw')
_obd_slot=st.container()
if _np_odds_scorers and _np_odds_scorers.get('rows'):
    with st.expander('Full scorer projections by game & source details',expanded=False):
        v5.html_block(st,oddsc.section_html(_np_odds_scorers,limit=0,per_game=True,heading='Full anytime-goal projections'),
                      extra_class='v59-osw')
api_df=_np_live_quotes
if _np_live_error:
    st.warning(f'Live prices unavailable: {_np_live_error}')
elif not _np_key:
    st.info('Connect your odds feed in app secrets to enable automatic price comparison. CSV import is also available.'+((' '+_np_key_help) if _np_key_help else ''))
elif _np_live_warnings:
    st.caption(f'Coverage notice: {len(_np_live_warnings)} events could not be retrieved.')
with st.expander('⚙️ Import & display preferences',expanded=False):
    source_choice=st.radio('Odds source',['Automatic API','Uploaded CSV','Combine both'],horizontal=False,key='v46_source')
    uploaded_odds=st.file_uploader('Optional CSV odds import',type=['csv'],key='playbook_odds_upload')
    if uploaded_odds is not None:
        try:
            st.session_state['playbook_odds_data']=pd.read_csv(uploaded_odds,dtype={'event_id':str,'line':str})
        except (ValueError,UnicodeError) as exc:
            st.warning(f'CSV could not be read: {exc}')
    st.download_button('CSV template',CSV_TEMPLATE,file_name='playbook_odds_template.csv',mime='text/csv')
    st.caption('Quote coverage depends on your data subscription. Credentials and technical source fields are not displayed.')
source_choice=st.session_state.get('v46_source','Automatic API')
csv_df=st.session_state.get('playbook_odds_data')
selected_frames=[]
if source_choice in ('Automatic API','Combine both') and isinstance(api_df,pd.DataFrame) and not api_df.empty:
    selected_frames.append(api_df)
if source_choice in ('Uploaded CSV','Combine both') and isinstance(csv_df,pd.DataFrame) and not csv_df.empty:
    selected_frames.append(csv_df)
with st.expander('Market Scanner · compare payouts', expanded=False):
    if selected_frames:
        raw_quotes=pd.concat(selected_frames,ignore_index=True)
        try:
            _ms_rank=list((np_snapshot or {}).get('rankings') or [])
            try:
                import jersey_v61 as _ms_jy
                _ms_games=(np_snapshot or {}).get('games') or _obd.games_from_quotes(raw_quotes,np_day)
                _ms_teams=sorted({str(g.get(k) or '').upper() for g in (_ms_games or []) for k in ('Away','Home') if g.get(k)})
                if _ms_teams and 'v55_roster_records_cached' in globals():
                    _ms_rmaps=v55_roster_records_cached(tuple(_ms_teams))[0]
                    if _ms_rmaps:
                        _ms_rank=_ms_jy.merge_roster_records(_ms_rank,_ms_rmaps)
            except Exception:
                pass
            price_rows,discrepancies=compare_odds(raw_quotes,join_player_names=True,roster=_ms_rank)
            audit=quote_audit(raw_quotes,price_rows)
            st.session_state['v46_odds_count']=int(price_rows['sportsbook'].nunique())
            _best_gap=pd.to_numeric(discrepancies.get('decimal_price_improvement_pct'),errors='coerce') if not discrepancies.empty else pd.Series(dtype=float)
            st.markdown(ui.stat_strip([('Sportsbooks',int(price_rows['sportsbook'].nunique()),'odds'),('Matched props',len(discrepancies),'overlap'),
                ('Valid quotes',f'{len(price_rows):,}','muted'),('Largest gap',(ui.fmt_num(_best_gap.max())+'%') if _best_gap.notna().any() else '—','stat')]),unsafe_allow_html=True)
            if audit['excluded_or_consolidated']:
                st.caption(f"{audit['received']:,} received · {audit['accepted']:,} retained · {audit['excluded_or_consolidated']:,} excluded or duplicate quotes consolidated")
            else:
                st.caption(f"{audit['accepted']:,} validated quotes")
            if discrepancies.empty:
                st.info('No identical player props currently have prices from at least two sportsbooks.')
            else:
                model_ranked=st.session_state.get('signals_ranked')
                if not (isinstance(model_ranked,pd.DataFrame) and st.session_state.get('signals_day')==np_day):
                    model_ranked=None
                combined=attach_model(discrepancies,model_ranked)
                # V7.2 model-backed flag: Model chance (not the V3.2 index) minus the best price's no-vig chance, see odds_intelligence_v46.
                _mb_margin=oddsc_mb.clamp_margin(st.session_state.get('v72_mb_margin',oddsc_mb.MODEL_BACKED_MARGIN_PTS))
                _mb_chances=oddsc_mb.load_model_chances(np_day,globals().get('_v56_results'),(np_snapshot or {}).get('rankings')) if model_ranked is not None else {}
                combined=oddsc_mb.attach_model_edge(combined,_mb_chances,_mb_margin,quotes=price_rows)
                st.markdown(ui.section('Market scanner','Identical event, market and line compared across books','📈','odds'),unsafe_allow_html=True)
                st.caption('Identity verification is required before a price gap can be considered actionable. Name-only provider quotes are unverified.')
                f1,f2,f3,f4=st.columns(4)
                with f1:
                    view_mode=st.selectbox('Sort by',['Biggest discrepancy','Model-backed','Model edge','Longshots'],key='v46_mode')
                with f2:
                    book_min=st.selectbox('Books compared',[2,3,4,5],key='v46_min_books')
                with f3:
                    rank_limit=st.selectbox('Statistical shortlist',['All players','Top 25','Top 50','Top 100'],key='v47_rank_filter')
                with f4:
                    identity_view=st.selectbox('Identity review',['All quotes (unverified)','Flagged name collisions only'],key='v47_identity_view')
                g1,g2=st.columns(2)
                with g1:
                    st.number_input('Model-backed margin (pts)',min_value=oddsc_mb.MARGIN_MIN_PTS,max_value=oddsc_mb.MARGIN_MAX_PTS,step=oddsc_mb.MARGIN_STEP_PTS,
                        value=oddsc_mb.MODEL_BACKED_MARGIN_PTS,key='v72_mb_margin',
                        help='Flag a prop when the model chance beats the best price’s no-vig chance (implied × 0.86) by at least this many percentage points.')
                with g2:
                    mb_only=st.checkbox('Model-backed only',key='v72_mb_only',help='Show only props that clear the margin.')
                show=combined[combined['sportsbooks_compared']>=book_min]
                if rank_limit!='All players':
                    show=show[pd.to_numeric(show['model_rank'],errors='coerce')<=int(rank_limit.split()[-1])]
                if identity_view=='Flagged name collisions only':
                    show=show[show['identity_status'].str.startswith('Ambiguous',na=False)]
                show=order_opportunities(show,view_mode,model_backed_only=mb_only)
                st.caption('Use this to spot payout gaps on the same prop. A bigger gap does not mean a player is likelier to score or that the price is profitable.')
                if show.empty:
                    st.info('No props match these filters.')
                else:
                    _overview=show.head(30)[[c for c in ['player','team','best_odds','best_sportsbook','worst_odds','worst_sportsbook','sportsbooks_compared','decimal_price_improvement_pct','model_rank'] if c in show]].copy()
                    for _c in ('best_odds','worst_odds'):
                        if _c in _overview: _overview[_c]=_overview[_c].map(price_label)
                    _overview['decimal_price_improvement_pct']=pd.to_numeric(_overview['decimal_price_improvement_pct'],errors='coerce')
                    _gmax=float(_overview['decimal_price_improvement_pct'].max()) if _overview['decimal_price_improvement_pct'].notna().any() else 0.0
                    with st.expander('📋 Compact comparison table',expanded=False):
                        st.dataframe(_overview,hide_index=True,use_container_width=True,column_config={
                            'player':'Player','team':'Team','best_odds':'Best','best_sportsbook':'Best book','worst_odds':'Low','worst_sportsbook':'Low book',
                            'sportsbooks_compared':st.column_config.NumberColumn('Books',format='%d'),
                            'decimal_price_improvement_pct':st.column_config.ProgressColumn('Payout gap',format='%.1f%%',min_value=0.0,max_value=max(_gmax,1.0)),
                            'model_rank':st.column_config.NumberColumn('Model rank',format='#%d')})
                    for ix,(_,r) in enumerate(show.head(30).iterrows()):
                        rank=pd.to_numeric(r.get('model_rank'),errors='coerce')
                        rank_text=f"Model #{int(rank)}" if pd.notna(rank) else "Model rank unavailable"
                        _team=r.get('team','')
                        _team='' if pd.isna(_team) else _team
                        _mbf=oddsc_mb.model_backed_label(r['model_edge_pts']) if bool(r.get('model_backed')) else ''
                        _mbt=(f"Model chance {r['model_chance']*100:.1f}% vs best-price no-vig {r['book_nv_best']*100:.1f}%"
                              +(f" · consensus no-vig {r['book_nv_consensus']*100:.1f}%" if pd.notna(r.get('book_nv_consensus')) else '')) if _mbf else None
                        st.markdown(ui.odds_card(r['player'],_team,r.get('player_id',''),price_label(r['best_odds']),r['best_sportsbook'],price_label(r['worst_odds']),r['worst_sportsbook'],
                            r['decimal_price_improvement_pct'],r['sportsbooks_compared'],rank_text,r.get('identity_status','Unverified'),season=SEASON,model_flag=_mbf,model_flag_title=_mbt),unsafe_allow_html=True)
                        with st.expander(f'Compare all sportsbook prices · {r["player"]}',expanded=False):
                            options=quotes_for_market(price_rows,r)
                            options=options[['sportsbook','american_odds','updated_at']].copy()
                            options.columns=['Sportsbook','American odds','Updated (UTC)']
                            options['American odds']=options['American odds'].map(price_label)
                            options['Updated (UTC)']=pd.to_datetime(options['Updated (UTC)'],utc=True,errors='coerce').dt.strftime('%b %d · %H:%M UTC')
                            st.dataframe(options,hide_index=True,use_container_width=True)
                    if len(show)>30:
                        st.caption(f'Showing 30 of {len(show)} opportunities. Download the complete comparison below.')
                    st.download_button('Export all comparisons',show.drop(columns=['_player_group'],errors='ignore').to_csv(index=False),file_name='nulls_playbook_v46_odds.csv',mime='text/csv')
                if model_ranked is not None and not _mb_chances:
                    st.caption('Model chances for the selected date are not available yet, so no prop can be flagged model-backed.')
                elif _mb_chances:
                    st.caption(f'Model-backed = model chance minus the best price’s no-vig chance (implied × {oddsc_mb.FAIR_FACTOR}) is at least {_mb_margin:g} pts. Model chance is the app’s goal probability, not the V3.2 index.')
                if model_ranked is None:
                    st.caption('Model rankings for the selected date are not loaded yet; price discrepancies remain available.')
        except ValueError as exc:
            st.warning(f'Unable to validate current quotes: {exc}')
    else:
        st.info('No sportsbook quotes available for the selected source.')
# V6.1: Multi-book odds board (new section; nothing above changes). Props reuse the shared quotes; game lines are
# fetched only when a game-line market is selected (same 30-min QuoteCache). Display only.
import odds_board_v61 as _obd
with _obd_slot, safe_section('Multi-book odds board'):
    st.markdown(ui.section('Multi-book odds board','Same line across every sportsbook · green is the best price','📊','odds'),unsafe_allow_html=True)
    # Same fallback as Home: a missing tonight snapshot (common before the workflow runs) must not blank the board.
    _obd_games=(np_snapshot or {}).get('games') or []
    if not _obd_games:
        try:
            _obd_games=list(schedule_cached(np_day) or [])
        except Exception:
            _obd_games=[]
    _obd_c1,_obd_c2=st.columns([3,2])
    with _obd_c1:
        _obd_market=st.selectbox('Market',list(_obd.MARKET_FILTERS),index=0,key='v61_obd_market')
    with _obd_c2:
        _obd_flag=(st.segmented_control('Show',list(_obd.FLAG_FILTERS),default='All',key='v61_obd_flag') if hasattr(st,'segmented_control')
                   else st.radio('Show',list(_obd.FLAG_FILTERS),horizontal=True,key='v61_obd_flag')) or 'All'
    _obd_quotes,_obd_lerr,_obd_notes=_np_shared_quotes,None,[]
    _obd_cache_get=lambda f,k,r,m:np_quote_cache().get(f,k,r,m)
    # V6.3: SportsGameOdds anytime props (bet365, Pinnacle ...) from the same cached SGO response as its game lines.
    _obd_sgo_props=pd.DataFrame()
    if _obd_market in _obd.PROP_FILTERS and _np_source in ('Automatic API','Combine both'):
        _obd_sgo_props,_obd_sgo_note,_obd_sgo_err=_obd.load_sgo_props(_obd_cache_get,_np_extra_keys)
        _obd_sgo_props=injf.filter_quotes(_obd_sgo_props,_np_injured)
        _obd_notes=[n for n in (_obd_sgo_note,_obd_sgo_err) if n]
        if not _obd_sgo_props.empty:
            _obd_quotes=pd.concat([q for q in (_np_shared_quotes,_obd_sgo_props) if isinstance(q,pd.DataFrame) and not q.empty],ignore_index=True)
    _obd_fg_error,_obd_fg_status=None,{}
    if _obd_market==_obd.FIRST_GOAL:
        # V7.4: First goal scorer reuses the ONE cached player_first_goal request the First goal board already makes
        # (np_firstgoal_cached, app.py): no extra PropLine request. Anytime quotes are left out: never mixed.
        _obd_fg=globals().get('_np_firstgoal') or {}
        _obd_fg_error=globals().get('_np_firstgoal_error')
        _obd_fg_parts=[]
        if _np_source in ('Automatic API','Combine both') and isinstance(_obd_fg.get('frame'),pd.DataFrame) and not _obd_fg['frame'].empty:
            _obd_fg_parts.append(_obd_fg['frame'])
            _obd_fg_status=dict(_obd_fg['frame'].attrs.get('feed_status') or {})
        if _np_source in ('Uploaded CSV','Combine both') and isinstance(csv_df,pd.DataFrame) and not csv_df.empty:
            _obd_fg_parts.append(injf.filter_quotes(csv_df,_np_injured))
        _obd_quotes=pd.concat(_obd_fg_parts,ignore_index=True) if _obd_fg_parts else pd.DataFrame()
    if _obd_market in _obd.LINE_FILTERS:
        _obd_lines,_obd_lnotes,_obd_lerr=_obd.load_lines(_obd_cache_get,_np_key if isinstance(_np_key,str) else '',_np_extra_keys,regions=_np_regions,key_pool=_np_key_pool)
        _obd_notes=list(_obd_notes)+list(_obd_lnotes)
        _obd_parts=[q for q in ((_np_shared_quotes,_obd_sgo_props) if _obd_market=='Everything' else ())+(_obd_lines,) if isinstance(q,pd.DataFrame) and not q.empty]
        _obd_quotes=pd.concat(_obd_parts,ignore_index=True) if _obd_parts else pd.DataFrame()
    # V6.2: when the keyed feeds give no row for this market group, fall back to ESPN's free DraftKings prices (1 book,
    # labelled) and say why the multi-book feed is empty. Nothing changes when the keyed feeds have rows.
    if not _obd_games:
        _obd_games=_obd.games_from_quotes(_obd_quotes,np_day)
    _obd_pre=st.session_state.get('v61_obd_state')=='Pre-game only'
    _obd_primary_canon,_obd_primary_rep=_obd.normalize(_obd_quotes,_obd_games,np_day,market_filter=_obd_market)
    _obd_primary_reason=None if _obd_primary_canon else _obd.empty_reason(_obd_market,_np_source,bool(_np_key),_obd_fg_error if _obd_market==_obd.FIRST_GOAL else _np_live_error,_np_shared_error,
        _np_shared_quotes,_obd_primary_rep,_obd_games,lines_error=_obd_lerr,n_rows_unfiltered=0,pregame_only=_obd_pre)
    _obd_used=[]
    if _obd_primary_reason and _obd_primary_reason[0] not in ('No games on this slate','Every game has started'):
        _obd_idx=oddsc.slate_index(_obd_games,(np_snapshot or {}).get('rankings') or [])
        _obd_quotes,_obd_used,_obd_fb_notes=_obd.with_espn_fallback(_obd_quotes,_obd_games,np_day,_obd_market,_np_source,
            espn_props=lambda:(np_espn_scorer_quotes(np_day,_obd_idx) or ([],[]))[0],espn_lines=lambda:np_espn_lines(np_day))
        _obd_notes=list(_obd_notes)+list(_obd_fb_notes)
        if not _obd_games:
            _obd_games=_obd.games_from_quotes(_obd_quotes,np_day)
    _obd_quotes=injf.filter_quotes(_obd_quotes,_np_injured)
    _obd_canon,_obd_rep=_obd.normalize(_obd_quotes,_obd_games,np_day,market_filter=_obd_market)
    # Jersey numbers & full roster identity: snapshot rankings + public NHL roster feed for every team on the slate.
    _obd_rank=list((np_snapshot or {}).get('rankings') or [])
    try:
        import jersey_v61 as _obd_jy
        _obd_slate_teams=sorted({str(g.get(k) or '').upper() for g in (_obd_games or []) for k in ('Away','Home') if g.get(k)})
        if _obd_slate_teams and 'v55_roster_records_cached' in globals():
            _obd_rmaps=v55_roster_records_cached(tuple(_obd_slate_teams))[0]
            if _obd_rmaps:
                _obd_rank=_obd_jy.merge_roster_records(_obd_rank,_obd_rmaps)
        _obd_need=_obd_jy.missing_teams(_obd_rank)
        _obd_maps=v55_rosters_cached(tuple(_obd_need))[0] if _obd_need else None
        if _obd_maps:
            _obd_rank=_obd_jy.fill_records(_obd_rank,_obd_jy.merge_maps(_obd_maps))
    except Exception:
        pass
    _obd_all=_obd.build_rows(_obd_canon,jerseys=_obd.jersey_index(_obd_rank))
    # V6.3: every book the feeds returned is a column; this picker (default = all) only narrows the view.
    _obd_books_all=_obd.books(_obd_all)
    _obd_n_built=len(_obd_all)
    if len(_obd_books_all)>1:
        with st.expander(f'Sportsbooks ({len(_obd_books_all)} available)', expanded=False):
            _obd_pick=st.multiselect(f'Sportsbooks ({len(_obd_books_all)} available)',_obd_books_all,default=_obd_books_all,
                                     key='v63_obd_books_'+_obd.key_id('|'.join(_obd_books_all)),label_visibility='collapsed',help='Every book returned by the odds feeds. Remove books to narrow the board.')
        _obd_all=_obd.restrict_books(_obd_all,_obd_pick)
    elif _obd_books_all:
        st.caption(f'Sportsbooks available: {_obd_books_all[0]} only.')
    # Use the same slate as the board rows. Bulk odds can include other dates; do not append raw feed events.
    # Team only sets the game; filtering is by game_key.
    _obd.migrate_board_filters(st.session_state,_obd_games)
    _obd_opts=_obd.game_choices(_obd_games)
    _obd_topts=_obd.team_choices(_obd_games)
    _prev_g=st.session_state.get('v61_obd_game_committed',_obd.GAME_ALL)
    _prev_t=st.session_state.get('v61_obd_team_committed',_obd.TEAM_ALL)
    _cur_g=st.session_state.get('v61_obd_game',_obd.GAME_ALL)
    _cur_t=st.session_state.get('v61_obd_team',_obd.TEAM_ALL)
    _changed='team' if _cur_t!=_prev_t else 'game'
    _cur_g,_cur_t=_obd.sync_game_and_team(_cur_g,_cur_t,_obd_games,changed=_changed)
    if _cur_g not in _obd_opts: _cur_g=_obd.GAME_ALL
    if _cur_t not in _obd_topts: _cur_t=_obd.TEAM_ALL
    st.session_state['v61_obd_game']=_cur_g
    st.session_state['v61_obd_team']=_cur_t
    _obd_c3,_obd_c4,_obd_c5=st.columns([3,3,2])
    with _obd_c3:
        _obd_game=st.selectbox('Game',_obd_opts,index=0,key='v61_obd_game')
    with _obd_c4:
        _obd_team=st.selectbox('Team',_obd_topts,index=0,key='v61_obd_team')
    with _obd_c5:
        _obd_state=(st.segmented_control('Games shown',list(_obd.STATE_FILTERS),default=_obd.GAME_ALL,key='v61_obd_state') if hasattr(st,'segmented_control')
                    else st.radio('Games shown',list(_obd.STATE_FILTERS),horizontal=True,key='v61_obd_state')) or _obd.GAME_ALL
    st.session_state['v61_obd_game_committed']=_obd_game
    st.session_state['v61_obd_team_committed']=_obd_team
    _obd_pre=_obd_state=='Pre-game only'
    _obd_gkey=_obd.game_key_for(_obd_games,_obd_game)
    _obd_scoped=_obd.filter_rows(_obd_all,'All','',game_key=_obd_gkey,pregame_only=_obd_pre)
    _obd_rows=_obd.filter_rows(_obd_all,_obd_flag,'',game_key=_obd_gkey,pregame_only=_obd_pre)
    _obd_n_game=sum(1 for r in _obd_all if r.get('game_key')==_obd_gkey) if _obd_gkey else None
    _obd_empty=None if _obd_rows else _obd.empty_reason(_obd_market,_np_source,bool(_np_key),_obd_fg_error if _obd_market==_obd.FIRST_GOAL else _np_live_error,_np_shared_error,_np_shared_quotes,
                                                        _obd_rep,_obd_games,lines_error=_obd_lerr,n_rows_unfiltered=len(_obd_all) or _obd_n_built,
                                                        pregame_only=_obd_pre,game_key=_obd_gkey,n_game_rows=_obd_n_game,
                                                        game_label=_obd_game if _obd_gkey else '')
    if _obd_flag == _obd.MGM_333_FILTER and not _obd_rows and _obd_scoped:
        _obd_empty=('No exact BetMGM +333 player quotes','None in the current market and filters. Make sure BetMGM is selected under Sportsbooks.')
    _obd_d=sum(1 for r in (_obd_rows or _obd_all) if _obd._row_has_disc(r['prices']))
    _obd_note=(f'{len(_obd_rows)} of {len(_obd_all)} lines · {_obd_d} with a discrepanc{"y" if _obd_d==1 else "ies"}'+(' · '+'; '.join(_obd_notes) if _obd_notes else '')
               +(f' · {st.session_state["v61_odds_failover"]}' if st.session_state.get('v61_odds_failover') else '')) if _obd_all else ''
    if _obd_market==_obd.FIRST_GOAL:
        _obd_note=(_obd_note+' · ' if _obd_note else '')+'Model-backed flags apply to Anytime goal only, so they are not shown for First goal scorer; these are book prices alone.'
    _obd_banner=_obd.fallback_note(_obd_used,_obd_primary_reason) if _obd_used and _obd_all else ''
    _obd_status=dict((_obd_fg_status if (_obd_market==_obd.FIRST_GOAL and _obd_fg_status) else _np_feed_status) or {})
    if 'bookmakers' not in _obd_status and 'regions' not in _obd_status:
        _rg,_bk=None,None
        try:
            import odds_api_v45 as _oa_scope
            _rg,_bk=_oa_scope.split_scope(_np_regions)
        except Exception:
            pass
        if _bk: _obd_status['bookmakers']=_bk
        elif _rg: _obd_status['regions']=_rg
    _obd_diag=_obd.diag_caption(_obd_status,used=_obd_used,books=_obd_books_all,
                                key_where=st.session_state.get('v61_odds_key_where'))
    # Interesting discrepancies are computed from the game/team scope, not the Show filter
    # (Tight only would otherwise hide every 8pp gap). Callouts are a separate html_block
    # so the list stays visible above the grid.
    _obd_interesting=_obd.list_interesting(_obd_scoped)
    _obd_title=_obd.market_title(_obd_market)
    _obd_calls=_obd.callouts_html(_obd_rows,interesting=_obd_interesting,market=_obd_title)
    if _obd_calls:
        v5.html_block(st,_obd_calls,extra_class='v61-obdw')
    v5.html_block(st,_obd.table_html(_obd_rows,_obd.books(_obd_scoped) or _obd.books(_obd_rows),empty=_obd_empty,note=_obd_note,banner=_obd_banner,diag=_obd_diag,interesting=_obd_interesting,include_callouts=False,market=_obd_title),extra_class='v61-obdw')


with safe_section('Sharp opportunities'):
    import dashboard_recreation as _dash_odds
    _dash_quotes = _np_shared_quotes
    _dash_extra = globals().get('_obd_sgo_props')
    if isinstance(_dash_extra,pd.DataFrame) and not _dash_extra.empty and _np_source in ('Automatic API','Combine both'):
        _dash_quotes = pd.concat([_dash_quotes,_dash_extra],ignore_index=True)
    _dash_ranked = list((np_snapshot or {}).get('rankings') or [])
    _dash_current = st.session_state.get('signals_ranked')
    if st.session_state.get('signals_day') == np_day and isinstance(_dash_current,pd.DataFrame) and not _dash_current.empty:
        _dash_ranked = _dash_current.to_dict('records')
    _dash_odds.render_sharp(_dash_quotes,(np_snapshot or {}).get('games') or schedule_cached(np_day),np_day,_dash_ranked,globals().get('_v56_results'))
