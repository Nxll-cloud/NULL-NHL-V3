"""Null's Playbook · matchup tab. Executed by tabs.run_tab() inside the app's namespace."""
from collections import Counter as _mc_counter

import matchup_display as _mc_ui
import pp_lineups as _mc_pp

# ============================================================ V5.4 Matchup Center
def _mc_set_query(key):
    if hasattr(st, 'query_params'):
        try:
            if key: st.query_params['matchup'] = key
            elif 'matchup' in st.query_params: del st.query_params['matchup']
        except Exception:
            pass

@safe_callback   # V6.1: a failing control shows a toast, not an error page
def _mc_open(key):
    st.session_state['v54_mc_game'] = key
    st.session_state['v54_mc_select'] = key
    _mc_set_query(key)

@safe_callback   # V6.1: a failing control shows a toast, not an error page
def _mc_back():
    st.session_state['v54_mc_game'] = None
    st.session_state['v54_mc_select'] = '—'
    _mc_set_query(None)

def _v59_pmark(_gl):
    """V5.9: goalie_pos_v59 marker for a Matchup Center goalie card ('most G' chip + TOP THREAT row); None = show neither."""
    if not np_flags.show_goalie_pos(st.secrets) or not (_gl or {}).get('id'):
        return None
    try:
        return gpos.marker(v59_goalie_pos_cached(_gl['id'],np_day,SEASON))
    except Exception:   # the marker must never break the tab
        return None

def _mc_goalie_grid(summary, rows, detail_by_team, extra_by_team=None, ranked=True):
    _by_team = {}
    for _r in gk.goalie_frame(rows).to_dict('records'):
        _by_team.setdefault(_r['Team'], []).append(_r)
    _cards = []
    for _i, _row in enumerate(summary.to_dict('records'), 1):
        _t = _row['Team']
        _rows = sorted(_by_team.get(_t, []), key=lambda _r: (-_r['GA'], -_r['GP']))
        _cards.append(_mc_ui.goalie_card(_row, _rows, detail_by_team.get(_t, ''), _i if ranked else None,
                                         (extra_by_team or {}).get(_t, '')))
    return '<div class="gtgrid np-gk-grid mc-goalie-grid">'+''.join(_cards)+'</div>'


st.markdown('<style>'+_mc_ui.CSS+'</style>', unsafe_allow_html=True)
_mc_meta = _mc_ui.player_metadata(np_ranked if np_ready else None)
st.markdown(v5.tab_head('NULL’S PLAYBOOK · MATCHUP CENTER','Matchup Center','Start from a pick · open its game · see both rosters’ targets, the goalies they face, live next-goal odds and real H2H',
    chips=[(f'📅 {np_day}','muted'),(f'{len(mc.slate_games(np_games))} games','odds')]),unsafe_allow_html=True)
_mc_games = vn.fill(mc.slate_games(np_games), _v56_scores)   # V5.8: arena per game (real NHL venue only)
_mc_keys = [g['key'] for g in _mc_games]
_mc_pp_index = _mc_pp.load(np_day, _mc_games)
if 'v54_mc_game' not in st.session_state and hasattr(st, 'query_params'):
    try:
        _qp = st.query_params.get('matchup')
        st.session_state['v54_mc_game'] = _qp if _qp in _mc_keys else None
    except Exception:
        st.session_state['v54_mc_game'] = None
_mc_intel, _ = intel_from_state(st.session_state, np_day)
# Matchup-only exclusion: current ESPN injury report, including day-to-day.
_mc_inj_payload = None
try:
    _mc_inj_payload = slx.espn_fetch('injuries')
    _mc_inj_names = slx.injured_players(_mc_inj_payload) | slx.out_players(_mc_inj_payload)
except Exception:
    _mc_inj_names = set()
def _mc_eligible(p):
    name = slx.norm(p.get('Player') or p.get('player') or p.get('name') or p.get('Goalie'))
    team = str(p.get('Team') or p.get('team') or '').upper()
    return (name, team) not in _mc_inj_names and (name, '') not in _mc_inj_names
if not isinstance(_mc_inj_payload, dict) or not isinstance(_mc_inj_payload.get('injuries'), list):
    st.warning('Current injury report unavailable; player availability is not verified.')
else:
    st.caption('Current ESPN injury report applied to scoring targets, including day-to-day and reserve listings.')
