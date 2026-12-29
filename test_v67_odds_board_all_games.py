"""Odds board defaults to every game on tonight's slate (not a time window or the next game)."""
from datetime import datetime, timezone

import odds_board_v61 as ob
from test_v61_odds_board import DAY, GAMES, _quotes


LATER = datetime(2026, 11, 22, 18, 0, tzinfo=timezone.utc)  # CAR @ NYR has started; EDM @ STL has not


def test_game_choices_default_to_all_games_then_each_slate_game():
    opts = ob.game_choices(GAMES)
    assert opts[0] == ob.GAME_ALL == 'All games'
    assert opts[1:] == ['CAR @ NYR · 12:30 PM ET', 'EDM @ STL · 7:00 PM ET']
    assert ob.game_key_for(GAMES, ob.GAME_ALL) == ''
    assert ob.game_key_for(GAMES, 'CAR @ NYR') == '1'
    assert ob.game_key_for(GAMES, 'CAR @ NYR · 12:30 PM ET') == '1'
    assert ob.game_key_for(GAMES, 'EDM @ STL') == '2'
    assert ob.game_key_for(GAMES, 'zzz') == ''
    assert ob.game_choices([]) == ['All games']
    assert ob.STATE_FILTERS[0] == ob.GAME_ALL


def test_default_filters_include_every_slate_game_including_started():
    rows = ob.build_rows(ob.normalize(_quotes(), GAMES, DAY, now=LATER)[0])
    games = {(r['away'], r['home']) for r in rows}
    assert games == {('CAR', 'NYR'), ('EDM', 'STL')}
    assert [r['label'] for r in ob.filter_rows(rows)] == ['Artemi Panarin', 'Leon Draisaitl']
    assert {r['state'] for r in rows if r['label'] == 'Artemi Panarin'} <= {'live', 'starting', 'done'}
    assert {r['state'] for r in rows if r['label'] == 'Leon Draisaitl'} == {'pre'}


def test_pregame_and_single_game_filters_still_narrow():
    rows = ob.build_rows(ob.normalize(_quotes(), GAMES, DAY, now=LATER)[0])
    assert [r['label'] for r in ob.filter_rows(rows, pregame_only=True)] == ['Leon Draisaitl']
    car = ob.game_key_for(GAMES, 'CAR @ NYR')
    edm = ob.game_key_for(GAMES, 'EDM @ STL')
    assert [r['label'] for r in ob.filter_rows(rows, game_key=car)] == ['Artemi Panarin']
    assert [r['label'] for r in ob.filter_rows(rows, game_key=edm)] == ['Leon Draisaitl']
    assert ob.filter_rows(rows, game_key=car, pregame_only=True) == []
    assert [r['label'] for r in ob.filter_rows(rows, 'Discrepancy', game_key=car)] == ['Artemi Panarin']
    assert ob.filter_rows(rows, 'Discrepancy', game_key=edm) == []  # 2-cent tight line, not a discrepancy


def test_odds_tab_defaults_are_all_games_and_fetch_is_not_windowed():
    src = open('tabs/odds.py', encoding='utf-8').read()
    app = open('app.py', encoding='utf-8').read()
    board = open('odds_board_v61.py', encoding='utf-8').read() + open('odds_board_display_v61.py', encoding='utf-8').read()
    assert "index=0,key='v61_obd_game'" in src
    assert "default=_obd.GAME_ALL,key='v61_obd_state'" in src or "key='v61_obd_state'" in src
    assert 'pregame_only=_obd_pre' in src and 'game_key=_obd_gkey' in src
    # Per-event prop fetch is the shared 30-min cache; no keep_event time window on the live path.
    assert "np_live_odds_cached(_np_key,_np_regions,'player_goal_scorer_anytime',key_pool=_np_key_pool)" in app
    assert 'keep_event' not in app
    # Game lines stay one bulk call for every event; props stay on the existing cache.
    assert 'ONE request for all events' in board
    assert "tonight’s slate · all games · display only" in board


def test_table_html_lists_every_default_game_and_keeps_colour_coding():
    rows = ob.build_rows(ob.normalize(_quotes(), GAMES, DAY, now=LATER)[0])
    h = ob.table_html(ob.filter_rows(rows), ob.books(rows))
    assert 'CAR @ NYR' in h and 'EDM @ STL' in h
    assert 'tonight’s slate · all games · display only' in h
    assert 'Green = Best' in h and 'class="best"' in h and '✓ Best' in h
