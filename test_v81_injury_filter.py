"""Site-wide data-layer injury exclusion tests (injury_filter.py)."""
from pathlib import Path

import pandas as pd

import dashboard_recreation as dash
import first_goal_prediction as fgp
import firstgoal_v60 as fgv
import frame_attrs_v79 as fa79
import goalie_board_v69 as gboard
import injury_filter as injf
import live_nextgoal_v56 as ng
import odds_scorers_v59 as oddsc
import playbook_odds as pbo
import storylines_v58 as slx
import twogoal_v74 as tgw
import zero_goal_skaters as zg
import slate_intelligence as si


def _inj(name, team, status):
    return {'athlete': {'displayName': name, 'team': {'abbreviation': team}}, 'status': status}


def _payload(*rows):
    return {'injuries': [{'displayName': 'NHL', 'injuries': list(rows)}]}


def test_statuses_and_name_matching_variants():
    idx = injf.from_payload(_payload(
        _inj('Connor McDavid', 'EDM', 'Day-To-Day'),
        _inj('Bo Horvat', 'NYI', 'Out'),
        _inj('Trevor Moore', 'LA', 'Injured Reserve'),
        _inj('Tim Stützle', 'OTT', 'Long-Term Injured Reserve'),
        _inj('Jacob Trouba', 'ANA', 'Out'),
        _inj('Wyatt Kaiser', 'CHI', 'Suspension'),
    ))
    assert idx.verified is True
    # Standard + ESPN abbreviation mapping (LA -> LAK)
    assert idx.is_injured('Connor McDavid', 'EDM')
    assert idx.is_injured('Trevor Moore', 'LAK')
    # Sportsbook suffixes, Last/First, jersey numbers, diacritics, and name variants
    assert idx.is_injured('Horvat, Bo (NYI)')
    assert idx.is_injured('McDavid, Connor #97', 'EDM')
    assert idx.is_injured('Connor McDavid (Edmonton Oilers)')
    assert idx.is_injured('Tim Stutzle', 'OTT')
    assert idx.is_injured('Jake Trouba', 'ANA')
    # Event-team fallback when team column is blank
    assert idx.is_injured('Bo Horvat', '', teams=('NYI', 'BOS'))
    assert not idx.is_injured('Bo Horvat', '', teams=('EDM', 'BOS'))
    # Suspension is not treated as an injury
    assert not idx.is_injured('Wyatt Kaiser', 'CHI')
    # Healthy player on same team is kept
    assert not idx.is_injured('Leon Draisaitl', 'EDM')


def test_quotes_and_odds_board_exclude_injured_and_keep_game_lines_and_shared_attrs():
    idx = injf.from_payload(_payload(_inj('Bo Horvat', 'NYI', 'Day-To-Day'), _inj('Connor McDavid', 'EDM', 'Out')))
    quotes = pd.DataFrame([
        {'player': 'Horvat, Bo (NYI)', 'team': '', 'market': 'player_goal_scorer_anytime', 'selection': 'Yes',
         'sportsbook': 'DraftKings', 'american_odds': 210, 'updated_at': '2026-12-18T18:00:00Z', 'event_id': 'e1', 'line': 0.5, 'away_team': 'NYI', 'home_team': 'BOS'},
        {'player': 'David Pastrnak', 'team': 'BOS', 'market': 'player_goal_scorer_anytime', 'selection': 'Yes',
         'sportsbook': 'DraftKings', 'american_odds': 130, 'updated_at': '2026-12-18T18:00:00Z', 'event_id': 'e1', 'line': 0.5, 'away_team': 'NYI', 'home_team': 'BOS'},
        {'player': 'Connor McDavid #97', 'team': 'EDM', 'market': 'player_shots_on_goal', 'selection': 'Over',
         'sportsbook': 'FanDuel', 'american_odds': -110, 'updated_at': '2026-12-18T18:00:00Z', 'event_id': 'e2', 'line': 3.5, 'away_team': 'EDM', 'home_team': 'LAK'},
        {'player': 'Edmonton Oilers', 'team': 'EDM', 'market': 'h2h', 'selection': 'Edmonton Oilers',
         'sportsbook': 'FanDuel', 'american_odds': -140, 'updated_at': '2026-12-18T18:00:00Z', 'event_id': 'e2', 'line': 0.0, 'away_team': 'EDM', 'home_team': 'LAK'},
    ])
    quotes.attrs['feed_status'] = fa79.share({'state': 'ok', 'quotes': 4})
    filtered = injf.filter_quotes(quotes, idx)
    assert list(filtered['player']) == ['David Pastrnak', 'Edmonton Oilers']
    assert isinstance(filtered.attrs['feed_status'], fa79.SharedAttr)
    clean, _ = pbo.compare_odds(filtered[filtered['market'] == 'player_goal_scorer_anytime'])
    assert list(clean['player']) == ['David Pastrnak']


