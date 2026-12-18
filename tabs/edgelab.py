"""Null's Playbook V6.2 · EdgeLab tab = Anytime goal · tonight's patterns (scorer_patterns_v62), historical scoring by odds range, and the Paper Log.

The former EdgeLab view (model p vs mapped anytime-goal quotes, price-feed status, edge table) is no longer rendered here.
Its shared modules stay because other pages use them: edgelab_prices_v60 (Home price-gap leader, Odds board) and
edgelab_v58 / edgelab_v55 (price helpers, Edge Flags). Executed by tabs.run_tab() inside the app's namespace."""
import scorer_patterns_v62 as _ag
import accuracy_v58 as _ag_acc
import odds_range_history as _orh

st.markdown(v5.tab_head('NULL’S PLAYBOOK · EDGELAB', 'Anytime goal · scoring patterns',
    'Past scoring results by odds range, the Paper Log, and tonight’s model estimates',
    chips=[('Scoring history', 'odds'), ('Pregame odds', 'team')], tone='odds'),
    unsafe_allow_html=True)


@st.cache_data(ttl=3 * 3600, show_spinner=False, max_entries=2)
def _ag_patterns(day, sig):
    """Recent-games joint fit; sig = window file names + mtimes, so a newly scored night re-fits at once (small result)."""
    return _ag.build_patterns(day)


# EV scanner: reads the existing cached odds feed, today's paper snapshot and frozen model.
# No extra requests, training, or per-game scans; only the fixed historical adjustment and thresholds.
_ev_saved_paper = None
try:
    import ev_intelligence_v76 as _ev76
    import paper_log_v63 as _evpaper
    _ev_saved_paper = _evpaper.load(str(np_day))
    import ev_lock_v82 as _evlock
    _ev_cards = _evlock.apply_locks((np_snapshot or {}).get('games') or globals().get('_games_num') or [],
                                  globals().get('_np_odds_scorers') or {},
                                  injf.filter_paper_log(_ev_saved_paper, _np_injured),
                                  injf.filter_accuracy_entry(_ag_acc.load_entry(str(np_day)), _np_injured),
                                  datetime.now(timezone.utc), str(np_day))
    v5.html_block(getattr(st, '_st', st), _ev76.section_html(_ev_cards))
except Exception as _ev_exc:
    st.caption(f'EV Intelligence is unavailable ({type(_ev_exc).__name__}). Other EdgeLab sections are unaffected.')

# Read only one bounded research report. The scheduled job owns training; no live settings are changed.
with st.expander('Daily EV calibration · research only'):
    try:
        import ev_calibration_v77 as _evcal
        _ev_report = _evcal.read_report()
        st.caption('Live probability adjustment stays fixed at 14%. This report tests alternative one-sided adjustments on saved results only; nothing is promoted automatically.')
        if _ev_report:
            _ev_status = {'insufficient_data': 'Insufficient clean data', 'not_supported': 'No improvement on holdout',
                          'supported_research_only': 'Research candidate passed validation'}
            st.markdown(f"**{_ev_status.get(_ev_report['status'], 'Research only')}** · evaluated {_ev_report['as_of']}")
            st.caption(f"{_ev_report['source_slates']} stored slates · train {_ev_report['training_start']} to {_ev_report['training_end']} · "
                       f"holdout {_ev_report['holdout_start']} to {_ev_report['holdout_end']}. "
                       "A later seven-day holdout is not used to fit the candidate.")
            _ev_research_rows = []
            for _p in _ev_report['profiles']:
                _b = _p.get('baseline_metrics') or {}
                _c = _p.get('candidate_metrics') or {}
                _last = (_ev_report.get('last_supported') or {}).get(_p['book']) or {}
                _ev_research_rows.append({'Book': _p['book'], 'Training': _p['train']['n'], 'Holdout': _p['holdout']['n'],
                    'Candidate haircut': f"{1-_p['candidate_factor']:.1%}" if _p['candidate_factor'] is not None else 'N/A',
                    'Fixed Brier': f"{_b['brier']:.4f}" if 'brier' in _b else 'N/A',
                    'Candidate Brier': f"{_c['brier']:.4f}" if 'brier' in _c else 'N/A',
                    'Fixed log loss': f"{_b['log_loss']:.4f}" if 'log_loss' in _b else 'N/A',
                    'Candidate log loss': f"{_c['log_loss']:.4f}" if 'log_loss' in _c else 'N/A',
                    'Status': _ev_status.get(_p['status'], 'Research only'),
                    'Last supported': f"{1-_last['factor']:.1%} ({_last['as_of']})" if _last else 'N/A'})
            if _ev_research_rows:
                st.dataframe(pd.DataFrame(_ev_research_rows), hide_index=True, use_container_width=True)
            else:
                st.caption('No eligible one-sided quotes yet.')
            _ev_excl = _ev_report['exclusions']
            st.caption(f"{_ev_excl.get('stale_or_unverified', 0)} stale or unverified quotes excluded. "
                       "Per book: at least 200 training and 100 holdout observations, across at least 5 and 3 slates respectively. "
                       "Both Brier score and log loss must improve on the fixed baseline; lower is better. "
                       "This tests market probability calibration, not betting profitability or the underlying goal model.")
        else:
            st.caption('Waiting for the first daily research report.')
    except Exception:
        st.caption('Research report unavailable. The live 14% baseline is unchanged.')


