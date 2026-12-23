"""Null's Playbook V5.9 · Prediction Models tab. Executed by tabs.run_tab() inside the app's namespace.

The Model, NP and Books top-10 tables sit alongside the per-game Numbers + Odds overlay.
The overlay reads the Numbers board and current odds already loaded by the app, and never feeds scoring or rankings.
Historical logs and the other models remain independent."""
import prediction_models_v59 as pmv
import firstgoal_v60 as fgv
import numbers_odds_targets as _npo
import pp_lineups as _pm_pp
import scoring_drought_watch as _sdw
import twogoal_v74 as tgw   # V7.4: Two-Goal Watch (heuristic, display only)


@st.cache_data(ttl=600, show_spinner=False, max_entries=4)
def _pm_logs(sig):
    """Blend records + accuracy entries + books records (sig = file names + mtimes, so a new freeze shows at once)."""
    import books_picks_v59 as _bp
    return pmv.load_all(), _pm_acc_all(), _bp.load_all()


def _pm_acc_all():
    import accuracy_v58 as _acc
    return [_acc.attach_np(e, lambda d: _acc._load_snap(d, _acc.SNAP_DIR)) for e in _acc.load_all()]


def _pm_sig():
    out = []
    import books_picks_v59 as _bp
    for d in (pmv.ROOT, pmv.acc.LOG_DIR, _bp.ROOT):
        try:
            out += [(p.name, p.stat().st_mtime_ns) for p in sorted(pmv.Path(d).glob('????-??-??.json'))]
        except OSError:
            pass
    return tuple(out)


@st.cache_data(ttl=600, show_spinner=False, max_entries=8)
def _pm_card(yday, sig):
    """The Model accuracy card (moved here from Home in V5.9; accuracy_v58.home_html unchanged apart from the top-10
    list). Keyed on Eastern 'yesterday' (so the midnight rollover still switches the night) + the log signature."""
    return pmv.acc.home_html()


@st.cache_data(ttl=6 * 3600, show_spinner=False, max_entries=8)
def _tg_logs(day, season, pids):
    """V7.4: current-season game logs for the Two-Goal Watch pool (NHL api-web, disk-cached per slate day). Never raises."""
    import requests as _rq
    return tgw.game_logs(pids, season, day, _rq.get)


@st.cache_data(ttl=6 * 3600, show_spinner=False, max_entries=4)
def _tg_skaters(day, season):
    """V7.4: full PP / season skater report (paginated NHL stats API, ~18 requests). Never raises."""
    return tgw.fetch_skaters(day, season)


def _tg_ctx(day, games):
    """The situational context (PP report + listed starters) the Live tab already built, else the app's own caches."""
    _situ = globals().get('_v56_situ')
    if _situ is not None and getattr(_situ, 'ctx', None):
        return _situ.ctx
    _sg = mc.slate_games(games)
    _st = starters_cached(day, tuple((g['key'], g['game_id'], g['away'], g['home'], g['status']) for g in _sg))[0] if _sg else {}
    return sit.with_starters(situ_cached(day, SEASON, np_flags.model_parts(st.secrets), xg_cutoff(day, games)), _st)


def _tg_inputs(day, rows, games):
    if not rows:
        return {}, (), {}, []
    ctx = tgw.with_skaters(_tg_ctx(day, games), _tg_skaters(day, SEASON)[0])
    pool = tuple(tgw.pool(rows, ctx))
    logs, errors = _tg_logs(day, SEASON, pool)
    return ctx, pool, logs, errors


def _tg_render(day, rows, ctx, pool, logs, errors):
    if not rows:
        return tgw.section_html([], 'No rankings loaded for tonight yet.')
    _gl = lambda _gid: v59_goalie_pos_cached(_gid, day, SEASON)
    _out = tgw.build(rows, ctx, logs, _gl, pool_ids=pool)
    return tgw.section_html(_out, (f'{len(errors)} game log(s) unavailable.' if errors else ''))