def test_odds_scorers_and_first_goal_boards_exclude_injured():
    idx = injf.from_payload(_payload(_inj('Connor McDavid', 'EDM', 'Out')))
    scorers = {'rows': [{'player': 'Connor McDavid', 'team': 'EDM'}, {'player': 'Leon Draisaitl', 'team': 'EDM'}],
               'quotes': [{'player': 'McDavid, Connor', 'team': 'EDM'}, {'player': 'Leon Draisaitl', 'team': 'EDM'}]}
    f_sc = injf.filter_odds_scorers(scorers, idx)
    assert [r['player'] for r in f_sc['rows']] == ['Leon Draisaitl']
    assert [r['player'] for r in f_sc['quotes']] == ['Leon Draisaitl']
    # Original cached dict is never mutated
    assert len(scorers['rows']) == 2

    fg_data = {'board': [{'player': 'Connor McDavid', 'team': 'EDM'}, {'player': 'Leon Draisaitl', 'team': 'EDM'}],
               'quotes': [{'player': 'Connor McDavid', 'team': 'EDM'}, {'player': 'Leon Draisaitl', 'team': 'EDM'}],
               'frame': pd.DataFrame([{'player': 'Connor McDavid', 'team': 'EDM'}, {'player': 'Leon Draisaitl', 'team': 'EDM'}])}
    f_fg = injf.filter_firstgoal(fg_data, idx)
    assert [r['player'] for r in f_fg['board']] == ['Leon Draisaitl']
    assert [r['player'] for r in f_fg['quotes']] == ['Leon Draisaitl']
    assert list(f_fg['frame']['player']) == ['Leon Draisaitl']

    fg_rec = {'forecast': {'day': '2026-12-18', 'games': {'1': {'away': 'EDM', 'home': 'LAK', 'picks': [(8478402, 'Connor McDavid', 'EDM', 0.12), (8477934, 'Leon Draisaitl', 'EDM', 0.10)]}}}, 'results': {}}
    f_pred = injf.filter_first_goal_forecast(fg_rec, idx)
    html = fgp.section_html('2026-12-18', f_pred, ())
    assert 'Connor McDavid' not in html and 'Leon Draisaitl' in html
    # Stored record untouched
    assert len(fg_rec['forecast']['games']['1']['picks']) == 2


def test_goalies_starters_and_goalie_board_exclude_injured():
    idx = injf.from_payload(_payload(_inj('Stuart Skinner', 'EDM', 'Out'), _inj('Connor McDavid', 'EDM', 'Day-To-Day')))
    goalies = [{'Goalie': 'Stuart Skinner', 'Team': 'EDM'}, {'Goalie': 'Calvin Pickard', 'Team': 'EDM'}]
    assert [g['Goalie'] for g in injf.filter_goalies(goalies, idx)] == ['Calvin Pickard']

    starters = {'EDM@LAK': {'EDM': {'game_id': '1', 'team': 'EDM', 'goalie_id': '99', 'goalie': 'Stuart Skinner', 'status': 'probable', 'source': 'espn', 'fetched_at': 't'},
                            'LAK': {'game_id': '1', 'team': 'LAK', 'goalie_id': '88', 'goalie': 'Darcy Kuemper', 'status': 'confirmed', 'source': 'espn', 'fetched_at': 't'}}}
    f_st = injf.filter_starters(starters, idx)
    assert f_st['EDM@LAK']['EDM']['status'] == 'unknown' and f_st['EDM@LAK']['EDM']['goalie'] is None
    assert f_st['EDM@LAK']['LAK']['goalie'] == 'Darcy Kuemper'

    gb_data = {'LAK': {'detail_games': 5, 'shooters': {
        8478402: {'id': 8478402, 'name': 'Connor McDavid', 'pos': 'C', 'team': 'EDM', 'goals': 3, 'shots': 8, 'games': 3},
        8477934: {'id': 8477934, 'name': 'Leon Draisaitl', 'pos': 'C', 'team': 'EDM', 'goals': 2, 'shots': 6, 'games': 3},
    }, 'teams': {}}}
    f_gb = injf.filter_goalie_board_data(gb_data, idx)
    card_html = gboard.card({'name': 'Darcy Kuemper'}, 'LAK', f_gb['LAK'])
    assert 'Connor McDavid' not in card_html and 'Leon Draisaitl' in card_html


