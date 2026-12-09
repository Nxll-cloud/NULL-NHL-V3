from itertools import permutations

import pandas as pd

import odds_board_v61 as board
import odds_intelligence_v46 as scanner
from playbook_odds import compare_odds
from test_v64_odds_board_names import DAY, GAMES, NOW, _q


def test_board_and_scanner_merge_accented_comma_names_and_spaced_initials():
    quotes = [
        _q('Stützle, Tim (OTT)', 'BetRivers', 150),
        _q('Tim Stutzle', 'FanDuel', 153, team='Ottawa Senators'),
        _q("Miller, J. T.", 'BetRivers', 200),
        _q('JT Miller', 'DraftKings', 204),
        dict(_q('J.T. Miller', 'BetRivers', 192), updated_at='2026-12-07T17:00:00Z'),
    ]
    rows = board.build_rows(board.normalize(pd.DataFrame(quotes), GAMES, DAY, now=NOW)[0])
    assert {r['label']: r['prices'] for r in rows} == {
        'Tim Stützle': {'BetRivers': 150, 'FanDuel': 153},
        'J.T. Miller': {'BetRivers': 192, 'DraftKings': 204},
    }
    clean, summary = compare_odds(pd.DataFrame(quotes), join_player_names=True)
    assert set(summary['player']) == {'Tim Stützle', 'J.T. Miller'}
    miller = summary.loc[summary['player'].eq('J.T. Miller')].iloc[0]
    assert dict(zip(scanner.quotes_for_market(clean, miller).sportsbook,
                    scanner.quotes_for_market(clean, miller).american_odds)) == {
        'BetRivers': 192, 'DraftKings': 204,
    }


def test_ambiguous_untagged_quote_cannot_bridge_two_known_jerseys():
    quotes = [_q('Alex Chen #8', 'FanDuel', 200, team='OTT'),
              _q('Chen, Alex', 'DraftKings', 220),
              _q('Alex Chen #23', 'Bovada', 410, team='TOR')]
    for ordered in permutations(quotes):
        rows = board.build_rows(board.normalize(pd.DataFrame(ordered), GAMES, DAY, now=NOW)[0])
        assert len(rows) == 3 and all(r['n'] == 1 for r in rows)
    cleaned, summary = compare_odds(pd.DataFrame(quotes), join_player_names=True)
    assert len(cleaned) == 3 and summary.empty


def test_other_prop_sides_and_games_never_mix_on_the_board():
    quotes = [dict(_q('Tim Stützle', 'FanDuel', 163), market='player_shots_on_goal', selection='Over', line='2.5'),
              dict(_q('Stutzle, Tim', 'DraftKings', 140), market='player_shots_on_goal', selection='Under', line='2.5'),
              dict(_q('Tim Stutzle', 'BetMGM', 161, home='New York Rangers', away='Buffalo Sabres',
                      start='2026-12-08T00:30:00Z'), market='player_shots_on_goal', selection='Over', line='2.5', event_id='other')]
    rows = board.build_rows(board.normalize(pd.DataFrame(quotes), GAMES, DAY, now=NOW, market_filter='All player props')[0])
    assert len(rows) == 3 and all(r['n'] == 1 for r in rows)
    assert {r['label'].rsplit(' · ', 1)[1] for r in rows} == {'Over 2.5', 'Under 2.5'}
    _, summary = compare_odds(pd.DataFrame(quotes), join_player_names=True)
    assert summary.empty


def test_market_scanner_expanders_keep_namesakes_separate():
    quotes = [_q('Alex Chen', b, p, team=t) for t, b, p in [
        ('OTT', 'FanDuel', 200), ('OTT', 'DraftKings', 220),
        ('TOR', 'FanDuel', 425), ('TOR', 'DraftKings', 450)]]
    clean, summary = compare_odds(pd.DataFrame(quotes), join_player_names=True)
    assert len(summary) == 2
    assert {r['team']: set(scanner.quotes_for_market(clean, r)['american_odds'])
            for _, r in summary.iterrows()} == {'OTT': {200, 220}, 'TOR': {425, 450}}


