"""V6.9 odds board: per-game + team dropdowns, callouts, best-book name, outliers."""
from datetime import datetime, timezone

import pandas as pd

import odds_board_v61 as ob
from test_v61_odds_board import DAY, GAMES, NOW, _quotes, q


CAR = 'CAR @ NYR · 12:30 PM ET'
EDM = 'EDM @ STL · 7:00 PM ET'
LATER = datetime(2026, 11, 22, 18, 0, tzinfo=timezone.utc)


def _rows(now=NOW, quotes=None, games=None):
    return ob.build_rows(ob.normalize(quotes if quotes is not None else _quotes(),
                                      games if games is not None else GAMES, DAY, now=now)[0])


# ------------------------------------------------------------------ game options, labels, sort
def test_game_choices_come_from_slate_with_start_times_sorted():
    opts = ob.game_choices(GAMES)
    assert opts[0] == ob.GAME_ALL == 'All games'
    assert opts[1:] == [CAR, EDM]   # CAR 12:30 PM ET before EDM 7:00 PM ET
    assert ob.game_key_for(GAMES, CAR) == '1'
    assert ob.game_key_for(GAMES, 'CAR @ NYR') == '1'   # older label without a time still resolves
    assert ob.game_key_for(GAMES, ob.GAME_ALL) == ''
    assert ob.game_choices([]) == ['All games']


def test_game_choices_include_matchups_from_odds_rows_when_schedule_is_empty():
    opts = ob.game_choices([], _quotes())
    assert opts[0] == 'All games'
    assert CAR in opts and EDM in opts
    assert opts.index(CAR) < opts.index(EDM)
    assert ob.game_key_for([], CAR, _quotes())


def test_filter_one_game_and_all_games_default():
    rows = _rows(now=LATER)
    assert {(r['away'], r['home']) for r in ob.filter_rows(rows)} == {('CAR', 'NYR'), ('EDM', 'STL')}
    car = ob.game_key_for(GAMES, CAR)
    edm = ob.game_key_for(GAMES, EDM)
    assert [r['label'] for r in ob.filter_rows(rows, game_key=car)] == ['Artemi Panarin']
    assert [r['label'] for r in ob.filter_rows(rows, game_key=edm)] == ['Leon Draisaitl']
    assert ob.filter_rows(rows, game_key='missing-game') == []


def test_empty_reason_for_a_slate_game_with_no_odds():
    rows = _rows()
    car = ob.game_key_for(GAMES, CAR)
    # A third slate game that quotes never mention.
    extra = GAMES + [{'Game ID': 3, 'Away': 'BOS', 'Home': 'TOR',
                      'Start (UTC)': '2026-11-22T23:00:00Z', 'Status': 'FUT'}]
    bos = next(l for l in ob.game_choices(extra) if l.startswith('BOS @ TOR'))
    key = ob.game_key_for(extra, bos)
    title, body = ob.empty_reason('Anytime goal (Yes)', 'Automatic API', True, None, None, _quotes(),
                                  {}, extra, now=NOW, n_rows_unfiltered=len(rows), pregame_only=False,
                                  game_key=key, n_game_rows=0, game_label=bos)
    assert title == 'No odds yet for this game'
    assert 'BOS @ TOR' in body and '30-minute refresh' in body
    # Other games still have lines: this must not be "No lines match these filters".
    assert 'No lines match' not in title


# ------------------------------------------------------------------ team dropdown + sync (single filter path = game)
def test_team_choices_list_every_slate_team():
    opts = ob.team_choices(GAMES)
    assert opts[0] == ob.TEAM_ALL == 'All teams'
    codes = [ob.team_code_for(x) for x in opts[1:]]
    assert codes == ['CAR', 'EDM', 'NYR', 'STL']
    assert all('·' in x for x in opts[1:])   # "NYR · New York Rangers"
    assert ob.team_choices([]) == ['All teams']


def test_picking_a_team_sets_that_teams_game():
    g, t = ob.sync_game_and_team(ob.GAME_ALL, 'NYR', GAMES, changed='team')
    assert g == CAR and ob.team_code_for(t) == 'NYR'
    g, t = ob.sync_game_and_team(CAR, 'EDM · Edmonton Oilers', GAMES, changed='team')
    assert g == EDM and ob.team_code_for(t) == 'EDM'


def test_game_and_team_controls_stay_in_sync():
    # All games clears the team.
    assert ob.sync_game_and_team(ob.GAME_ALL, 'NYR', GAMES, changed='game') == (ob.GAME_ALL, ob.TEAM_ALL)
    # A game that does not include the current team clears the team.
    g, t = ob.sync_game_and_team(EDM, 'NYR', GAMES, changed='game')
    assert g == EDM and t == ob.TEAM_ALL
    # A game that does include the team keeps it.
    g, t = ob.sync_game_and_team(CAR, 'NYR · New York Rangers', GAMES, changed='game')
    assert g == CAR and ob.team_code_for(t) == 'NYR'
    # All teams leaves the current game.
    g, t = ob.sync_game_and_team(CAR, ob.TEAM_ALL, GAMES, changed='team')
    assert g == CAR and t == ob.TEAM_ALL


def test_migrate_drops_search_key_and_upgrades_old_game_label():
    state = {'v61_obd_search': 'NYR', 'v61_obd_game': 'CAR @ NYR'}
    ob.migrate_board_filters(state, GAMES)
    assert 'v61_obd_search' not in state
    assert state['v61_obd_game'] == CAR
    assert ob.team_code_for(state['v61_obd_team']) == 'NYR'
    # A leftover matchup search with no team key becomes the game.
    state = {'v61_obd_search': 'EDM @ STL'}
    ob.migrate_board_filters(state, GAMES)
    assert state['v61_obd_game'] == EDM and 'v61_obd_search' not in state