def test_live_shots_breakdown_and_next_goal_exclude_injured_and_renormalize():
    idx = injf.from_payload(_payload(_inj('Connor McDavid', 'EDM', 'Day-To-Day')))
    res = {'phase': 'live', 'display_phase': 'live', 'feed_warning': None, 'candidates_active': True, 'pbp_clock': 'P2 10:00',
           'players': [
               {'pid': 1, 'name': 'Connor McDavid', 'team': 'EDM', 'pos': 'C', 'goals': 0, 'p_next': 0.6},
               {'pid': 2, 'name': 'Leon Draisaitl', 'team': 'EDM', 'pos': 'C', 'goals': 0, 'p_next': 0.4},
           ]}
    f_res = injf.filter_live_result(res, idx)
    assert [p['name'] for p in f_res['players']] == ['Leon Draisaitl']
    assert abs(f_res['players'][0]['p_next'] - 1.0) < 1e-9
    game = {'away': 'EDM', 'home': 'LAK', 'away_score': 0, 'home_score': 0, 'events': [
        {'shooter': 1, 'kind': 'sog', 'x': 80, 'y': 0, 'xg': 0.15},
        {'shooter': 2, 'kind': 'sog', 'x': 80, 'y': 0, 'xg': 0.12},
    ]}
    rows = dash.live_rows([{'result': f_res, 'game': game, 'slate': {'away': 'EDM', 'home': 'LAK'}}])
    assert [r['Skater'] for r in rows] == ['Leon Draisaitl']


def test_two_goal_watch_zero_goal_and_slate_intel_inherit_filtered_rankings():
    idx = injf.from_payload(_payload(_inj('Connor McDavid', 'EDM', 'IR')))
    raw_ranked = pd.DataFrame([
        {'Player': 'Connor McDavid', 'Team': 'EDM', 'Opponent': 'LAK', 'Player ID': 8478402, 'Position': 'C', 'Data status': 'Historical log available', 'Prior GP': 20, 'Goals/G Prior': 0.0, 'Shots/G L5': 4.0, 'Shots/G L10': 4.0, 'Season SOG': 80, 'Season SOG/G': 4.0, 'V3.2 Adjusted Index': 10.0},
        {'Player': 'Leon Draisaitl', 'Team': 'EDM', 'Opponent': 'LAK', 'Player ID': 8477934, 'Position': 'C', 'Data status': 'Historical log available', 'Prior GP': 20, 'Goals/G Prior': 0.0, 'Shots/G L5': 3.5, 'Shots/G L10': 3.5, 'Season SOG': 70, 'Season SOG/G': 3.5, 'V3.2 Adjusted Index': 9.0},
    ])
    filtered = injf.filter_dataframe(raw_ranked, idx)
    assert list(filtered['Player']) == ['Leon Draisaitl']
    pool = tgw.pool(filtered.to_dict("records"), {})
    assert 8478402 not in pool and 8477934 in pool
    games = [{'Game ID': 1, 'Away': 'EDM', 'Home': 'LAK', 'Start (UTC)': '2026-12-19T02:00:00Z', 'Status': 'FUT'}]
    zg_df = zg.build(filtered.to_dict('records'), games, pd.DataFrame(), '2026-12-18', {}, set())
    assert 'Connor McDavid' not in list(zg_df['Skater']) and 'Leon Draisaitl' in list(zg_df['Skater'])


