"""V6.8 PropLine provider: header auth, schema mapping, caching, budget guards, errors, and the board / Home / EdgeLab
working on PropLine-shaped data. Offline: every HTTP response below is shaped like the documented PropLine responses
(https://prop-line.com/llms-full.txt); the 429 body/headers are a real captured sample."""
from datetime import datetime, timezone
import json
import logging

import pandas as pd
import pytest
import requests

import deploy_info_v61 as di
import edgelab_prices_v60 as elp
import home_price_intel_v67 as hpi
import home_pricegap_v61 as hpg
import odds_api_v45 as oa
import odds_board_v61 as ob
import propline_api_v68 as pl
from odds_feed_cache_v60 import QuoteCache
from playbook_odds import compare_odds

K = '0123456789abcdef0123456789abcdef'   # fake, test-only
DAY = '2026-12-07'
NOW = datetime(2026, 12, 7, 17, 0, tzinfo=timezone.utc)
START = '2026-12-08T00:00:00Z'
GAMES = [{'Game ID': 2026020400, 'Away': 'CAR', 'Home': 'NYR', 'Start (UTC)': START, 'Status': 'FUT'}]
HDR = {'X-Daily-Limit': '1000', 'X-Daily-Used': '12', 'X-Daily-Remaining': '988', 'X-Daily-Reset': '1796688000',
       'RateLimit-Policy': '1000;w=86400'}
DAILY_429 = {'detail': {'error': 'daily_limit_exceeded', 'message': 'Daily limit of 1,000 requests exceeded.',
                        'current_tier': 'free', 'daily_limit': 1000, 'usage_today': 1013}}
HDR_429 = {'retry-after': '53516', 'x-daily-limit': '1000', 'x-daily-used': '1013', 'x-daily-remaining': '0',
           'x-daily-reset': '1796688000', 'ratelimit-remaining': '0'}


class R:
    def __init__(self, body=None, status=200, headers=None, bad_json=False):
        self.body, self.status_code, self.headers, self.bad = body, status, dict(HDR if headers is None else headers), bad_json

    def json(self):
        if self.bad:
            raise ValueError('nope')
        return json.loads(json.dumps(self.body))


class S:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({'url': url, 'params': dict(params or {}), 'headers': dict(headers or {})})
        r = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(r, Exception):
            raise r
        return r


def book(key, title, markets):
    return {'key': key, 'title': title, 'last_update': '2026-12-07T15:00:00Z', 'markets': markets}


def goals(*outcomes, **extra):
    return dict({'key': 'player_goals', 'last_update': '2026-12-07T15:00:00Z', 'outcomes': list(outcomes)}, **extra)


def event(books, eid='pl-1'):
    return {'id': eid, 'sport_key': 'hockey_nhl', 'home_team': 'New York Rangers', 'away_team': 'Carolina Hurricanes',
            'commence_time': START, 'live': False, 'bookmakers': books}


def slate():
    """Three books, three documented player-prop shapes, plus noise PropLine documents (Under, 2+ rung, DFS, alt line)."""
    return [event([
        book('fanduel', 'FanDuel', [goals({'name': 'Over', 'description': 'Artemi Panarin', 'point': 0.5, 'price': 150, 'player_team': 'New York Rangers'},
                                          {'name': 'Under', 'description': 'Artemi Panarin', 'point': 0.5, 'price': -200},
                                          {'name': 'Over', 'description': 'Seth Jarvis', 'point': 1.5, 'price': 900})]),
        book('draftkings', 'DraftKings', [goals({'name': '1+ Goals', 'description': 'Artemi Panarin', 'point': None, 'price': 165},
                                                {'name': '2+ Goals', 'description': 'Artemi Panarin', 'point': None, 'price': 1100},
                                                {'name': '1+ Goals', 'description': 'Seth Jarvis', 'point': None, 'price': 210})]),
        book('betmgm', 'BetMGM', [goals({'name': 'Artemi Panarin', 'description': 'Artemi Panarin', 'price': 140},
                                        {'name': 'Seth Jarvis', 'description': 'Seth Jarvis', 'price': 230})]),
        book('prizepicks', 'PrizePicks', [goals({'name': 'Over', 'description': 'Artemi Panarin', 'point': 0.5, 'price': 100})]),
        book('bovada', 'Bovada', [goals({'name': 'Over', 'description': 'Artemi Panarin', 'point': 0.5, 'price': 175},
                                        suspended_at='2026-12-07T15:30:00Z')]),
    ])]