_mc_picks = {k: p if p and _mc_eligible(p) else None for k,p in intel_four_picks(_mc_intel).items()}
st.markdown(ui.section('Player intelligence picks','Home and Research picks · injured players excluded · open a card’s game below','🧠','overlap'),unsafe_allow_html=True)
_mc_cols = st.columns(4)
for _col,(_k,_l) in zip(_mc_cols, INTEL_LABELS):
    _pick = _mc_picks.get(_k)
    _g = mc.game_for_pick(_pick, np_games)
    _pick_label = (_mc_ui.player_label(
        {'player':_pick.get('Player'), 'player_id':_pick.get('Player ID')},
        _pick.get('Team'), _mc_meta) if _pick else None)
    with _col:  # card and its button share a column, so they stay together when columns stack on mobile
        st.markdown(ui.intel_row([ui.intel_card(_k,_l,_pick,season=SEASON,player_label=_pick_label)], solo=True),unsafe_allow_html=True)
        if _g:
            st.button(f'Open {_g["focus_team"]} vs {_g["opponent"]}', key=f'v54_mc_open_{_k}', on_click=_mc_open, args=(_g['key'],), use_container_width=True)
        elif _mc_picks.get(_k):
            st.caption('This player’s game is not on the loaded slate.')
        else:
            st.caption('No pick yet for this category.')