st.markdown(v5.tab_head('NULL’S PLAYBOOK · PREDICTION MODELS', 'Prediction Models',
    'Three top-10 scoring lists, plus Numbers targets and sportsbook prices by game',
    chips=[('Model · NP · Books', 'team'), ('Numbers + Odds', 'odds'), ('Scored by player ID', 'warn')], tone='neon'),
    unsafe_allow_html=True)
try:
    _pm_recs, _pm_accs, _pm_books = _pm_logs(_pm_sig())
    _pm_ns = pmv.nights(_pm_recs, _pm_accs, np_day, books_recs=_pm_books)
    _pm_rank_df = st.session_state.get('signals_ranked')
    _pm_rows = (_pm_rank_df.to_dict('records') if isinstance(_pm_rank_df, pd.DataFrame) and st.session_state.get('signals_day') == np_day
                else ((np_snapshot or {}).get('rankings') or []))
    _pm_games = (np_snapshot or {}).get('games') or []
    _pm_entry = next((e for e in _pm_accs if e.get('day') == np_day), None)
    _pm_cands = None
    if not (_pm_entry and _pm_entry.get('players')):
        try:
            _pm_cands = parlay.candidates(_v56_results, _v56_rows)
        except Exception:
            _pm_cands = []
    _pm_market = globals().get('_np_odds_scorers') or {}
    _pm_book_entry = next((r for r in _pm_books if r.get('day') == np_day), None)
    _pm_entry_live = injf.filter_accuracy_entry(_pm_entry, _np_injured)
    _pm_book_live = injf.filter_books_entry(_pm_book_entry, _np_injured)
    _pm_t = pmv.tonight(np_day, _pm_rows, _pm_games, entry=_pm_entry_live, cands=_pm_cands,
                        books_rec=_pm_book_live, books_live=_pm_market, include_blend=False)
    import anytime_challenger as _pm_challenger
    _pm_experiment = _pm_challenger.forecast(_pm_entry, _pm_book_entry, _pm_accs, _pm_books)
    _pm_experiment = injf.filter_challenger_forecast(_pm_experiment, _np_injured)
    _pm_t['model'] = pmv.challenger_column(_pm_experiment, _pm_rows)
    for _pm_col in ('model', 'np', 'books', 'blend'):
        if isinstance(_pm_t.get(_pm_col), list):
            _pm_t[_pm_col] = injf.filter_records(_pm_t[_pm_col], _np_injured)
    _pm_overlay = _npo.section_html(_npo.build(globals().get('_nb_all'), globals().get('_games_num') or _pm_games,
                                              globals().get('_v56_results'), _pm_market), _pm_market.get('source'),
                                    pp=_pm_pp.load(np_day, _pm_games or globals().get('_games_num') or []))
    # V6.0: tonight's scorer record (scorers_tonight_v58), refreshed from the live play-by-play every run (25 s PBP cache,
    # 45 s watcher while a game is live) and never inside the 10-minute caches above; badges match by player ID.
    _pm_sc_rec = sctn.active(st.session_state, np_day)
    _pm_scored = [int(p) for p in ((_pm_sc_rec or {}).get('players') or {})]
    try:
        _pm_due_games = _pm_games or globals().get('_games_num') or []
        _tg_context, _tg_pool, _tg_data, _tg_errors = _tg_inputs(np_day, _pm_rows, _pm_due_games)
        _sdw_groups = _sdw.build(_pm_rows, _tg_data, _pm_due_games)
        _pm_drought = _sdw.compact_html(_sdw_groups, bool(_tg_data))
    except Exception:
        _tg_context, _tg_pool, _tg_data, _tg_errors = {}, (), {}, []
        _pm_drought = _sdw.compact_html([], False)
    st.markdown(v5.sec_head(f'Tonight’s scoring picks · {pmv.acc.short_day(np_day)}', ''),
                unsafe_allow_html=True)
    v5.html_block(getattr(st, '_st', st), pmv.compact_picks_html(_pm_t, _pm_scored, _pm_sc_rec, drought=_pm_drought))
    import first_goal_prediction as _fgp
    _fgp_games = _pm_games or globals().get('_games_num') or []
    v5.html_block(getattr(st, '_st', st), _fgp.section_html(np_day, injf.filter_first_goal_forecast(_fgp.load(np_day), _np_injured), _fgp.load_all(), games=_fgp_games))
    try:
        import mgm_333_history as _pm_mgm
        _pm_mgm_now = datetime.now(timezone.utc)
        _pm_mgm_games = globals().get('_games_num') or _pm_games
        _pm_mgm_ranked = globals().get('_nb_ranked')
        _pm_mgm_rows = (_pm_mgm_ranked.to_dict('records') if isinstance(_pm_mgm_ranked, pd.DataFrame)
                        and st.session_state.get('signals_day') == np_day else _pm_rows)
        _pm_mgm_board = globals().get('_obd_market')
        _pm_mgm_quotes = globals().get('_obd_quotes') if _pm_mgm_board in ('Anytime goal (Yes)', 'All player props', 'Everything') else globals().get('_np_shared_quotes')
        _pm_mgm_first = globals().get('_obd_quotes') if _pm_mgm_board == 'First goal scorer (Yes)' else None
        if _pm_mgm_first is None and globals().get('_np_source') in ('Automatic API', 'Combine both'):
            _pm_mgm_first = (globals().get('_np_firstgoal') or {}).get('frame')
        _pm_mgm_market, _pm_mgm_games = _pm_mgm.board_market(
            _pm_mgm_quotes, globals().get('_obd_games') or _pm_mgm_games, np_day,
            _pm_mgm_rows, _pm_mgm_now, _pm_mgm_first)
        try:
            _pm_mgm_countries, _pm_mgm_stories = _pm_mgm.cached_slate_context(np_day, _pm_mgm_market)
        except (ValueError, TypeError, KeyError, AttributeError):
            _pm_mgm_countries, _pm_mgm_stories = {}, ()
        try:
            _pm_mgm_numbers = (_pm_mgm.numbers_context(_pm_mgm_rows, _pm_mgm_games, np_day, globals().get('_num_daily') or ())
                               if _pm_mgm_market['rows'] else {})
        except (ValueError, TypeError, KeyError, AttributeError):
            _pm_mgm_numbers = {}
        _pm_mgm_profile = _pm_mgm.slate_profile(_pm_mgm_market, _pm_mgm_games, _pm_mgm_now,
                                               _pm_mgm_countries, _pm_mgm_stories, _pm_mgm_numbers,
                                               logs=_tg_data, ctx=_tg_context, include_started=True,
                                               pp=_pm_pp.load(np_day, _pm_mgm_games, now=_pm_mgm_now))
        v5.html_block(getattr(st, '_st', st), _pm_mgm.section_html(_pm_mgm_profile))
    except (ValueError, TypeError, KeyError, AttributeError):
        st.caption('The BetMGM +333 Slate Profile is unavailable for this slate.')
    v5.html_block(getattr(st, '_st', st), _pm_overlay)
    st.markdown(v5.sec_head('More ways to read the slate', ''), unsafe_allow_html=True)
    if np_flags.show_two_goal_watch(st.secrets):
        with st.expander('Two-Goal Watch'):
            try:
                v5.html_block(getattr(st, '_st', st), _tg_render(np_day, _pm_rows, _tg_context, _tg_pool, _tg_data, _tg_errors))
            except Exception:
                st.caption('Two-Goal Watch unavailable for this slate.')
    with st.expander('Sportsbook first-goal prices'):
        st.markdown(v5.sec_head('First goal · separate market board', 'Market-implied chances, not model projections'),
                    unsafe_allow_html=True)
        _fg_recs = fgv.load_all()
        _fg_record = next((r for r in _fg_recs if r.get('day') == np_day), None)
        _fg_src, _fg_rows = fgv.tonight_board(np_day, _fg_record, globals().get('_np_firstgoal'))
        _fg_rows = injf.filter_records(_fg_rows, _np_injured)
        _fg_firsts = fgv.settled_firsts(globals().get('_v56_pbp'), _fg_record, demo=bool((_pm_sc_rec or {}).get('demo')))
        v5.html_block(getattr(st, '_st', st), fgv.section_html(_fg_src, _fg_rows, _fg_recs, _fg_firsts,
                                                             globals().get('_np_firstgoal_error') or ''))
    with st.expander('Null Adaptive Engine · research only'):
        try:
            import null_adaptive_v90 as _adaptive
            _ar = _adaptive.load_report()
            if not _ar or not _ar.get('adaptive'):
                st.caption('Not enough verified settled pregame slates for adaptive evaluation yet.')
            else:
                st.caption(f"{_ar['status'].capitalize()} · {_ar['evaluated_slates']} walk-forward slates · "
                           f"{_ar['excluded_slates']} archive slates excluded. Production predictions unchanged.")
                st.dataframe(pd.DataFrame([
                    {'Model': _label, 'Brier': round(_m['brier'], 5),
                     'Log loss': round(_m['log_loss'], 5),
                     'Top 10 hits': f"{_m['hits']}/{_m['slots']}",
                     'Mean probability': f"{_m['mean_p']:.1%}"}
                    for _label, _m in [('Frozen model', _ar['base']),
                                      ('Calibration only', _ar['calibrated']),
                                      ('Probability-band calibration', _ar.get('band_calibrated')),
                                      ('Adaptive', _ar['adaptive'])] if _m
                ]), hide_index=True, use_container_width=True)
                st.caption(f"Observed scoring frequency: {_ar['adaptive']['observed']:.1%}. "
                           "Lower Brier and log loss are better. " + _ar['note'])
                st.dataframe(pd.DataFrame([
                    {'Week as of': _w['as_of'], 'Training through': _w['through'],
                     'Training slates': _w['n_slates'], **{_k: round(_v, 4)
                     for _k, _v in _w['weights'].items()}}
                    for _w in _ar['weekly']
                ]), hide_index=True, use_container_width=True)
                st.caption('Coefficients are research weights, not percentages or causal feature importance.')
                if _ar.get('feature_study'):
                    st.markdown('**Verified pregame feature experiments**')
                    st.dataframe(pd.DataFrame([
                        {'Feature': _k.replace('_', ' '), 'Covered rows': _v['covered_rows'],
                         'Test slates': _v['test_slates'],
                         'Log loss change': round(_v['candidate']['log_loss'] - _v['baseline']['log_loss'], 5)
                             if _v['candidate'] else None,
                         'Status': 'Evaluation only' if _v['candidate'] else 'Collecting evidence'}
                        for _k, _v in _ar['feature_study'].items()
                    ]), hide_index=True, use_container_width=True)
                    st.caption('Each feature is tested on identical covered players, against a calibrated baseline; '
                               'no automatically applied weights. Missing values are not estimated. '
                               'Power-play labels are projections, not confirmed lineups. Shooting-zone data: MoneyPuck.com.')

        except Exception:
            st.caption('Adaptive research report unavailable; existing predictions unaffected.')
    with st.expander('Null Elite 3 + Opportunity Spike · research only'):
        try:
            import elite_three_v94 as _elite
            _er = _elite.read(np_day)
            _es = _elite.load(_elite.ROOT / 'elite_three' / 'summary.json')
            st.caption('Frozen pregame research, not a change to production rankings. '
                       'Power-play roles are projections; missing features are not estimated.')
            if _er and getattr(_np_injured, 'verified', False):
                for _label, _rows in [('Elite 3', _er['elite']),
                                      ('Opportunity Spike', _er['variants']['spike']['candidate']),
                                      ('Opportunity Spike + PP', _er['variants']['spike_pp']['candidate'])]:
                    st.markdown(f'**{_label}**')
                    _visible = [dict(Player=r[1], Team=r[2], Probability=f'{r[3]:.1%}')
                                for r in _rows if not _np_injured.is_injured(r[1], r[2])]
                    if _visible:
                        st.dataframe(pd.DataFrame(_visible), hide_index=True, use_container_width=True)
                    if len(_visible) < 3:
                        st.caption('Collecting evidence or a verified injured player was excluded; frozen archive unchanged.')
            else:
                st.caption('No verified pregame research forecast or current verified injury feed available.')
            if _es:
                st.caption(f"Settled research slates: {_es['settled_slates']}. Candidate and baseline use identical covered pools.")
                st.dataframe(pd.DataFrame([
                    {'Model': 'Elite 3', 'Hits': f"{_es['elite']['hits']}/{_es['elite']['slots']}", 'Baseline': 'Original rank'},
                    *[{'Model': _k.replace('_', ' '),
                       'Hits': f"{_v['candidate']['hits']}/{_v['candidate']['slots']}",
                       'Baseline': f"{_v['baseline']['hits']}/{_v['baseline']['slots']}"}
                      for _k, _v in _es['variants'].items()]
                ]), hide_index=True, use_container_width=True)
        except Exception:
            st.caption('Elite research unavailable; production rankings unaffected.')
    with st.expander('Null Market Convergence · research only'):
        try:
            import market_convergence_v95 as _mc
            import elite_three_v94 as _mr
            _mcf = _mr.load(_mc.ROOT / 'market_convergence' / (np_day + '.json'))
            _mcs = _mr.load(_mc.ROOT / 'market_convergence' / 'summary.json')
            st.caption('Independent timestamped sportsbook quotes, at least three sources. '
                       'Research scores are not calibrated probabilities; no automatic promotion.')
            if (_mcf and _mcf.get('hash') == _mr.digest(_mcf)
                    and getattr(_np_injured, 'verified', False)):
                _mcr = [{'Player': r[1], 'Team': r[2], 'Research score': round(r[3], 3)}
                        for r in _mcf['top']['blend'] if not _np_injured.is_injured(r[1],r[2])]
                if _mcr:
                    st.dataframe(pd.DataFrame(_mcr), hide_index=True, use_container_width=True)
            else:
                st.caption('Waiting for verified pregame market and injury evidence.')
            if _mcs:
                st.caption(f"Settled research slates: {_mcs['settled']}")
                st.dataframe(pd.DataFrame([
                    {'Method': k.replace('_',' '), 'Hits': f"{v['hits']}/{v['slots']}"}
                    for k,v in _mcs['top10'].items()
                ]), hide_index=True, use_container_width=True)
        except Exception:
            st.caption('Market research unavailable; existing predictions unaffected.')
    with st.expander('Model history'):
        v5.html_block(st, pmv.summary_html(_pm_ns, systems=_npo.VISIBLE_SYSTEMS))
        st.markdown(v5.sec_head('Model accuracy · detailed record', ''), unsafe_allow_html=True)
        v5.html_block(st, _pm_card(pmv.acc.eastern_yesterday().isoformat(), _pm_sig()))
        st.markdown(v5.sec_head('Night by night', f'Top-10 hits for each system over the last {pmv.TREND_N} nights'),
                    unsafe_allow_html=True)
        _pm_skip = pmv.skipped_days(_pm_ns, np_day)
        v5.html_block(st, pmv.CSS + '<section class="pms" aria-label="Night by night">'
                      + (pmv.nights_table(_pm_ns, systems=_npo.VISIBLE_SYSTEMS) or '<p>No scored night yet.</p>')
                      + (f'<p class="pmf">{len(_pm_skip)} nights had no clean pregame snapshot.</p>' if _pm_skip else '')
                      + '<p class="pmf">Saved = frozen pregame entry. Rebuilt = recomputed from a pregame snapshot. '
                        'Books only includes nights frozen pregame by the workflow.</p></section>')

except Exception as _pm_exc:  # never break the app
    st.markdown(v5.empty_state('Prediction models unavailable', f'{type(_pm_exc).__name__}: the frozen logs could not be read.'),
                unsafe_allow_html=True)