# ------------------------------------------------------------------ header auth: key never in URL / params / logs
def test_key_sent_only_as_x_api_key_header(caplog):
    s = S(R(slate()))
    with caplog.at_level(logging.DEBUG):
        f, _w = oa.fetch_odds(f'PROPLINE_API_KEY = "{K}"', session=s)
    c = s.calls[0]
    assert c['url'] == 'https://api.prop-line.com/v1/sports/hockey_nhl/odds' and c['headers']['X-API-Key'] == K
    assert c['params'] == {'markets': 'player_goals'}
    assert K not in c['url'] and K not in json.dumps(c['params']) and K not in caplog.text
    assert K not in json.dumps(f.attrs['feed_status'], default=str)


def test_api_key_param_is_stripped_even_if_a_caller_passes_one():
    s = S(R([]))
    pl.request(s, '/sports', {'apiKey': K, 'api_key': K, 'markets': 'h2h'}, api_key=K)
    assert s.calls[0]['params'] == {'markets': 'h2h'}


def test_errors_never_echo_the_key():
    body = {'detail': {'error': 'invalid_api_key', 'message': f'key {K} is not valid'}}
    with pytest.raises(pl.OddsFeedError) as e:
        pl.request(S(R(body, 401, headers={})), '/sports', None, api_key=K)
    assert K not in str(e.value) and K not in json.dumps(e.value.status, default=str)


# ------------------------------------------------------------------ schema mapping
def test_three_prop_shapes_map_to_the_app_schema_and_noise_is_dropped():
    f, w = oa.fetch_odds(K, session=S(R(slate())))
    assert not w and list(f.columns) == ob.COLUMNS
    assert set(f['market']) == {'player_goal_scorer_anytime'} and set(f['selection']) == {'Yes'} and set(f['line']) == {''}
    got = sorted(zip(f['player'], f['sportsbook'], f['american_odds']))
    assert got == [('Artemi Panarin', 'BetMGM', 140), ('Artemi Panarin', 'DraftKings', 165), ('Artemi Panarin', 'FanDuel', 150),
                   ('Seth Jarvis', 'BetMGM', 230), ('Seth Jarvis', 'DraftKings', 210)]     # no Under, 2+, 1.5, DFS, suspended
    assert set(f['source']) == {'PropLine'} and set(f['home_team']) == {'New York Rangers'}
    st = f.attrs['feed_status']
    assert st['provider'] == 'PropLine' and st['event_requests'] == 1 and st['books'] == 3
    assert st['requests_remaining'] == '988' and st['requests_used'] == '12' and st['requests_limit'] == '1000'


def test_yes_outcome_shapes():
    assert pl.yes_outcome({'name': 'Yes', 'description': 'A B', 'price': 200}) == ('A B', 200)
    assert pl.yes_outcome({'name': 'No', 'description': 'A B', 'price': -300}) is None
    assert pl.yes_outcome({'name': 'No Goalscorer', 'price': 900}) is None
    assert pl.yes_outcome({'name': 'Over', 'description': '', 'point': 0.5, 'price': 200}) is None
    assert pl.yes_outcome({'name': 'Mika Zibanejad', 'price': 260}) == ('Mika Zibanejad', 260)


def test_game_lines_main_full_game_only():
    lines = [event([book('fanduel', 'FanDuel', [
        {'key': 'h2h', 'outcomes': [{'name': 'New York Rangers', 'price': -150}, {'name': 'Carolina Hurricanes', 'price': 128}]},
        {'key': 'spreads', 'line_type': 'main', 'outcomes': [{'name': 'New York Rangers', 'price': 150, 'point': -1.5},
                                                             {'name': 'Carolina Hurricanes', 'price': -180, 'point': 1.5}]},
        {'key': 'spreads', 'line_type': 'alternate', 'outcomes': [{'name': 'New York Rangers', 'price': 400, 'point': -2.5}]},
        {'key': 'totals', 'team': None, 'outcomes': [{'name': 'Over', 'price': -110, 'point': 6.5}, {'name': 'Under', 'price': -110, 'point': 6.5}]},
        {'key': 'totals', 'team': 'New York Rangers', 'outcomes': [{'name': 'Over', 'price': -120, 'point': 3.5}]},
        {'key': 'h2h', 'period': 'p1', 'outcomes': [{'name': 'New York Rangers', 'price': 140}]}])])]
    s = S(R(lines))
    f, _w = ob.fetch_game_lines(K, session=s)
    assert s.calls[0]['params'] == {'markets': 'h2h,spreads,totals'}
    assert sorted(f['market']) == ['h2h', 'h2h', 'spreads', 'spreads', 'totals', 'totals'] and set(f['source']) == {'PropLine'}
    assert -1.5 in [float(x) for x in f[f['market'] == 'spreads']['line']] and '3.5' not in set(f['line'])


