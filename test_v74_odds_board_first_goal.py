"""V7.4 First goal scorer on the multi-book odds board: same rules and parity as Anytime goal, never merged with it."""
import json
from datetime import date

import pandas as pd
import pytest
import requests

import odds_board_v61 as ob
import propline_api_v68 as pl
from test_v61_odds_board import DAY, GAMES, NOW, q
from test_v72_odds_board_interesting_render import FAKE_KEY, HDR, _odds_html
from v54_testkit import run_app

FG = 'player_goal_scorer_first'
AT = 'player_goal_scorer_anytime'


def _fg(book, price, player, **kw):
    return q(book, price, player=player, market=FG, **kw)


def _fg_frame():
    return pd.DataFrame([
        # Tight: 3 books within 5 implied-percentage points, long prices.
        _fg('FanDuel', 900, 'Artemi Panarin'), _fg('DraftKings', 950, 'Artemi Panarin'), _fg('BetMGM', 925, 'Artemi Panarin'),
        # Wide: FanDuel +350 (22.2%) vs DraftKings +900 (10%) = 12.2pp, tier-one books. A +500 / +900 pair is only 6.7pp:
        # long prices rarely reach the 8pp rule, which is expected and left unchanged.
        _fg('FanDuel', 350, 'Seth Jarvis'), _fg('DraftKings', 900, 'Seth Jarvis'), _fg('BetMGM', 700, 'Seth Jarvis'),
        _fg('FanDuel', 1200, 'Leon Draisaitl', away='EDM', home='STL'), _fg('Fanatics', 1250, 'Leon Draisaitl', away='EDM', home='STL'),
        _fg('FanDuel', 900, 'Artemi Panarin', sel='No'),                              # No side excluded
    ])


def _rows(frame=None, flt=ob.FIRST_GOAL):
    canon, rep = ob.normalize(_fg_frame() if frame is None else frame, GAMES, DAY, now=NOW, market_filter=flt)
    return ob.build_rows(canon), rep


def test_first_goal_is_a_selectable_market_next_to_anytime():
    assert ob.MARKET_FILTERS[0] == ob.ANYTIME_GOAL
    assert ob.MARKET_FILTERS[1] == ob.FIRST_GOAL == 'First goal scorer (Yes)'
    assert ob.market_title(ob.FIRST_GOAL) == 'First goal scorer' and ob.market_title(ob.ANYTIME_GOAL) == 'Anytime goal'
    assert ob.FIRST_GOAL not in ob.PROP_FILTERS      # no SGO / ESPN anytime fallback is ever used for first goal


def test_first_goal_rows_use_the_same_grid_marks_and_thresholds():
    rows, rep = _rows()
    assert [r['label'] for r in rows] == ['Artemi Panarin', 'Seth Jarvis', 'Leon Draisaitl']
    assert {r['market'] for r in rows} == {'First goal'}
    assert rep['excluded']['not the Yes side of first goal'] == 1
    pan = next(r for r in rows if r['label'] == 'Artemi Panarin')
    assert ob.is_tight_cluster(pan['prices'])
    h = ob.table_html(rows, ob.books(rows), market='First goal scorer')
    assert 'class="best"' in h and '✓ Best' in h and 'obd-tightmark">Tight</span>' in h
    assert 'class="obd-spark"' in h                       # Seth Jarvis +350 vs +900 is an interesting gap
    assert ob.TIGHT_CLUSTER == (3, 0.05) and ob.DISC_DEFAULT == 20 and ob.RED_DEFAULT == 40