# Odds-only baseline for upcoming games. Book agreement is descriptive; it never adds to the estimate.
with st.container(border=True):
    st.subheader('Most likely to score · pregame odds')
    _orl_market = globals().get('_np_odds_scorers') or {}
    _orl_games = (np_snapshot or {}).get('games') or globals().get('_games_num') or []
    _orl_now = datetime.now(timezone.utc)
    try:
        import ev_intelligence_v76 as _ev76
        _orl_injuries, _orl_injury_ok = _ev76.injury_report(_ev_saved_paper, _orl_now)
        _orl_market = _ev76.filter_market(_orl_market, _ev_saved_paper, _orl_now)
    except Exception:
        _orl_injury_ok, _orl_injuries = False, None
    _orl_top = _orh.market_outlook(_orl_market, _orl_games, _orl_now)
    if _orl_top:
        st.dataframe(pd.DataFrame(_orl_top), hide_index=True, use_container_width=True)
        st.caption('Estimated chance of at least one goal from available sportsbook prices. '
                   'One-book rows are labeled. Price agreement is shown for context, not a scoring boost.')
    else:
        st.caption('No matched sportsbook prices for upcoming games on this slate.')
    if not _orl_injury_ok:
        st.caption('Injury update pending · last verified exclusions retained.' if _orl_injuries is not None else
                   'Injury update pending · no verified report yet; check player availability.')
# The historical table is the default view. Keep the separate engine available on demand.
try:
    with st.container(border=True):
        st.subheader('Scoring by Odds Range')
        _orh_stats = _orh.summarize(np_day)
        if _orh_stats['n']:
            st.table(pd.DataFrame(_orh_stats['rows']).set_index('Odds range'))
            _orh_book_label = ', '.join(_orh_stats['books'])
            st.caption(f"{_orh_stats['n']} priced player-games · {_orh_stats['games']} logged games · "
                       f"{len(_orh_stats['dates'])} slates ({_orh_stats['multibook_slates']} with individual multi-book quotes) · {_orh_book_label}. "
                       "Uses the last saved pregame price (best saved price if more than one book). "
                       "Settled Paper Logs from up to 30 days before the selected slate. "
                       "Past hit rates only; these do not change scoring predictions.")
        else:
            st.caption('No settled pregame prices in the 30 days before this slate.')
except (KeyError, TypeError, ValueError):
    st.caption('Scoring by Odds Range is unavailable for this slate.')