def test_first_goal_market_name_maps_back():
    body = [event([book('fanduel', 'FanDuel', [{'key': 'player_first_goal', 'last_update': '2026-12-07T15:00:00Z',
                                                'outcomes': [{'name': 'Artemi Panarin', 'description': 'Artemi Panarin', 'price': 1000}]}])])]
    s = S(R(body))
    f, _w = oa.fetch_odds(K, markets='player_goal_scorer_first', session=s)
    assert s.calls[0]['params']['markets'] == 'player_first_goal' and list(f['market']) == ['player_goal_scorer_first']


# ------------------------------------------------------------------ 401 / 403 / 429 / empty / malformed
def test_401_names_propline_key_and_pauses_the_key():
    pool = oa.KeyPool([{'value': K, 'name': 'PROPLINE_API_KEY'}])
    s = S(R({'detail': {'error': 'invalid_api_key', 'message': 'Invalid API key'}}, 401, headers={}))
    with pytest.raises(pl.OddsFeedError) as e:
        oa.fetch_odds(K, session=s, key_pool=pool)
    assert e.value.code == 'auth' and 'PROPLINE_API_KEY' in e.value.safe_message and e.value.status['provider_error'] == 'invalid_api_key'
    with pytest.raises(pl.OddsFeedError) as e2:                     # paused: no second request
        oa.fetch_odds(K, session=s, key_pool=pool)
    assert len(s.calls) == 1 and 'paused' in e2.value.safe_message and K not in e2.value.safe_message
    assert hpi.feed_reason(e.value.safe_message, e.value.status)[0] == 'Key rejected'


def test_403_upgrade_required():
    with pytest.raises(pl.OddsFeedError) as e:
        pl.request(S(R({'detail': {'error': 'upgrade_required', 'required_tier': 'hobby'}}, 403)), '/x', None, api_key=K)
    assert e.value.code == 'auth' and 'paid plan' in e.value.safe_message
    assert hpi.feed_reason('', e.value.status)[0] == 'Needs a paid PropLine plan'
    assert '403' in ob._http_label(e.value.status)


def test_429_daily_limit_uses_retry_after_and_explains_reset():
    pool = oa.KeyPool([{'value': K}])
    s = S(R(DAILY_429, 429, headers=HDR_429))
    with pytest.raises(pl.OddsFeedError) as e:
        oa.fetch_odds(K, session=s, key_pool=pool)
    st = e.value.status
    assert e.value.code == 'quota' and st['provider_error'] == 'daily_limit_exceeded' and st['retry_after'] == 53516
    assert st['requests_remaining'] == '0' and 'resets at 00:00 UTC' in e.value.safe_message
    head, detail, kind = hpi.feed_reason(e.value.safe_message, st)
    assert head == 'PropLine daily limit reached' and kind == 'credits'
    assert pool._entries[0]['blocked_until'] - pool.clock() > 3500       # capped wait (1 h), not a 20 s retry loop
    # the shared cache holds the error for the Retry-After window (capped at 1 h) instead of re-polling
    cache = QuoteCache(clock=lambda: 0)
    with pytest.raises(pl.OddsFeedError) as e3:
        cache.get(lambda k, **kw: oa.fetch_odds(k, session=S(R(DAILY_429, 429, headers=HDR_429))), K, 'all', 'player_goal_scorer_anytime')
    assert e3.value.status['cache_seconds'] == 3600


def test_429_burst_then_retry_shortly():
    body = {'detail': {'error': 'burst_limit_exceeded', 'retry_after_seconds': 1}}
    with pytest.raises(pl.OddsFeedError) as e:
        pl.request(S(R(body, 429, headers={'Retry-After': '1', 'X-Daily-Remaining': '700'})), '/x', None, api_key=K)
    assert e.value.status['retry_after'] == 1 and hpi.feed_reason('', dict(e.value.status, retry_after_seconds=60))[2] == 'rate'