def test_streamlit_odds_tab_renders_one_board_row_and_one_scanner_entry(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace
    from v54_testkit import run_app, slate

    # Keep the testkit's mocks attached to the loaded modules in a fresh checkout.
    monkeypatch.setitem(sys.modules, '_np_module_mtimes', SimpleNamespace(seen={}, last=0))

    game = slate()['games'][0]
    quotes = pd.DataFrame([
        dict(_q('Stützle, Tim', 'BetRivers', 150), home_team='', away_team='', commence_time='', team=game['Home']),
        dict(_q('Tim Stutzle', 'FanDuel', 153), home_team='', away_team='', commence_time='', team=game['Home']),
    ])
    app = run_app(monkeypatch, tmp_path, session={
        'v46_source': 'Uploaded CSV', 'playbook_odds_data': quotes,
    })
    assert not app.exception
    odds = next(tab for tab in app.tabs if tab.label == '⚡ Odds')
    rendered = [str(getattr(node, 'value', '')) for node in odds]
    rendered = ' '.join(rendered)
    assert rendered.index('Projected scorers (odds)') < rendered.index('Multi-book odds board') < rendered.index('Market scanner')
    scanner_panel = next(e for e in odds.expander if e.label == 'Market Scanner · compare payouts')
    assert not scanner_panel.proto.expanded
    assert sum(e.label == 'Compare all sportsbook prices · Tim Stützle' for e in odds.expander) == 1
    html = ' '.join(h.value for h in odds.get('html'))
    assert html.count('<span class="obd-name">Tim Stützle</span>') == 1
    assert 'BetRivers' in html and 'FanDuel' in html


def test_voronkov_transliterations_keep_both_books():
    from odds_scorers_v59 import names_alias

    assert not names_alias('Dmitri Otherplayer', 'Dmitry Otherplayer')
    game = {'Game ID': 2026020500, 'Away': 'CBJ', 'Home': 'TOR',
            'Start (UTC)': '2026-12-08T00:00:00Z', 'Status': 'FUT'}
    quotes = pd.DataFrame([
        _q('Voronkov, Dmitry #10', 'BetRivers', 265, away='Columbus Blue Jackets', team='CBJ'),
        _q('Dmitri Voronkov', 'FanDuel', 275, away='Columbus Blue Jackets', team='CBJ'),
    ])
    rows = board.build_rows(board.normalize(quotes, [game], DAY, now=NOW)[0])
    assert [(r['label'], r['prices']) for r in rows] == [
        ('Dmitri Voronkov', {'BetRivers': 265, 'FanDuel': 275}),
    ]
    _, summary = compare_odds(quotes, join_player_names=True)
    assert len(summary) == 1 and summary.iloc[0]['player'] == 'Dmitri Voronkov'
    assert summary.iloc[0]['sportsbooks_compared'] == 2


def test_moser_initials_and_full_name_keep_all_book_prices():
    game = {'Game ID': 2026020500, 'Away': 'TBL', 'Home': 'TOR',
            'Start (UTC)': '2026-12-08T00:00:00Z', 'Status': 'FUT'}
    quotes = pd.DataFrame([
        _q(name, book, price, away='Tampa Bay Lightning', team='TBL')
        for name, book, price in [
            ('Moser, Janis', 'BetRivers', 650),
            ('J. J. Moser', 'FanDuel', 675),
            ('Janis Jérôme Moser', 'DraftKings', 700),
        ]
    ])
    rows = board.build_rows(board.normalize(quotes, [game], DAY, now=NOW)[0])
    assert [(r['label'], r['prices']) for r in rows] == [
        ('J.J. Moser', {'BetRivers': 650, 'FanDuel': 675, 'DraftKings': 700}),
    ]
    _, summary = compare_odds(quotes, join_player_names=True)
    assert len(summary) == 1 and summary.iloc[0]['player'] == 'J.J. Moser'
    assert summary.iloc[0]['sportsbooks_compared'] == 3


def test_slate_spelling_variants_use_official_names():
    import odds_scorers_v59 as names

    for a, b, shown in (
        ('Silayev, Anton #52', 'Anton Silaev', 'Anton Silaev'),
        ('Arseni Gritsiuk', 'Arseny Gritsyuk', 'Arseny Gritsyuk'),
        ('Alexey Protas', 'Aliaksei Protas', 'Aliaksei Protas'),
        ('Protas, Aleksey', 'Aliaksei Protas', 'Aliaksei Protas'),
    ):
        assert names.names_alias(a, b)
        assert names.display_name(a, b) == shown
    assert not names.names_alias('Aliaksei Protas', 'Ilya Protas')
    assert names.names_alias('Kucherov, Nikita', 'Nikita Kucherov')
    assert names.names_alias('Gudbranson, Erik', 'Erik Gudbranson')


def test_pettersson_same_team_players_and_untagged_quotes_stay_separate():
    game = {'Game ID': 2026020500, 'Away': 'WSH', 'Home': 'VAN',
            'Start (UTC)': '2026-12-08T00:00:00Z', 'Status': 'FUT'}
    odds = pd.DataFrame([
        _q(name, book, price, away='Washington Capitals', home='Vancouver Canucks', team='VAN')
        for name, book, price in [
            ('Elias Pettersson #25', 'BetRivers', 650),
            ('Elias Pettersson Nils', 'FanDuel', 675),
            ('Pettersson, Elias #40', 'BetRivers', 270),
            ('Elias Pettersson #40', 'Fanatics', 280),
            ('Elias Pettersson', 'DraftKings', 410),
        ]
    ])
    ranked = pd.DataFrame([
        {'Player': 'Elias Pettersson', 'Team': 'VAN', 'Player ID': 8480012, 'Jersey': 40, 'Position': 'C'},
        {'Player': 'Elias Pettersson', 'Team': 'VAN', 'Player ID': 8483678, 'Jersey': 25, 'Position': 'D'},
    ])
    rows = board.build_rows(board.normalize(odds, [game], DAY, now=NOW)[0], jerseys=board.jersey_index(ranked.to_dict('records')))
    assert {r['label']: (r['jersey'], set(r['prices'].values())) for r in rows} == {
        'Elias Nils Pettersson': (25, {650, 675}),
        'Elias Pettersson (C)': (40, {270, 280}),
        'Elias Pettersson (unverified)': (None, {410}),
    }
    clean, summary = compare_odds(odds, join_player_names=True)
    assert set(clean['player']) == {'Elias Nils Pettersson', 'Elias Pettersson (C)', 'Elias Pettersson (unverified)'}
    assert {r['player']: r['player_id'] for _, r in scanner.attach_model(summary, ranked).iterrows()} == {
        'Elias Nils Pettersson': '8483678', 'Elias Pettersson (C)': '8480012',
    }