def test_prediction_models_edgelab_and_longshot_filters():
    idx = injf.from_payload(_payload(_inj('Connor McDavid', 'EDM', 'Out')))
    acc_entry = {'players': [[8478402, 'Connor McDavid', 'EDM', 0.45], [8477934, 'Leon Draisaitl', 'EDM', 0.40]]}
    assert [r[1] for r in injf.filter_accuracy_entry(acc_entry, idx)['players']] == ['Leon Draisaitl']
    challenger = {'rows': [(8478402, 'Connor McDavid', 'EDM', 0.44), (8477934, 'Leon Draisaitl', 'EDM', 0.41)]}
    assert [r[1] for r in injf.filter_challenger_forecast(challenger, idx)['rows']] == ['Leon Draisaitl']
    paper = {'games': {'1': {'players': {'8478402': ['Connor McDavid', 'EDM', 'C'], '8477934': ['Leon Draisaitl', 'EDM', 'C']}}}}
    f_paper = injf.filter_paper_log(paper, idx)
    assert list(f_paper['games']['1']['players']) == ['8477934']
    card = {'picks': [{'name': 'Connor McDavid', 'team': 'EDM'}, {'name': 'Leon Draisaitl', 'team': 'EDM'}]}
    assert [p['name'] for p in injf.filter_longshot_card(card, idx)['picks']] == ['Leon Draisaitl']


def test_live_injury_status_sync_add_and_recover():
    """Status changes (healthy -> injured -> recovered) are reflected immediately without losing raw data."""
    raw_df = pd.DataFrame([
        {'Player': 'Connor McDavid', 'Team': 'EDM', 'Player ID': 8478402},
        {'Player': 'Leon Draisaitl', 'Team': 'EDM', 'Player ID': 8477934},
    ])
    # T0: both healthy
    idx0 = injf.current_injured(fetch=lambda: _payload())
    assert list(injf.filter_dataframe(raw_df, idx0)['Player']) == ['Connor McDavid', 'Leon Draisaitl']
    # T1: McDavid becomes Day-To-Day
    idx1 = injf.current_injured(fetch=lambda: _payload(_inj('Connor McDavid', 'EDM', 'Day-To-Day')))
    assert list(injf.filter_dataframe(raw_df, idx1)['Player']) == ['Leon Draisaitl']
    # T2: McDavid recovers; Draisaitl becomes Out
    idx2 = injf.current_injured(fetch=lambda: _payload(_inj('Leon Draisaitl', 'EDM', 'Out')))
    assert list(injf.filter_dataframe(raw_df, idx2)['Player']) == ['Connor McDavid']


def test_feed_failure_is_safe_and_never_raises():
    def boom():
        raise RuntimeError('ESPN down')
    idx = injf.current_injured(fetch=boom)
    assert not idx and idx.verified is False
    df = pd.DataFrame([{'Player': 'Connor McDavid', 'Team': 'EDM'}])
    assert injf.filter_dataframe(df, idx) is df


def test_shared_data_layer_wiring_in_app_and_tabs():
    app_src = Path('app.py').read_text()
    assert 'import injury_filter as injf' in app_src
    assert '_np_injured=injf.current_injured()' in app_src
    assert 'injf.filter_quotes(_np_live_quotes,_np_injured)' in app_src
    assert 'injf.filter_odds_scorers(' in app_src
    assert 'injf.filter_firstgoal(_np_firstgoal,_np_injured)' in app_src
    assert 'injf.filter_goalies(rows, _np_injured)' in app_src
    assert 'injf.filter_starters(starters, _np_injured)' in app_src
    assert 'injf.filter_live_result(' in Path('tabs/live.py').read_text()
    assert 'injf.filter_records(' in Path('tabs/storylines.py').read_text()
    assert 'injf.filter_first_goal_forecast(' in Path('tabs/predmodels.py').read_text()
    assert 'injf.filter_paper_log(' in Path('tabs/edgelab.py').read_text()