with st.expander('BetMGM +333 tracker'):
    import mgm_333_history as _m333
    st.markdown('**Historical results · previous 30 days**')
    _m333_stats = _m333.summarize(np_day)
    if _m333_stats['days']:
        _m333_rows = []
        for _m333_label, _m333_group in [('Exact +333', 'exact'), ('+300 to +365, excluding +333', 'nearby')]:
            _m333_hits, _m333_n = _m333_stats['counts'][_m333_group]
            _m333_rows.append({'BetMGM anytime-goal price': _m333_label,
                               'Scored / played': f'{_m333_hits} / {_m333_n}',
                               'Scored %': f'{_m333_hits / _m333_n:.0%}' if _m333_n else '—'})
        st.table(pd.DataFrame(_m333_rows).set_index('BetMGM anytime-goal price'))
    else:
        st.caption('No settled pregame BetMGM quotes were saved in the 30 days before this slate. '
                   'DraftKings-only logs do not count as BetMGM coverage.')
    st.caption('Historical comparison uses the last saved pregame quotes and official results. '
               'Missing quotes and players who did not play are excluded. Does not change projections.')
    if _m333_stats['selected_players']:
        st.markdown('**Selected slate · settled +333 players**')
        st.write(', '.join(_m333_stats['selected_players']))
        for _m333_title, _m333_items in [('Positions', 'positions'), ('Matchups', 'matchups')]:
            if _m333_stats[_m333_items]:
                st.caption(f"{_m333_title}: " + ', '.join(
                    f"{label} ({n})" for label, n in sorted(_m333_stats[_m333_items].items())))
    else:
        st.caption('No settled +333 entries for the selected slate yet. Open the Odds tab for current quotes.')

# V6.3 paper log (t251u): read-only view of snapshots/paper/<day>.json written by the slate workflow. Separate from the
# engine list above (nothing here changes it); no stakes, no bet placement, no numerology.
import paper_log_v63 as _ag_pl


@st.cache_data(ttl=300, show_spinner=False, max_entries=4)
def _ag_paper(day, mtime):
    rec = _ag_pl.load(day)
    end = str(day)
    return rec, _ag_pl.backtest('0000-01-01', end)


try:
    try:
        _ag_pl_m = _ag_pl.path_for(str(np_day)).stat().st_mtime_ns
    except OSError:
        _ag_pl_m = 0
    _ag_pl_rec, _ag_pl_sum = _ag_paper(str(np_day), _ag_pl_m)
    v5.html_block(getattr(st, '_st', st), _ag_pl.section_html(_ag_pl_rec, str(np_day), summary=_ag_pl_sum))
except Exception as _ag_pl_exc:   # never break the tab
    st.caption(f'Paper log unavailable ({type(_ag_pl_exc).__name__}).')