def test_empty_slate_is_an_empty_frame_cached_15_minutes():
    calls = []
    cache = QuoteCache(clock=lambda: 0)

    def fetch(k, **kw):
        calls.append(1)
        return oa.fetch_odds(k, session=S(R([])), **kw)
    f, _w = cache.get(fetch, K, 'all', 'player_goal_scorer_anytime')
    f2, _w = cache.get(fetch, K, 'all', 'player_goal_scorer_anytime')
    assert f.empty and f.attrs['feed_status']['state'] == 'empty' and f.attrs['feed_status']['cache_seconds'] == 900
    assert len(calls) == 1 and f2.attrs['feed_status']['cached'] is True


def test_missing_key_timeout_network_and_malformed():
    for key in ('', None, '   '):
        with pytest.raises(pl.OddsFeedError) as e:
            oa.fetch_odds(key, session=S(R([])))
        assert e.value.code == 'missing_key' and 'PROPLINE_API_KEY' in e.value.safe_message
    with pytest.raises(pl.OddsFeedError) as e:
        oa.fetch_odds(123, session=S(R([])))
    assert e.value.code == 'configuration'
    for exc, code in ((requests.Timeout(f'?apiKey={K}'), 'timeout'), (requests.ConnectionError(f'?apiKey={K}'), 'network')):
        with pytest.raises(pl.OddsFeedError) as e:
            oa.fetch_odds(K, session=S(exc))
        assert e.value.code == code and K not in str(e.value)
    with pytest.raises(pl.OddsFeedError) as e:
        oa.fetch_odds(K, session=S(R(bad_json=True)))
    assert e.value.code == 'malformed'
    with pytest.raises(pl.OddsFeedError) as e:
        oa.fetch_odds(K, session=S(R({'detail': 'x'}, 404)))
    assert e.value.code == 'invalid'


# ------------------------------------------------------------------ caching and budget guards
def test_healthy_answer_cached_30_minutes_one_request():
    s = S(R(slate()))
    now = [0]
    cache = QuoteCache(clock=lambda: now[0])
    fetch = lambda k, **kw: oa.fetch_odds(k, session=s, **kw)   # noqa: E731
    for _ in range(5):
        f, _w = cache.get(fetch, K, 'all', 'player_goal_scorer_anytime')
    assert len(s.calls) == 1 and f.attrs['feed_status']['cache_seconds'] == 1800
    assert K not in repr(list(cache.entries))
    now[0] = 1801
    cache.get(fetch, K, 'all', 'player_goal_scorer_anytime')
    assert len(s.calls) == 2


def test_app_budget_cap_and_reserve_block_before_any_request():
    b = pl.Budget(cap=2, reserve=0)
    s = S(R([]))
    pl.request(s, '/x', None, api_key=K, budget=b)
    pl.request(s, '/x', None, api_key=K, budget=b)
    with pytest.raises(pl.OddsFeedError) as e:
        pl.request(s, '/x', None, api_key=K, budget=b)
    assert len(s.calls) == 2 and e.value.code == 'quota' and e.value.status['provider_error'] == 'budget_guard'
    assert hpi.feed_reason(e.value.safe_message, e.value.status)[0] == 'Daily request budget reached'
    assert 'daily request budget' in ob._http_label(e.value.status)
    r = pl.Budget(cap=100, reserve=150)
    pl.request(S(R([], headers=dict(HDR, **{'X-Daily-Remaining': '150'}))), '/x', None, api_key=K, budget=r)
    with pytest.raises(pl.OddsFeedError):
        r.check()                                          # 150 - 1 < reserve 150


def test_budget_rolls_over_at_utc_midnight():
    t = [datetime(2026, 12, 7, 23, 59, tzinfo=timezone.utc).timestamp()]
    b = pl.Budget(cap=1, reserve=0, clock=lambda: t[0])
    b.note({})
    with pytest.raises(pl.OddsFeedError):
        b.check()
    t[0] += 120
    b.check()


def test_budget_guard_does_not_mark_the_key_rejected():
    pool = oa.KeyPool([{'value': K}])
    b = pl.Budget(cap=1, reserve=0)
    b.note({})
    with pytest.raises(pl.OddsFeedError):
        oa.fetch_odds(K, session=S(R([])), key_pool=pool, budget=b)
    assert pool.pick() is not None