def test_cards_and_lead_ins_name_the_selected_market():
    rows, _ = _rows()
    hits = ob.list_interesting(rows)
    assert [i['label'] for i in hits] == ['Seth Jarvis']
    h = ob.callouts_html(rows, interesting=hits, market='First goal scorer')
    for lead in ('Where books agree · First goal scorer.',
                 'Where they disagree in a way worth a look · First goal scorer.',
                 'Single books far off the pack · First goal scorer.'):
        assert lead in h
    for title in ('Tightest consensus', 'Shortest-priced favorite', 'Interesting discrepancies', 'Outliers'):
        assert f'aria-label="{title}"' in h
    assert 'Based on odds' in h and 'First goal' in h and 'Anytime goal' not in h
    t = ob.table_html(rows, ob.books(rows), interesting=hits, market='First goal scorer')
    assert 'The full board · First goal scorer.' in t
    assert 'Same line, every book, side by side · First goal scorer ·' in t
    assert 'Green = Best · Amber = Off · Red = Way off' in t        # legend labels are unchanged
    # Anytime keeps working with its own name.
    a = ob.callouts_html(rows, interesting=hits, market='Anytime goal')
    assert 'Where books agree · Anytime goal.' in a
    # No market given: exactly the previous wording.
    assert '<h3 class="obd-lead">Where books agree.</h3>' in ob.callouts_html(rows, interesting=hits)
    assert 'class="obd-sec obd-sec-agree"' in ob.callouts_html(rows, interesting=hits)


def test_same_player_anytime_vs_first_goal_never_merge():
    both = pd.concat([_fg_frame(),
                      pd.DataFrame([q('FanDuel', 300, player='Artemi Panarin'), q('DraftKings', 320, player='Artemi Panarin'),
                                    q('BetMGM', 310, player='Artemi Panarin')])], ignore_index=True)
    fg_rows, _ = _rows(both, ob.FIRST_GOAL)
    at_rows, _ = _rows(both, ob.ANYTIME_GOAL)
    assert {r['market'] for r in fg_rows} == {'First goal'} and {r['market'] for r in at_rows} == {'Anytime goal'}
    assert next(r for r in fg_rows if r['label'] == 'Artemi Panarin')['prices']['FanDuel'] == 900
    assert next(r for r in at_rows if r['label'] == 'Artemi Panarin')['prices']['FanDuel'] == 300
    # Even a mixed view (All player props) keeps two separate Panarin rows, one per market.
    mix, _ = _rows(both, 'All player props')
    pan = [r for r in mix if r['label'] == 'Artemi Panarin']
    assert sorted(r['market'] for r in pan) == ['Anytime goal', 'First goal']
    assert {r['prices']['FanDuel'] for r in pan} == {300, 900}


def test_empty_first_goal_market_shows_a_neutral_message():
    empty = ob.empty_reason(ob.FIRST_GOAL, 'Automatic API', True, None, None, pd.DataFrame(), {}, GAMES, now=NOW)
    assert empty[0] == 'No first-goal prices yet' and 'Nothing is invented' in empty[1]
    nokey = ob.empty_reason(ob.FIRST_GOAL, 'Automatic API', False, None, None, pd.DataFrame(), {}, GAMES, now=NOW)
    assert nokey[0] == 'First-goal prices need an odds key'
    err = ob.empty_reason(ob.FIRST_GOAL, 'Automatic API', True, 'Odds feed unavailable (ConnectionError).', None, pd.DataFrame(), {}, GAMES, now=NOW)
    assert err[0] == 'First-goal prices unavailable' and 'ConnectionError' in err[1]
    h = ob.table_html([], [], empty=empty, market='First goal scorer')
    assert 'No first-goal prices yet' in h and '<table' not in h
    # An Anytime-only frame gives an empty First goal board (no cross-market fallback).
    rows, _ = _rows(pd.DataFrame([q('FanDuel', 300, player='Artemi Panarin')]))
    assert rows == []


