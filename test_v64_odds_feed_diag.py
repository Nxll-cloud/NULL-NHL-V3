"""V6.4 Odds feed: default bookmakers scope, usage-header diagnostics, 401/429/empty, no key leak."""
from datetime import datetime, timezone

import pandas as pd
import pytest

import odds_api_v45 as oa
import odds_board_v61 as ob
from odds_feed_cache_v60 import QuoteCache

KEY = 'k_TEST_VALUE_DO_NOT_LEAK_v64'
DAY = '2026-11-23'
NOW = datetime(2026, 11, 23, 17, 30, tzinfo=timezone.utc)
GAMES = [{'Game ID': 2026020378, 'Away': 'CBJ', 'Home': 'NJD', 'Start (UTC)': '2026-11-24T00:00:00Z', 'Status': 'FUT'}]


class _R:
    def __init__(self, body, code=200, headers=None):
        self.status_code = code
        self._body = body
        self.headers = headers or {}

    def json(self):
        if self._body is _MALFORMED:
            raise ValueError('bad json')
        return self._body


_MALFORMED = object()


class _S:
    def __init__(self, event_odds=None, events=None, code=200, headers=None, bulk=None):
        self.calls = []
        self.event_odds = event_odds if event_odds is not None else {'home_team': 'New Jersey Devils',
            'away_team': 'Columbus Blue Jackets', 'commence_time': '2026-11-24T00:00:00Z',
            'bookmakers': [
                {'key': 'fanduel', 'title': 'FanDuel', 'markets': [
                    {'key': 'player_goal_scorer_anytime', 'last_update': '2026-11-23T16:00:00Z',
                     'outcomes': [{'description': 'Jack Hughes', 'name': 'Yes', 'price': 145}]}]},
                {'key': 'draftkings', 'title': 'DraftKings', 'markets': [
                    {'key': 'player_goal_scorer_anytime', 'last_update': '2026-11-23T16:00:00Z',
                     'outcomes': [{'description': 'Jack Hughes', 'name': 'Yes', 'price': 150}]}]},
                {'key': 'pinnacle', 'title': 'Pinnacle', 'markets': [
                    {'key': 'player_goal_scorer_anytime', 'last_update': '2026-11-23T16:00:00Z',
                     'outcomes': [{'description': 'Jack Hughes', 'name': 'Yes', 'price': 142}]}]},
            ]}
        self.events = events if events is not None else [{'id': 'evt1', 'home_team': 'New Jersey Devils',
                                                          'away_team': 'Columbus Blue Jackets'}]
        self.code = code
        self.headers = headers or {'x-requests-remaining': '18753', 'x-requests-used': '1247',
                                   'x-requests-last': '3'}
        self.bulk = bulk

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, dict(params or {}), headers))
        if url.endswith('/sports/icehockey_nhl/events'):
            # An invalid key is rejected on every endpoint, including the free events list.
            return _R(self.events if self.code == 200 else {}, self.code, self.headers)
        if '/events/' in url and url.endswith('/odds'):
            return _R(self.event_odds, self.code, self.headers)
        if url.endswith('/sports/icehockey_nhl/odds'):
            return _R(self.bulk if self.bulk is not None else [], self.code, self.headers)
        return _R({}, 404, self.headers)


def test_default_scope_is_all_us_us2_plus_pinnacle_at_three_credits():
    assert 'pinnacle' in ob.DEFAULT_BOOKMAKERS.split(',')
    assert 'fanduel' in ob.DEFAULT_BOOKMAKERS.split(',') and 'hardrockbet' in ob.DEFAULT_BOOKMAKERS.split(',')
    assert 'bet365' not in ob.DEFAULT_BOOKMAKERS.split(',')          # not a US Odds-API book
    assert len(ob.US_US2_PINNACLE_BOOKS) == 25
    scope = ob.feed_scope()
    assert scope == {'bookmakers': ob.DEFAULT_BOOKMAKERS}
    token = ob.scope_token(scope)
    assert token.startswith('bookmakers:') and oa.scope_credits(token) == 3
    assert oa.scope_credits(regions='us,us2') == 2
    assert oa.scope_credits(regions='us,us2,eu') == 3
    # optional overrides
    assert ob.feed_scope(regions_secret='us') == {'regions': 'us'}
    assert ob.feed_scope(regions_secret='us', bookmakers_secret='draftkings,pinnacle') == {'bookmakers': 'draftkings,pinnacle'}
    assert oa.scope_credits(bookmakers='draftkings,pinnacle') == 1


def test_fetch_odds_sends_bookmakers_not_every_eu_region():
    s = _S()
    token = ob.scope_token(ob.feed_scope())
    f, _w = oa.fetch_odds(KEY, regions=token, session=s)
    odds_calls = [c for c in s.calls if c[0].endswith('/odds')]
    assert len(odds_calls) == 1
    params = odds_calls[0][1]
    assert 'bookmakers' in params and 'regions' not in params
    assert 'pinnacle' in params['bookmakers'] and 'fanduel' in params['bookmakers']
    assert params['apiKey'] == KEY
    st = f.attrs['feed_status']
    assert st['state'] == 'ok' and st['books'] == 3 and st['http_status'] == 200
    assert st['credits_remaining'] == '18753' and st['credits_used'] == '1247' and st['credits_last'] == '3'
    assert st['bookmakers'] == ob.DEFAULT_BOOKMAKERS
    blob = str(st) + str(_w)
    assert KEY not in blob and 'apiKey=' not in blob