def test_workflow_budget_persists_across_runs(tmp_path):
    path = tmp_path / 'propline' / 'budget.json'
    b1 = pl.WorkflowBudget(path=path, cap=2, reserve=0)
    pl.request(S(R([])), '/x', None, api_key=K, budget=b1)
    data = json.loads(path.read_text())
    assert data['used'] == 1 and data['remaining'] == 988 and K not in path.read_text()
    b2 = pl.WorkflowBudget(path=path, cap=2, reserve=0)
    pl.request(S(R([])), '/x', None, api_key=K, budget=b2)
    with pytest.raises(pl.OddsFeedError):
        pl.WorkflowBudget(path=path, cap=2, reserve=0).check()


def test_sports_list_endpoint():
    s = S(R([{'key': 'hockey_nhl', 'title': 'NHL', 'active': True}, {'key': 'baseball_mlb', 'title': 'MLB', 'active': False}, 'junk']))
    sports, use = pl.fetch_sports(K, session=s)
    assert s.calls[0]['url'].endswith('/v1/sports') and s.calls[0]['headers']['X-API-Key'] == K
    assert sports[0] == {'key': 'hockey_nhl', 'title': 'NHL', 'active': True} and len(sports) == 2 and use['requests_remaining'] == '988'


# ------------------------------------------------------------------ status line
def test_status_line_shows_source_and_requests_never_the_key():
    f, _w = oa.fetch_odds(K, session=S(R(slate())))
    cap = ob.diag_caption(f.attrs['feed_status'], key_where='secrets: top-level PROPLINE_API_KEY')
    assert cap.startswith('Source: PropLine · HTTP 200') and '3 books returned' in cap
    assert 'requests today: used 12, remaining 988 of 1000' in cap and K not in cap
    assert 'PROPLINE_API_KEY not found' in ob.diag_caption({'state': 'missing_key'})
    pool = oa.KeyPool([{'value': K, 'name': 'PROPLINE_API_KEY'}])
    oa.fetch_odds(K, session=S(R(slate())), key_pool=pool)
    line = oa.key_status_text(pool.public_status())
    assert line == 'PropLine key (PROPLINE_API_KEY): requests today: used 12, remaining 988 of 1000' and K not in line


# ------------------------------------------------------------------ board, Home, EdgeLab on PropLine-shaped data
def test_board_colour_coding_and_all_games_default_with_propline_quotes():
    f, _w = oa.fetch_odds(K, session=S(R(slate())))
    rows = ob.build_rows(ob.normalize(f, GAMES, DAY, now=NOW)[0])
    pan = next(r for r in rows if r['label'] == 'Artemi Panarin')
    assert pan['prices'] == {'FanDuel': 150, 'DraftKings': 165, 'BetMGM': 140} and pan['best'] == {'DraftKings'}
    h = ob.table_html(rows, ob.books(rows))
    assert 'DraftKings' in h and 'FanDuel' in h and 'BetMGM' in h and 'PrizePicks' not in h
    assert ob.filter_rows(rows) == rows                    # default = every game, no pre-game filter


def test_home_price_gap_and_intel_with_propline_quotes():
    f, _w = oa.fetch_odds(K, session=S(R(slate())))
    clean, disc = compare_odds(f)
    assert not disc.empty and set(disc['best_sportsbook']) <= {'DraftKings', 'BetMGM', 'FanDuel'}
    scoped, gaps, report = hpg.scope(f, GAMES, DAY, now=NOW)
    assert report['accepted'] == 5 and not gaps.empty and set(gaps['home_team_code']) == {'NYR'}
    t, b = hpg.empty_reason('Automatic API', False, None, None, pd.DataFrame(), {}, None, False)
    assert t == 'Odds key not found' and 'PROPLINE_API_KEY' in b


def test_edgelab_prices_accept_propline_quotes():
    f, _w = oa.fetch_odds(K, session=S(R(slate())))
    results = [{'slate': {'game_id': '2026020400', 'away': 'CAR', 'home': 'NYR', 'start': START},
                'result': {'players': [{'name': 'Artemi Panarin', 'pid': 8478550, 'team': 'NYR', 'lam_game': .4, 'rate': .01,
                                        'goals': 0, 'rank': 1}], 'phase': 'pregame', 'remaining': 60}}]
    prices, rep = elp.prepare(f, results, DAY)
    assert rep['received'] == 5 and rep['accepted'] >= 3 and prices
    assert 'PROPLINE_API_KEY' in elp.STATES['missing_key']