def test_fetch_board_keeps_the_cached_frame_so_the_board_never_refetches():
    import firstgoal_v60 as fg
    import odds_api_v45 as oa

    class S:
        calls = 0

        def get(self, url, params=None, headers=None, timeout=None, **kw):
            S.calls += 1
            ev = {'id': 'x', 'sport_key': 'hockey_nhl', 'home_team': 'Boston Bruins', 'away_team': 'Nashville Predators',
                  'commence_time': '2026-10-22T23:00:00Z', 'bookmakers': [{'key': 'fanduel', 'title': 'FanDuel', 'last_update': '2026-10-22T20:00:00Z',
                  'markets': [{'key': 'player_first_goal', 'last_update': '2026-10-22T20:00:00Z',
                               'outcomes': [{'name': 'Yes', 'description': 'Filip Forsberg', 'point': None, 'price': 800}]}]}]}
            return type('R', (), {'status_code': 200, 'headers': HDR, 'text': '[]', 'json': lambda self: [ev],
                                  'raise_for_status': lambda self: None})()

    data = fg.fetch_board(FAKE_KEY, '2026-10-22', session=S())
    assert S.calls == 1
    assert isinstance(data['frame'], pd.DataFrame) and list(data['frame']['market']) == [FG]
    assert data['board'] and data['quotes']          # existing First goal board output is unchanged
    games = [{'Away': 'NSH', 'Home': 'BOS', 'Start (UTC)': '2026-10-22T23:00:00Z', 'Game ID': '1'}]
    canon, _ = ob.normalize(data['frame'], games, '2026-10-22', market_filter=ob.FIRST_GOAL)
    assert [r['label'] for r in ob.build_rows(canon)] == ['Filip Forsberg']
    assert oa.fetch_odds                                # same fetch path as the Anytime feed


# --------------------------------------------------------------- the real Odds tab
def _outcome(player, price):
    return {'name': 'Yes', 'description': player, 'point': None, 'price': price}


def _book(key, title, market, pairs):
    return {'key': key, 'title': title, 'last_update': '2026-10-22T22:00:00Z',
            'markets': [{'key': market, 'last_update': '2026-10-22T22:00:00Z', 'outcomes': [_outcome(p, pr) for p, pr in pairs]}]}


def _slate(market, table):
    return [{'id': 'pl-nsh-bos', 'sport_key': 'hockey_nhl', 'home_team': 'Boston Bruins', 'away_team': 'Nashville Predators',
             'commence_time': '2026-10-22T23:00:00Z', 'live': False,
             'bookmakers': [_book(k, t, market, pairs) for k, t, pairs in table]}]


ANYTIME_TABLE = [('fanduel', 'FanDuel', [('Filip Forsberg', 100), ("Ryan O'Reilly", 300)]),
                 ('draftkings', 'DraftKings', [('Filip Forsberg', 200), ("Ryan O'Reilly", 300)]),
                 ('betmgm', 'BetMGM', [('Filip Forsberg', 110), ("Ryan O'Reilly", 305)])]
FIRST_TABLE = [('fanduel', 'FanDuel', [('Filip Forsberg', 700), ("Ryan O'Reilly", 1500)]),
               ('draftkings', 'DraftKings', [('Filip Forsberg', 1200), ("Ryan O'Reilly", 1500)]),
               ('betmgm', 'BetMGM', [('Filip Forsberg', 900), ("Ryan O'Reilly", 1510)])]


class _Resp:
    def __init__(self, payload):
        self._p, self.status_code, self.headers, self.text = payload, 200, HDR, json.dumps(payload)

    def json(self):
        return self._p

    def raise_for_status(self):
        pass


def _mock(monkeypatch, first_table, *, off_slate=False):
    monkeypatch.setenv('PROPLINE_API_KEY', FAKE_KEY)
    monkeypatch.delenv('PAID_ODDS_API_KEY', raising=False)
    pl.APP_BUDGET.count = 0
    pl.APP_BUDGET.remaining = None
    calls = []

    def events(market, table):
        games = _slate(market, table)
        if off_slate:
            games.append(dict(games[0], id='next-day', away_team='Dallas Stars', home_team='Colorado Avalanche',
                              commence_time='2026-10-23T23:00:00Z'))
        return games

    def fake_get(self, url, params=None, headers=None, timeout=None, **kw):
        if 'api.prop-line.com' in str(url):
            m = str((params or {}).get('markets') or '')
            if '/odds' in str(url):
                calls.append(m)
                if 'player_goals' in m:
                    return _Resp(events('player_goals', ANYTIME_TABLE))
                if 'player_first_goal' in m:
                    return _Resp(events('player_first_goal', first_table) if first_table else [])
            return _Resp([])
        raise requests.ConnectionError('offline test')

    monkeypatch.setattr(requests.sessions.Session, 'get', fake_get)
    return calls