_sel_key = st.session_state.get('v54_mc_game')
_game = mc.find_game(np_games, _sel_key) if _sel_key else None
if _game is not None: vn.fill([_game], _v56_scores)
_mc_numbers_top = {}
if _mc_games:
    _mc_pair_counts = _mc_counter((g['away'],g['home']) for g in _mc_games)
    st.markdown(ui.section('Goalies: Goals Allowed & Tonight’s Threats',
        'Every game has its own card · rankings are not scoring probabilities','🥅','odds'),unsafe_allow_html=True)
    _v56_teams=tuple(sorted({t for g in _mc_games for t in (g['away'],g['home'])}))
    _slate_goalies,_slate_goalie_errors=goalies_cached(_v56_teams,SEASON)
    _gk_sort=st.radio('Compare by',list(gk.SORTS),horizontal=True,key='v54_gk_sort')
    _slate_summary=gk.sort_summary(gk.team_summary(_slate_goalies,_v56_teams),_gk_sort)
    _v56_h2h=v56_h2h_cached(tuple((g['away'],g['home']) for g in _mc_games),np_day,SEASON)
    _v56_cov=h2h.coverage_label(SEASON,games=sum(d['games'] for d in _v56_h2h.values()))
    _v56_sort=st.toggle('Show H2H-flagged games first',value=False,key='v56_mc_sort_flag')
    _v56_views=[]
    for _g in _mc_games:
        _r=_v56_by_key.get(_g['key'])
        _view=mcg.game_view(_g,_r['result'],_r['game'],(_v5_st or {}).get(_g['key'],{}),_slate_goalies,
            _v56_h2h.get((_g['away'],_g['home'])),priors=_v56_priors,situ=_v56_situ,eligible=_mc_eligible) if _r is not None else None
        if _view is not None:
            _res=_r['result']
            _view['highlight_unavailable']=bool(_res.get('feed_warning') or (
                _res.get('candidates_active') is False and _res.get('phase') not in ('final','shootout')))
        _v56_views.append((_g,_view or {'flags': [], 'phase': _g.get('status')}))
    # Slate vulnerability overview: same cached goalie and model inputs as the detailed cards.
    with safe_section('Defensive vulnerability overview'):
        import vulnerability_board as _vb
        import vulnerability_advanced as _va
        @st.cache_data(ttl=1800,show_spinner=False,max_entries=4)
        def _mc_advanced_cached(teams,day,season):
            return _va.load(teams,day,season)
        _mc_advanced=_mc_advanced_cached(_v56_teams,np_day,SEASON)
        st.markdown(ui.section('Defensive Vulnerability','Every defending team · top three opposing anytime-goal threats','🎯','odds'),unsafe_allow_html=True)
        st.markdown(_vb.render(_v56_views,_slate_summary,_slate_goalies,_v56_by_key,
            _v56_priors,_v56_situ,_mc_pp_index,format_game_time,eligible=_mc_eligible,advanced=_mc_advanced),unsafe_allow_html=True)
        if _mc_advanced.get('error'):
            st.warning(_mc_advanced['error']+'; advanced fields remain N/A.')
        st.caption('Recent metrics: MoneyPuck.com unblocked shot data, NHL completed regular-season schedule, up to 12 games before slate, empty-net attempts excluded. Zone tags compare opponent attempts allowed in a shooter’s primary tracked zone with the covered slate average (minimum 20 player attempts, six games, four teams; favorable ≥1.15× and ≥35% of player attempts). Grades: A+ ≥40%, A ≥30%, B ≥20%, C ≥10%, D below 10%. Grades and zone tags are descriptive; they do not modify the model. Vulnerability tier remains slate-relative season GAA.')
    with safe_section('Team profile and shot zones'):
        import dashboard_recreation as _dash_matchup
        _dash_matchup.render_profiles(_mc_games,globals().get('_mc_advanced',{}))
    with safe_section('Open ice producer screen'):
        import dashboard_recreation as _dash_matchup
        _dash_point_ranked = list((np_snapshot or {}).get('rankings') or [])
        _dash_point_current = st.session_state.get('signals_ranked')
        if st.session_state.get('signals_day') == np_day and isinstance(_dash_point_current,pd.DataFrame) and not _dash_point_current.empty:
            _dash_point_ranked = _dash_point_current.to_dict('records')
        _dash_final_pairs = {(t,o) for x in _v56_results if x['result'].get('phase')=='final'
                             for t,o in ((x['slate']['away'],x['slate']['home']),(x['slate']['home'],x['slate']['away']))}
        _dash_matchup.render_producers(_dash_point_ranked,_mc_games,np_day,SEASON,globals().get('_mc_advanced',{}),
                                        eligible=_mc_eligible,final_games=_dash_final_pairs)
    st.markdown('<div class="np-gk-legend"><span>Leaky Opportunity = top third by the selected team metric · Stingy = bottom third</span></div>',unsafe_allow_html=True)
    _mc_scores=lstate.tile_scores(_v56_results)
    for _g,_v in mcg.sort_games(_v56_views,_v56_sort):
        _teams=(_g['away'],_g['home'])
        _d=_v56_h2h.get(_teams) or {}
        _pick=_mc_ui.game_top_threat(_v)
        if _pick and _mc_pair_counts[_teams] == 1:
            _opponent=_teams[1] if _pick['team'] == _teams[0] else _teams[0]
            _facing=_v.get('goalies',{}).get(_opponent) or {}
            _mc_numbers_top[_teams]={**_pick,'game_key':_g['key'],'opponent':_opponent,'basis':_v.get('basis'),
                'goalie_name':_facing.get('name'), 'goalie_status':_facing.get('status')}
        _detail={}
        for _t,_goalie in _v.get('goalies',{}).items():
            if _goalie:
                _detail[_t]=_mc_ui.threats(_goalie,_t,_v['threats'][_t],SEASON,
                    h2h.coverage_label(SEASON,games=_d.get('games',0)),_v59_pmark(_goalie),_mc_meta,_mc_pp_index,_g)
        _pair_summary=_slate_summary.set_index('Team').loc[list(_teams)].reset_index()
        _pair_grid=_mc_goalie_grid(_pair_summary,_slate_goalies,_detail,ranked=False)
        _score=_mc_scores.get(_g['key'])
        if _score:
            _score_status=_score.get('label') or ('Final' if _score.get('phase') == 'final' else 'Live')
            _banner=f'{_teams[0]} {_score["away"]} – {_score["home"]} {_teams[1]} · {_score_status}'
        else:
            _banner=format_game_time(_g['start'])
        st.markdown(_mc_ui.game_card(_g,_banner,vn.label(_g.get('venue')),
            _v,_pair_grid,_mc_meta,_mc_pp_index),unsafe_allow_html=True)
        if _g['key'] != _sel_key:
            st.button(f"Open {_teams[0]} at {_teams[1]} matchup details",
                key=f'v54_mc_open_game_{_g["key"]}', on_click=_mc_open, args=(_g['key'],))
        if _v.get('reverse'):
            _gl=f'{_teams[0]} @ {_teams[1]}'
            with st.expander(f'Reverse view and H2H · {_gl}'):
                v5.html_block(st,v56.h2h_flag(_v['flags'],_gl)+v56.reverse_view(_v['reverse'],SEASON))
    st.caption(f'Goalies vs tonight’s threats · matchup H2H coverage: {_v56_cov}. '
               'Team totals are season-to-date from NHL club stats; GAA is goals allowed per 60 minutes. '
               'The goalie shown is the goalie in net, the reported starter, or the season starts leader (labelled). '
               'Open matchup details for all-club goalie history when available.')
    if _slate_goalie_errors:
        with st.expander(f'{len(_slate_goalie_errors)} goalie requests failed'):
            st.write(_slate_goalie_errors)
    if st.checkbox('Show season totals for off-slate NHL teams',value=False,key='v54_gk_all'):
        _other_teams=tuple(sorted(set(mc.TEAM_NAMES)-set(_v56_teams)))
        if _other_teams:
            _other_rows,_other_errors=goalies_cached(_other_teams,SEASON)
            st.markdown(_mc_goalie_grid(gk.sort_summary(gk.team_summary(_other_rows,_other_teams),_gk_sort),_other_rows,{}),
                unsafe_allow_html=True)
            if _other_errors:
                with st.expander(f'{len(_other_errors)} off-slate goalie requests failed'):
                    st.write(_other_errors)