with st.expander('Tonight’s anytime-goal model'):
    # t234: numerology overlay (default OFF, like the Numbers overlays). Display/filter only: never changes the % or the order.
    import numerology_overlay_v62 as _ag_nov
    _ag_num_box = st.container(border=True)
    with _ag_num_box:
        st.markdown('**Numerology overlay** · OFF by default · gematria, daily pattern numbers and Life Path from the Numbers tab')
        _ag_num_on = st.toggle('Show numerology matches on the anytime-goal list', value=False, key=_ag_nov.TOGGLE_KEY.format(day=np_day))
        _ag_num_fams, _ag_num_tight = (), False
        if _ag_num_on:
            _ag_fam_labels = dict(_ag_nov.FAMILIES)
            _ag_num_fams = tuple((st.pills('Count as a match', list(_ag_fam_labels), default=list(_ag_nov.DEFAULT_FAMILIES), selection_mode='multi',
                                           format_func=_ag_fam_labels.get, key=_ag_nov.FAMILY_KEY.format(day=np_day)) if hasattr(st, 'pills')
                                  else st.multiselect('Count as a match', list(_ag_fam_labels), default=list(_ag_nov.DEFAULT_FAMILIES),
                                                      format_func=_ag_fam_labels.get, key=_ag_nov.FAMILY_KEY.format(day=np_day))) or ())
            _ag_num_tight = st.toggle('Tighter list: only engine picks with 1+ match', value=False, key=_ag_nov.TIGHT_KEY.format(day=np_day))
        st.caption(_ag_nov.CAPTION)

    try:
        _ag_rank_df = st.session_state.get('signals_ranked')
        _ag_rows = (_ag_rank_df.to_dict('records') if isinstance(_ag_rank_df, pd.DataFrame) and st.session_state.get('signals_day') == np_day
                    else ((np_snapshot or {}).get('rankings') or []))
        _ag_games = (np_snapshot or {}).get('games') or []
        _ag_pat = _ag_patterns(np_day, _ag.signature(np_day))
        _ag_feed = _ag.fetch_score(np_day)   # 60 s process cache while games are unfinished
        _ag_lv = _ag.tonight_live(_ag_feed, globals().get('_v56_pbp'))
        _ag_lv['feed_ok'] = _ag_feed is not None
        _ag_trows = _ag.tonight_rows(_ag_rows, _ag_games, _ag_pat, _ag_lv, globals().get('_v56_results') or [],
                                     _ag_acc.load_entry(np_day) if _ag_pat.get('status') == 'ok' else None)
        _ag_w = _ag.update_tonight(_ag_pat, _ag_trows) if _ag_pat.get('status') == 'ok' else {}
        _ag_preds, _ag_info = _ag.predict(_ag_trows, _ag_w, _ag_lv) if _ag_w else ([], {})
        _ag_preds = injf.filter_records(_ag_preds, _np_injured)
        _ag_sc, _ag_shared = _ag.scorer_profile(_ag_trows)
        _ag_num_head, _ag_num_empty = '', None
        if _ag_num_on and _ag_preds:
            try:   # same render-time jersey / birthdate fallbacks as the Numbers tab (cached roster feeds; never raise)
                import jersey_v61 as _ag_jy, lifepath_v61 as _ag_lp, daily_patterns_v60 as _ag_dp
                _ag_nf = _ag_jy.fill_frame(pd.DataFrame(_ag_rows), lambda _t: v55_rosters_cached(_t)[0])
                _ag_nf = _ag_lp.fill_frame(_ag_nf, lambda _t, _p: v61_births_cached(_t, _p))
                _ag_reg = _ag_dp.load()[0]
                _ag_nmap = _ag_nov.matches(_ag_nf, _ag_games, np_day, _ag_reg)
            except Exception:
                _ag_nmap, _ag_reg = {}, ()
            _ag_all = _ag_nov.annotate(_ag_preds, _ag_nmap, _ag_num_fams)
            _ag_n_match = sum(bool(r['num']) for r in _ag_all)
            _ag_lp_miss = sum(1 for r in _ag_all if not (_ag_nmap.get(str(r.get('pid'))) or {}).get('lp_known'))
            _ag_num_head = (_ag_nov.summary_html(len(_ag_all), _ag_n_match, _ag_num_fams, _ag_num_tight,
                                                 _ag_dp.entry_for(str(np_day), _ag_reg)['label'] if _ag_nmap else 'tonight’s numbers', _ag_lp_miss)
                            if _ag_nmap else '<p class="spn">Numerology overlay ON, but tonight’s numerology matches could not be read '
                                             '(slate list or roster data missing). The list below is unchanged.</p>')
            _ag_preds = _ag_nov.annotate(_ag_preds, _ag_nmap, _ag_num_fams, tight=_ag_num_tight) if _ag_nmap else _ag_preds
            _ag_num_empty = _ag_nov.empty_msg(_ag_num_fams) if _ag_num_tight else None
        v5.html_block(getattr(st, '_st', st), _ag.section_html(_ag_pat, _ag_preds, _ag_info, _ag_w, _ag_sc, _ag_shared, _ag_lv, np_day,
                                                               num_head=_ag_num_head, empty_msg=_ag_num_empty))
    except Exception as _ag_exc:   # never break the app
        st.markdown(v5.empty_state('Anytime-goal estimates unavailable', f'{type(_ag_exc).__name__}: recent or tonight’s scorer data could not be read.'),
                    unsafe_allow_html=True)
if xgm.attribution(globals().get('_v56_results') or []):   # the app Model chance (an input here) uses shot quality
    st.caption(xgm.attribution(_v56_results) + ' (the Model chance used here uses shot quality; non-commercial use, see MoneyPuck terms).')
with st.expander('Numbers Longshot · paper results'):
    import numbers_longshot as _nl
    st.write(_nl.history(through=np_day))
st.markdown(ui.footer("NULL’S PLAYBOOK · EDGELAB"), unsafe_allow_html=True)