def test_odds_tab_has_no_free_text_search():
    src = open('tabs/odds.py', encoding='utf-8').read()
    assert "key='v61_obd_search'" not in src
    assert "text_input('Team or game search'" not in src
    assert "key='v61_obd_team'" in src and "key='v61_obd_game'" in src
    assert 'sync_game_and_team' in src and 'migrate_board_filters' in src
    assert 'filter_rows' in src and 'game_key=_obd_gkey' in src
    # Single filter path: the Team box is not passed into filter_rows.
    assert "filter_rows(_obd_all,_obd_flag,'',game_key=_obd_gkey" in src


# ------------------------------------------------------------------ callouts + best book + outliers, scoped to the game
def test_best_book_is_named_on_each_line():
    rows = _rows()
    pan = next(r for r in rows if r['label'] == 'Artemi Panarin')
    assert pan['best'] == {'DraftKings'}
    h = ob.table_html(rows, ob.books(rows))
    assert 'Best: DraftKings ✓' in h and '✓ Best' in h and 'class="best"' in h


def test_tightest_consensus_is_the_smallest_spread():
    rows = _rows()
    tight = ob.tightest_consensus(rows)
    # Draisaitl is 2¢ (FanDuel 500 vs Fanatics 502); Panarin is 40¢.
    assert tight['label'] == 'Leon Draisaitl'
    assert tight['spread'] == 2
    assert tight['best_book'] == 'Fanatics' and tight['best_price'] == 502
    # A one-book line is not a consensus.
    assert ob.tightest_consensus([{'label': 'solo', 'n': 1, 'spread': None, 'prices': {'DK': 200},
                                   'market': 'x', 'away': 'A', 'home': 'B', 'start': '', 'game_key': 'g'}]) is None


def test_shortest_priced_favorite_is_based_on_odds():
    rows = _rows()
    fav = ob.shortest_favorite(rows)
    # Panarin mid-300s vs Draisaitl ~+501: Panarin is the shorter (more likely) price.
    assert fav['label'] == 'Artemi Panarin'
    assert fav['based_on'] == 'odds'
    assert fav['best_price'] == 300   # shortest posted (FanDuel)
    h = ob.callouts_html(rows)
    assert 'Shortest-priced favorite' in h and 'Based on odds' in h
    assert 'Tightest consensus' in h and 'Leon Draisaitl' in h and 'Artemi Panarin' in h


def test_outliers_use_amber_and_red_thresholds():
    rows = [
        {'label': 'Off book', 'market': 'Anytime goal', 'away': 'CAR', 'home': 'NYR', 'game_key': '1',
         'n': 3, 'spread': 150, 'prices': {'DraftKings': 450, 'FanDuel': 300, 'BetMGM': 320},
         'best': {'DraftKings'}, 'start': ''},
    ]
    marks = ob.classify_books(rows[0]['prices'])
    assert marks['DraftKings'] == 'best'
    assert marks['FanDuel'] in ('amber', 'red') or marks['BetMGM'] in ('amber', 'red')
    outs = ob.list_outliers(rows)
    assert outs and all(o['mark'] in ('amber', 'red') for o in outs)
    assert outs[0]['label'] == 'Off book'
    assert outs[0]['book'] in ('FanDuel', 'BetMGM')
    assert outs[0]['gap'] is not None and outs[0]['consensus'] is not None
    # Sorted biggest gap first; red (>40¢) outranks a smaller amber when present.
    assert outs == sorted(outs, key=lambda o: (-(o['gap'] or 0), o['label'], o['book']))
    # Best price is never listed as an outlier.
    assert all(o['book'] != 'DraftKings' for o in outs)


def test_callouts_and_outliers_respect_the_game_filter():
    rows = _rows()
    car = [r for r in rows if r['game_key'] == ob.game_key_for(GAMES, CAR)]
    edm = [r for r in rows if r['game_key'] == ob.game_key_for(GAMES, EDM)]
    assert ob.tightest_consensus(car)['label'] == 'Artemi Panarin'
    assert ob.tightest_consensus(edm)['label'] == 'Leon Draisaitl'
    assert ob.shortest_favorite(car)['label'] == 'Artemi Panarin'
    assert ob.shortest_favorite(edm)['label'] == 'Leon Draisaitl'
    h_car = ob.table_html(car, ob.books(car))
    h_edm = ob.table_html(edm, ob.books(edm))
    assert 'Artemi Panarin' in h_car and 'Leon Draisaitl' not in h_car
    assert 'Leon Draisaitl' in h_edm and 'Artemi Panarin' not in h_edm
    assert 'Tightest consensus' in h_car and 'Shortest-priced favorite' in h_car
    assert 'Based on odds' in h_car and 'Based on odds' in h_edm
    assert 'CAR @ NYR' in h_car and 'EDM @ STL' in h_edm


def test_callout_css_stacks_on_phone_and_sits_side_by_side_on_desktop():
    css = open('assets/v58.css', encoding='utf-8').read()
    assert '.v61-obd .obd-calls{display:grid;grid-template-columns:1fr 1fr' in css
    assert '@media (max-width:700px){.v61-obd .obd-calls{grid-template-columns:1fr}' in css
    assert '.v61-obd .obd-bestbook' in css and '.v61-obd .obd-based' in css