else:
    st.info('No NHL games are scheduled for this date. Pick another date on Home.')

if _sel_key and _game is None:
    st.warning('That matchup is not on the selected slate. Choose another game.')
    st.button('← Back to overview', key='v54_mc_back_missing', on_click=_mc_back)
elif _game is not None:
    st.button('← Back to overview', key='v54_mc_back', on_click=_mc_back)
    v5.html_block(st,v5.versus_bar(_game,datetime.now(timezone.utc)))  # V5.5 versus hero (live countdown from the real start time)
    st.markdown(ui.section('Player targets by matchup','Both rosters · ranked by Form % · badges show which signals agree','🎯','team'),unsafe_allow_html=True)
    _gk_rows = [r for r in _slate_goalies if r['Team'] in (_game['away'],_game['home'])]
    _gk_err = []  # slate-level fetch warnings already shown above
    _st_map,_st_err,_st_at = starters_cached(np_day, ((_game['key'],_game['game_id'],_game['away'],_game['home'],_game['status']),))
    _starters = _st_map.get(_game['key'], {})
    try:
        _mc_ranked = assign_statistical_ranks(np_ranked.copy()) if np_ready else None
    except (ValueError, KeyError, TypeError):
        _mc_ranked = None
    _pick_ids = [p.get('Player ID') for p in _mc_picks.values() if p]
    # V6.1: Odds badges use the same filtered prices as Home (Yes side of anytime goal, no line, this slate, unstarted games,
    # names matched within the game's two teams). Odds tab / exports keep the full shared comparison.
    try:
        _mc_disc=hpg.scope(_np_shared_quotes,np_games,np_day,datetime.now(timezone.utc))[1]
    except Exception:   # never break the tab: no filtered prices = no Odds badges
        _mc_disc=pd.DataFrame()
    _targets = mc.matchup_targets(_home_targets, _game, _mc_ranked, _mc_disc, _trk_badges, _pick_ids, eligible=_mc_eligible)
    _weak = mc.weaker_goalie_side(_gk_rows, _game)
    _order = [_weak] + [t for t in (_game['away'], _game['home']) if t != _weak] if _weak else [_game['away'], _game['home']]
    _target_panels, _mc_extra, _mc_threat_html = [], {}, {}
    for _team in _order:
        _opp = _game['home'] if _team == _game['away'] else _game['away']
        _target_head = ui.team_head(_team, mc.TEAM_NAMES.get(_team, _team), f'Shooters facing {_opp} goaltending')
        if _team == _weak:
            _target_head += '<span class="np-mc-side">▲ FACES THE LEAKIER GOALIE (BY GAA)</span>'
        _s = _starters.get(_opp)
        _known = bool(_s and _s.get('status') in ('confirmed','probable'))
        _mc_extra[_opp] = (ui.goalie_spotlight(_opp, pgk.match_stats(_s, _gk_rows), 'starter', _s, _s.get('fetched_at')) if _known else '')
        _mc_extra[_opp] += ui.goalie_spotlight(_opp, mc.leakiest_goalie(_gk_rows, _opp), 'leaky', starter_known=_known)
        _list = _targets.get(_team, [])
        _cards = ''.join(_mc_ui.target_card(i, p, _team, SEASON, _mc_meta, _mc_pp_index, _game) for i,p in enumerate(_list,1))
        if not _cards:
            _cards = '<p>Player targets appear once this slate’s rankings load.</p>' if not np_ready else '<p>No ranked players for this team.</p>'
        _target_panels.append('<section class="mc-target-side">'+_target_head+_cards+'</section>')
    st.markdown('<div class="mc-target-grid">'+''.join(_target_panels)+'</div>',unsafe_allow_html=True)
    # V5.6: Live Next Goal panel + this game's goalie threats / reverse view / H2H flags.
    _v56_r=_v56_by_key.get(_game['key'])
    if _v56_r is not None:
        v5.html_block(st,v56.nextgoal_panel(dict(_v56_r['result'],players=[p for p in _v56_r['result'].get('players',[]) if _mc_eligible(p)]),SEASON,_v56_r['label'],v56_updated(_game['game_id']),note=_v56_r['note']+' Arrows: '+_v56_r['result'].get('rank_basis','')+'.',title='Live Next Goal',venue=_game.get('venue'),scored=sctn.active(st.session_state,np_day)))
        _v56_h=_v56_h2h.get((_game['away'],_game['home'])) or {}
        _v56_gv=lambda _h:mcg.game_view(_game,_v56_r['result'],_v56_r['game'],_starters,_gk_rows,_h,priors=_v56_priors,situ=_v56_situ,eligible=_mc_eligible)
        _v56_v=_v56_gv(_v56_h)
        _v56_c=h2h.coverage_label(SEASON,games=_v56_h.get('games',0))
        # V6.9: each goalie's all-club play-by-play (same cached load as the position chip) replaces the old
        # "meetings of these two clubs only" shooter-vs-goalie numbers, so a traded shooter's history counts.
        _v69_on=np_flags.show_goalie_board(st.secrets)
        _v69_d={}
        if _v69_on:
            with st.spinner('Reading each goalie’s play-by-play (first load of a goalie takes a moment)…'):
                for _t in (_game['away'],_game['home']):
                    _v69_g=_v56_v['goalies'].get(_t) or {}
                    try:
                        _v69_d[_t]=v59_goalie_pos_cached(int(_v69_g['id']),np_day,SEASON) if str(_v69_g.get('id') or '').isdigit() else None
                    except Exception:   # the leaderboard must never break the tab
                        _v69_d[_t]=None
            _v56_h=gboard.merge_pairs(_v56_h,list(_v69_d.values()))
            _v56_v=_v56_gv(_v56_h)
            _v56_c=gboard.coverage_label(_v56_c,list(_v69_d.values()))
        for _t, _goalie in _v56_v['goalies'].items():
            if _goalie:
                _mc_threat_html[_t]=_mc_ui.threats(_goalie,_t,_v56_v['threats'][_t],SEASON,_v56_c,_v59_pmark(_goalie),_mc_meta,_mc_pp_index,_game)
    st.markdown(ui.section('Goalies: Goals Allowed & Opposing Threats',
        'Team season totals · expand for the starter, season breakdown and opposing shooters','🧤','warn'),unsafe_allow_html=True)
    st.markdown(_mc_goalie_grid(gk.team_summary(_gk_rows,(_game['away'],_game['home'])),_gk_rows,_mc_threat_html,_mc_extra,ranked=False),unsafe_allow_html=True)
    if _v56_r is not None:
        with st.expander('Reverse view and H2H · each shooter’s hardest goalie'):
            v5.html_block(st,v56.h2h_flag(_v56_v['flags'],f'{_game["away"]} @ {_game["home"]}')
                          +v56.reverse_view(_v56_v['reverse'],SEASON))
        if _v69_on:
            st.markdown(ui.section('Who scores most on him','Top shooters against each goalie · every club he has faced · this season and last','🎯','warn'),unsafe_allow_html=True)
            _v69_lbl=st.radio('Rank by',list(gboard.MODES),horizontal=True,key=f'v69_gb_by_{_game["key"]}')
            _v69_by=gboard.MODES.get(_v69_lbl,'goals')
            v5.html_block(st,'<div class="gtgrid gbgrid">'+''.join(gboard.card(_v56_v['goalies'][_t],_t,_v69_d.get(_t),by=_v69_by) for _t in (_game['away'],_game['home']) if _v56_v['goalies'].get(_t))+'</div>')
            st.caption(gboard.caption(list(_v69_d.values()),_v69_by))
    st.caption('Starter status comes only from the feeds (NHL boxscore starter flag once a game begins; ESPN probables pregame), cached 5 min. '
               'The leakiest-goalie card is team season stats and is never labelled the starter. Badges: Stats = top-20 Form; Numbers = ≥2 symbolic matches; '
               'Overlap = both; Odds = pre-game price gap on the Yes side of anytime goal for this game (none shown once the game starts or without 2+ books). '
               +hpg.matchup_odds_note(_np_shared_quotes,_mc_disc,_game)+' None is a scoring probability.')
    if _gk_err or _st_err:
        with st.expander('Data warnings'):
            st.write(list(_gk_err) + list(_st_err))
st.markdown(ui.footer("NULL’S PLAYBOOK · MATCHUP CENTER"),unsafe_allow_html=True)