def test_old_odds_api_is_gone_from_code_paths():
    for path in ('odds_api_v45.py', 'odds_board_v61.py', 'propline_api_v68.py', 'app.py', 'paper_log_v63.py', 'firstgoal_v60.py',
                 'deploy_info_v61.py', '.github/workflows/precompute.yml'):
        src = open(path, encoding='utf-8').read()
        assert 'the-odds-api.com' not in src and 'secrets.ODDS_API_KEY' not in src and 'PAID_ODDS_API_KEY' not in src, path
    wf = open('.github/workflows/precompute.yml', encoding='utf-8').read()
    assert wf.count('PROPLINE_API_KEY: ${{ secrets.PROPLINE_API_KEY }}') == 2
    app = open('app.py', encoding='utf-8').read()
    assert 'budget=_pl.APP_BUDGET' in app and 'PROPLINE_BOOKMAKERS' in app
    tab = open('tabs/odds.py', encoding='utf-8').read()
    assert 'diag_caption(' in tab and 'diag=_obd_diag' in tab
    assert di.CODE_MARK == 'v6.8 PropLine odds'


# ------------------------------------------------------------------ no user-facing reference to the retired key name
def test_no_non_test_python_file_mentions_the_retired_odds_key_in_a_message():
    """Fails if any shipped .py file has a string literal that names ODDS_API_KEY / PAID_ODDS_API_KEY / THE_ODDS_API or
    points users at the-odds-api.com. Live 'not configured' / 'add key' messages must say PROPLINE_API_KEY."""
    import ast
    import pathlib
    import re
    bad_name = re.compile(r'(?i)(?<![A-Za-z0-9_])(?:PAID_)?(?:THE_)?ODDS_API(?:_KEY)?(?![A-Za-z0-9_])|the-odds-api', re.I)
    hits = []
    for path in sorted(pathlib.Path('.').rglob('*.py')):
        parts = path.parts
        if path.name.startswith('test_') or path.name == 'conftest.py' or any(p.startswith('.') or p in ('lp_venv', 'venv', 'node_modules', '__pycache__') for p in parts):
            continue
        tree = ast.parse(path.read_text(encoding='utf-8'))
        docs = {id(n.body[0].value) for n in ast.walk(tree)
                if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                text = node.value
                if text.startswith('(?i)'):          # the legacy-note rewrite pattern in paper_log_v63 is a regex, not a message
                    continue
                if bad_name.search(text):
                    hits.append(f'{path}:{node.lineno}: {text[:80]!r}')
    assert not hits, 'retired odds key name in user-facing strings:\n' + '\n'.join(hits)


def test_every_missing_key_message_names_propline_api_key():
    import paper_log_v63 as plog
    assert 'PROPLINE_API_KEY' in pl.missing_key_help({}, environ={})
    assert 'PROPLINE_API_KEY' in open('tabs/home.py', encoding='utf-8').read().split('No odds feed configured', 1)[1][:80]
    assert 'PROPLINE_API_KEY' in elp.STATES['missing_key'] and 'PROPLINE_API_KEY' in ob.diag_caption({'state': 'missing_key'})
    assert plog._legacy_note('no ODDS_API_KEY in the workflow; ESPN DraftKings fallback') == \
        'no PROPLINE_API_KEY in the workflow; ESPN DraftKings fallback'



def test_extreme_novig_yes_is_quarantined_before_consumers():
    data = [event([
        book('novig', 'Novig', [goals({'name':'Yes','description':'Lucas Mercuri','price':-3233})]),
        book('fanduel', 'FanDuel', [goals({'name':'Yes','description':'Lucas Mercuri','price':500})]),
        book('draftkings', 'DraftKings', [goals({'name':'Yes','description':'Lucas Mercuri','price':350})]),
    ])]
    frame, warnings = oa.fetch_odds(K, session=S(R(data)))
    assert len(frame) == 2
    assert set(frame['american_odds']) == {350,500}
    assert frame.attrs['feed_status']['issues']['quarantined_anytime_quotes'] == 1
    assert any('quarantined' in w for w in warnings)