def _widget(at, key):
    for w in list(at.selectbox) + list(at.segmented_control) + list(at.radio):
        if getattr(w, 'key', None) == key:
            return w
    raise AssertionError(f'widget {key} not found')


def _fresh(monkeypatch, tmp_path):
    import streamlit as st
    st.cache_data.clear()
    st.cache_resource.clear()
    return run_app(monkeypatch, tmp_path, session={'playbook_v42_date': date(2026, 10, 22)})


def test_apptest_switching_market_keeps_filters_and_never_refetches(monkeypatch, tmp_path):
    calls = _mock(monkeypatch, FIRST_TABLE)
    at = _fresh(monkeypatch, tmp_path)
    assert not at.exception, at.exception
    h = _odds_html(at)
    assert 'Filip Forsberg' in h and 'Where books agree · Anytime goal.' in h
    assert [c for c in calls if 'player_first_goal' in c] == ['player_first_goal']     # First goal board's one request
    game = next(o for o in _widget(at, 'v61_obd_game').options if o != ob.GAME_ALL)
    _widget(at, 'v61_obd_game').set_value(game).run()
    _widget(at, 'v61_obd_flag').set_value('Discrepancy').run()
    n_before = len(calls)
    assert _widget(at, 'v61_obd_market').options[:2] == [ob.ANYTIME_GOAL, ob.FIRST_GOAL]
    _widget(at, 'v61_obd_market').set_value(ob.FIRST_GOAL).run()
    assert not at.exception, at.exception
    h2 = _odds_html(at)
    assert at.session_state['v61_obd_game'] == game and at.session_state['v61_obd_flag'] == 'Discrepancy'
    assert 'First goal scorer' in h2 and 'Where books agree · First goal scorer.' in h2
    # The cards live in their own html_block, so they must carry the board's CSS scope themselves.
    assert 'class="v61-obd obd-callwrap"' in h2
    assert 'Based on odds' in h2 and 'Filip Forsberg' in h2 and '+1200' in h2 and '✓ Best' in h2
    assert 'Model-backed flags apply to Anytime goal only' in h2
    assert len(calls) == n_before, 'switching market must not make another PropLine request'
    _widget(at, 'v61_obd_market').set_value(ob.ANYTIME_GOAL).run()
    h3 = _odds_html(at)
    assert at.session_state['v61_obd_game'] == game and at.session_state['v61_obd_flag'] == 'Discrepancy'
    assert 'Where books agree · Anytime goal.' in h3 and '+1200' not in h3
    assert len(calls) == n_before


def test_apptest_empty_first_goal_market_is_a_neutral_message(monkeypatch, tmp_path):
    _mock(monkeypatch, None)
    at = _fresh(monkeypatch, tmp_path)
    _widget(at, 'v61_obd_market').set_value(ob.FIRST_GOAL).run()
    assert not at.exception, at.exception
    h = _odds_html(at)
    assert 'No first-goal prices yet' in h and 'Nothing is invented' in h


def test_callout_block_carries_the_board_css_scope_when_rendered_alone():
    rows, _ = _rows()
    h = ob.callouts_html(rows, market='First goal scorer')
    assert h.startswith('<div class="v61-obd obd-callwrap">') and 'class="obd-calls"' in h and 'class="obd-sec' in h
    css = open('assets/v58.css', encoding='utf-8').read()
    assert '.v61-obd .obd-calls{display:grid' in css      # the rule the wrapper makes apply


def test_apptest_game_and_team_pickers_exclude_future_bulk_events(monkeypatch, tmp_path):
    _mock(monkeypatch, FIRST_TABLE, off_slate=True)
    at = _fresh(monkeypatch, tmp_path)
    for market in (ob.ANYTIME_GOAL, ob.FIRST_GOAL):
        _widget(at, 'v61_obd_market').set_value(market).run()
        assert not at.exception, at.exception
        games = _widget(at, 'v61_obd_game').options
        assert any(game.startswith('NSH @ BOS') for game in games)
        assert not any('DAL @ COL' in game for game in games)
        teams = _widget(at, 'v61_obd_team').options
        assert not any(team.startswith(('DAL', 'COL')) for team in teams)