def test_fetch_odds_401_429_empty_and_422_never_leak_the_key():
    for code, expected in ((401, 'auth'), (429, 'quota'), (422, 'invalid')):
        s = _S(code=code, headers={'x-requests-remaining': '0', 'x-requests-used': '20000'})
        with pytest.raises(oa.OddsFeedError) as ei:
            oa.fetch_odds(KEY, regions='us', session=s)
        err = ei.value
        assert err.code == expected and KEY not in err.safe_message and KEY not in str(err)
        assert err.status['http_status'] == code
        cap = ob.diag_caption(err.status, key_where='secrets: top-level ODDS_API_KEY')
        assert KEY not in cap
        if code == 401:
            assert 'invalid or rejected key' in cap and 'HTTP 401' in cap
        if code == 429:
            assert 'quota' in cap.lower() or 'rate limit' in cap.lower()
        if code == 422:
            assert '422' in cap and 'market' in cap

    s = _S(event_odds={'home_team': 'New Jersey Devils', 'away_team': 'Columbus Blue Jackets',
                       'commence_time': '2026-11-24T00:00:00Z', 'bookmakers': []},
           headers={'x-requests-remaining': '99', 'x-requests-used': '1', 'x-requests-last': '0'})
    f, _w = oa.fetch_odds(KEY, regions='us', session=s)
    st = f.attrs['feed_status']
    assert st['state'] == 'empty' and st['books'] == 0 and st['quotes'] == 0 and st['http_status'] == 200
    cap = ob.diag_caption(st)
    assert 'empty market' in cap and 'remaining 99' in cap and KEY not in cap


def test_diag_caption_success_and_fallback():
    cap = ob.diag_caption({'state': 'ok', 'provider': 'The Odds API', 'http_status': 200, 'books': 9,
                           'quotes': 1240, 'bookmakers': ob.DEFAULT_BOOKMAKERS,
                           'credits_remaining': '18753', 'credits_used': '1247'},
                          books=['FanDuel', 'DraftKings', 'Pinnacle'],
                          key_where='secrets: top-level ODDS_API_KEY')
    assert 'Source: The Odds API' in cap and 'HTTP 200' in cap
    assert '3 books returned' in cap and '1,240 quotes' in cap
    assert 'bookmakers (25 keys, 3 credits/event)' in cap
    assert 'used 1247' in cap and 'remaining 18753' in cap
    assert 'key from secrets: top-level ODDS_API_KEY' in cap
    assert KEY not in cap
    fb = ob.diag_caption({'state': 'empty', 'provider': 'The Odds API', 'http_status': 200, 'quotes': 0, 'books': 0},
                         used=['props'], books=['DraftKings'])
    assert 'ESPN (DraftKings fallback)' in fb and '1 book returned' in fb


def test_paid_feed_with_books_is_never_replaced_by_espn():
    s = _S()
    token = ob.scope_token(ob.feed_scope())
    api, _w = oa.fetch_odds(KEY, regions=token, session=s)
    calls = []
    q, used, notes = ob.with_espn_fallback(api, GAMES, DAY, 'Anytime goal (Yes)', 'Automatic API',
                                           lambda: calls.append('props') or [],
                                           lambda: calls.append('lines') or (pd.DataFrame(), None), now=NOW)
    assert used == [] and calls == [] and q is api
    rows = ob.build_rows(ob.normalize(q, GAMES, DAY, now=NOW)[0])
    assert rows and set(rows[0]['prices']) >= {'FanDuel', 'DraftKings', 'Pinnacle'}


def test_odds_tab_shows_diag_and_default_scope_wiring():
    tab = open('tabs/odds.py', encoding='utf-8').read()
    assert 'diag_caption(' in tab and 'diag=_obd_diag' in tab
    app = open('app.py', encoding='utf-8').read()
    fn = app[app.index('def np_odds_regions'):app.index('_np_regions=np_odds_regions()')]
    assert 'ODDS_API_BOOKMAKERS' in fn and 'feed_scope(' in fn and 'scope_token(' in fn


def test_headers_pass_through_the_quote_cache():
    s = _S()
    cache = QuoteCache()
    token = ob.scope_token(ob.feed_scope())
    f, _w = cache.get(lambda k, **kw: oa.fetch_odds(k, session=s, **{x: v for x, v in kw.items() if x != 'event_cache'}),
                      KEY, token, 'player_goal_scorer_anytime')
    st = f.attrs['feed_status']
    assert st['credits_remaining'] == '18753' and st['books'] == 3 and st.get('cached') is False
    f2, _w2 = cache.get(lambda k, **kw: (_ for _ in ()).throw(AssertionError('should be cached')),
                        KEY, token, 'player_goal_scorer_anytime')
    assert f2.attrs['feed_status']['cached'] is True and f2.attrs['feed_status']['credits_remaining'] == '18753'
