"""V8.0 round-2 load-time regressions (real-browser speed pass): shared DataFrame attrs, content-keyed memos
(compare_odds, quotes_from_odds_api, slate_targets), the memoized timestamp parser and the jersey surname-skip
shortcut all return exactly what the uncached / original code returned. Fixtures only, no network."""
import copy
import pickle

import pandas as pd
import pytest

import edgelab_prices_v60 as elp
import memo_v79
import odds_board_v61 as board
import odds_scorers_v59 as oddsc
import player_targets_v49 as pt
import playbook_odds as po
from frame_attrs_v79 import SharedAttr, share, share_attrs


# ---------------------------------------------------------------- SharedAttr
def test_shared_attr_is_a_plain_dict_with_cheap_copies():
    src = {'a': 1, ('e', 'p'): -120}
    s = share(src)
    assert isinstance(s, SharedAttr) and isinstance(s, dict)
    assert s == src and dict(s) == src and s.get('a') == 1 and s.get('zz', 5) == 5
    assert copy.copy(s) is s and copy.deepcopy(s) is s
    assert share(s) is s
    assert share(None) is None and share([1]) == [1]
    back = pickle.loads(pickle.dumps(s))
    assert isinstance(back, SharedAttr) and back == src


def test_share_attrs_propagates_in_derived_frames_and_keeps_values():
    f = pd.DataFrame({'x': [1, 2, 3]})
    f.attrs['ev_no_prices'] = {('e', i): -100 - i for i in range(5)}
    f.attrs['feed_status'] = {'ok': True}
    f.attrs['note'] = 'plain'
    before = copy.deepcopy(dict(f.attrs))
    share_attrs(f)
    assert dict(f.attrs) == before
    assert isinstance(f.attrs['ev_no_prices'], SharedAttr) and isinstance(f.attrs['feed_status'], SharedAttr)
    for d in (f.copy(), f[f.x > 1], f.head(1), f.loc[[0]], f.reset_index()):
        assert d.attrs['ev_no_prices'] is f.attrs['ev_no_prices']
        assert d.attrs['ev_no_prices'] == before['ev_no_prices']
        assert d.attrs['note'] == 'plain'
    assert share_attrs(None) is None          # never raises
    g = pd.DataFrame({'x': [1]})
    assert share_attrs(g) is g and g.attrs == {}


# ---------------------------------------------------------------- compare_odds memo
def _quotes(n=6, shift=0):
    rows = []
    for i in range(n):
        for j, book in enumerate(['DraftKings', 'FanDuel', 'BetMGM']):
            rows.append({'player': f'Player Number{i}', 'team': 'BOS', 'market': 'player_goal_scorer_anytime',
                         'selection': 'Yes', 'sportsbook': book, 'american_odds': 200 + 10 * i + 15 * j + shift,
                         'updated_at': '2026-12-17T18:00:00Z', 'event_id': 'e1'})
    return pd.DataFrame(rows)


def _same_pair(a, b):
    for x, y in zip(a, b):
        pd.testing.assert_frame_equal(x.reset_index(drop=True), y.reset_index(drop=True))
        assert dict(x.attrs) == dict(y.attrs)


def test_compare_odds_cached_matches_uncached_and_keeps_current_attrs():
    po._COMPARE_MEMO = None
    f1 = _quotes()
    f1.attrs['feed_status'] = {'source': 'first'}
    f1.attrs['ev_no_prices'] = {('e1', 'a'): -300}
    share_attrs(f1)
    ref1 = po._compare_odds(f1)
    got1 = po.compare_odds(f1)
    got1b = po.compare_odds(f1.copy())          # same content, fresh object -> cache hit
    _same_pair(got1, ref1)
    _same_pair(got1b, ref1)
    assert po._COMPARE_MEMO.hits >= 1

    f2 = f1.copy()
    f2.attrs = {'feed_status': {'source': 'second'}, 'ev_no_prices': {('e1', 'b'): -250}}
    ref2 = po._compare_odds(f2)
    got2 = po.compare_odds(f2)
    _same_pair(got2, ref2)
    assert got2[0].attrs['feed_status'] == {'source': 'second'}
    assert got2[0].attrs['ev_no_prices'] == {('e1', 'b'): -250}
    assert po.compare_odds(f1)[0].attrs['feed_status'] == {'source': 'first'}   # earlier call's attrs untouched

    for flag in (True, False):
        _same_pair(po.compare_odds(f1, join_player_names=flag), po._compare_odds(f1, join_player_names=flag))
    f3 = _quotes(shift=7)
    _same_pair(po.compare_odds(f3), po._compare_odds(f3))


def test_compare_odds_returned_copy_is_safe_to_mutate_and_errors_pass_through():
    po._COMPARE_MEMO = None
    f = _quotes()
    a, b = po.compare_odds(f)
    a['american_odds'] = -9999
    if len(b):
        b.iloc[0, 0] = 'MUTATED'
    a2, b2 = po.compare_odds(f)
    _same_pair((a2, b2), po._compare_odds(f))
    with pytest.raises(ValueError):
        po.compare_odds(pd.DataFrame({'player': ['x']}))


# ---------------------------------------------------------------- stamp memo
def test_stamp_cached_matches_uncached():
    vals = ['2026-12-17T18:00:00Z', '2026-12-17T13:00:00-05:00', '2026-12-17 18:00:00', '2026-12-17', '', 'garbage',
            '2026-12-17T18:00:00Z']
    for v in vals:
        assert elp.stamp(v) == elp._stamp(v) and elp.stamp(v) == elp._stamp(v)
    for v in [None, float('nan'), pd.NaT, 1700000000, pd.Timestamp('2026-12-17T18:00:00Z'),
              pd.Timestamp('2026-12-17T13:00:00-05:00')]:
        try:
            exp = elp._stamp(v)
        except Exception as e:  # pragma: no cover
            exp = e
        assert elp.stamp(v) == exp or (elp.stamp(v) is None and exp is None)
    assert 0 < elp._stamp_str.cache_info().maxsize <= 16384


# ---------------------------------------------------------------- jersey surname-skip
def _old_lookup_jersey(player, team, index):   # pre-V7.9 full scan, verbatim logic
    if not index or not player:
        return None
    team = (board.hpg._team(team) or str(team or '').strip().upper())
    nkey = oddsc.norm_name(player)
    hits = []
    for e in index:
        if not e.get('nkey'):
            continue
        if e['nkey'] != nkey and not oddsc.names_alias(player, e.get('name') or ''):
            continue
        if team and e.get('team') and team != e['team']:
            continue
        hits.append(e)
    if team:
        scoped = [e for e in hits if e.get('team') == team]
        hits = scoped or []
    nums = {e['jersey'] for e in hits if e.get('jersey') is not None}
    return nums.pop() if len(nums) == 1 else None


def _entry(name, team, jersey):
    return {'name': name, 'nkey': oddsc.norm_name(name), 'team': team, 'jersey': jersey}


def test_jersey_lookup_surname_skip_matches_old_full_scan():
    index = [_entry('Mitchell Marner', 'TOR', 16), _entry('Mitch Marner Jr', 'TOR', 17), _entry('Auston Matthews', 'TOR', 34),
             _entry('Alex Ovechkin', 'WSH', 8), _entry('Alexander Ovechkin', 'WSH', 8), _entry('Tim Stützle', 'OTT', 18),
             _entry('Brady Tkachuk', 'OTT', 7), _entry('Matthew Tkachuk', 'FLA', 19), _entry('Cher', '', 1),
             _entry('Connor McDavid', 'EDM', 97), _entry('Connor McDavid', '', 97), _entry('', 'BOS', 3),
             _entry('J.T. Miller', 'NYR', 10), _entry('John Smith', 'BOS', 11), _entry('Jack Smith', 'NYR', 12)]
    players = ['Mitch Marner', 'Mitchell Marner', 'Marner', 'Auston Matthews', 'Matthews', 'Alex Ovechkin', 'Al Ovechkin',
               'Alexander Ovechkin', 'Tim Stutzle', 'Tim Stützle', 'Tkachuk', 'Brady Tkachuk', 'Matthew Tkachuk', 'Cher',
               'Connor McDavid', 'C. McDavid', 'JT Miller', 'J.T. Miller', 'John Smith', 'Jack Smith', 'Jon Smith',
               'Nobody Here', '', None]
    teams = ['TOR', 'WSH', 'OTT', 'FLA', 'EDM', 'BOS', 'NYR', '', None, 'Toronto Maple Leafs']
    for p in players:
        for t in teams:
            for idx in (index, [], None):
                assert board.lookup_jersey(p, t, idx) == _old_lookup_jersey(p, t, idx), (p, t)


# ---------------------------------------------------------------- quotes_from_odds_api memo
def _odds_frame():
    rows = []
    for i, player in enumerate(['Mitchell Marner', 'Auston Matthews', 'Nick Suzuki']):
        for book in ['DraftKings', 'FanDuel']:
            rows.append({'event_id': 'e1', 'player': player, 'team': '', 'market': 'player_goal_scorer_anytime',
                         'selection': 'Yes', 'sportsbook': book, 'american_odds': 250 + 10 * i,
                         'updated_at': '2026-12-17T18:00:00Z', 'away_team': 'Toronto Maple Leafs',
                         'home_team': 'Montreal Canadiens', 'player_id': None})
    rows.append(dict(rows[0], selection='No'))
    f = pd.DataFrame(rows)
    from odds_api_v45 import ev_quote_key
    f.attrs['ev_no_prices'] = {ev_quote_key(rows[0]): -320}
    share_attrs(f)
    return f


_IDX = {'full': {'toronto maple leafs': 'TOR', 'montreal canadiens': 'MTL'},
        'game_of': {'TOR': 'TOR @ MTL', 'MTL': 'TOR @ MTL'}, 'people': {}}


def test_quotes_from_odds_api_cached_matches_uncached_and_is_copy_safe():
    oddsc._QUOTES_MEMO = None
    f = _odds_frame()
    ref = oddsc._quotes_from_odds_api(f, _IDX)
    assert ref
    assert oddsc.quotes_from_odds_api(f, _IDX) == ref
    got = oddsc.quotes_from_odds_api(f.copy(), dict(_IDX))
    assert got == ref and oddsc._QUOTES_MEMO.hits >= 1
    got[0]['player'] = 'MUTATED'
    got[0]['extra'] = {'nested': [1]}
    got.clear()
    assert oddsc.quotes_from_odds_api(f, _IDX) == ref
    # different ev_no_prices metadata -> different key
    f2 = f.copy()
    from odds_api_v45 import ev_quote_key
    f2.attrs = {'ev_no_prices': {ev_quote_key(f.iloc[0].to_dict()): -999}}
    assert oddsc.quotes_from_odds_api(f2, _IDX) == oddsc._quotes_from_odds_api(f2, _IDX)
    # different idx -> recomputed identically
    idx2 = dict(_IDX, game_of={'TOR': 'OTHER', 'MTL': 'OTHER'})
    assert oddsc.quotes_from_odds_api(f, idx2) == oddsc._quotes_from_odds_api(f, idx2)
    assert oddsc.quotes_from_odds_api(None, _IDX) == [] and oddsc.quotes_from_odds_api(f.iloc[0:0], _IDX) == []
    # unhashable idx falls back safely
    idx3 = dict(_IDX, weird={1, 2})
    try:
        exp = oddsc._quotes_from_odds_api(f, idx3)
    except Exception as e:
        with pytest.raises(type(e)):
            oddsc.quotes_from_odds_api(f, idx3)
    else:
        assert oddsc.quotes_from_odds_api(f, idx3) == exp


# ---------------------------------------------------------------- slate_targets memo
def _slate():
    from numerology_v48 import analyze_game
    games = [analyze_game({'Away': a, 'Home': h, 'Venue': 'TD Garden'}, '2026-10-22', {a: a, h: h})
             for a, h in [('BOS', 'NSH'), ('TOR', 'MTL')]]
    rows = pd.DataFrame([{'Player': f'P{i} Last{i}', 'Team': t, 'Player ID': i, 'V3.2 Adjusted Index': i % 7, 'Jersey': i}
                         for i, t in enumerate(['BOS', 'NSH', 'TOR', 'MTL'] * 4)])
    return games, rows


def test_slate_targets_cached_matches_uncached_and_is_copy_safe():
    pt._SLATE_MEMO = None
    games, rows = _slate()
    ref = pt._slate_targets(games, rows, '2026-10-22')
    assert pt.slate_targets(games, rows, '2026-10-22') == ref
    got = pt.slate_targets(copy.deepcopy(games), rows.copy(), '2026-10-22')
    assert got == ref and pt._SLATE_MEMO.hits >= 1
    got[0]['away_targets'].clear()
    got[0]['game']['mutated'] = True
    got.append('x')
    assert pt.slate_targets(games, rows, '2026-10-22') == ref
    # changed inputs recompute
    g2 = copy.deepcopy(games)
    g2[0]['away'] = 'XXX'
    assert pt.slate_targets(g2, rows, '2026-10-22') == pt._slate_targets(g2, rows, '2026-10-22')
    r2 = rows.copy()
    r2.loc[0, 'Player'] = 'Zed Quux'
    assert pt.slate_targets(games, r2, '2026-10-22') == pt._slate_targets(games, r2, '2026-10-22')
    assert pt.slate_targets(games, rows, '2026-10-23') == pt._slate_targets(games, rows, '2026-10-23')


def test_slate_targets_unhashable_analyses_fall_back_uncached():
    games, rows = _slate()
    for bad_val in (object(), pd.DataFrame({'a': [1]}), pd.Timestamp('2026-01-01')):
        pt._SLATE_MEMO = None
        bad = copy.deepcopy(games)
        bad[0]['weird'] = bad_val
        exp = pt._slate_targets(bad, rows, '2026-10-22')
        assert pt.slate_targets(bad, rows, '2026-10-22') == exp
        assert pt.slate_targets(bad, rows, '2026-10-22') == exp
        assert pt._SLATE_MEMO.hits == 0 and pt._SLATE_MEMO.misses == 0 and len(pt._SLATE_MEMO.data) == 0


# ---------------------------------------------------------------- memo_v79 bounds
def test_memo_v79_size_limit_and_lru_eviction():
    m = memo_v79.Memo(size=3)
    calls = []

    def compute(k):
        calls.append(k)
        return {'k': k, 'lst': [k]}

    for k in ('a', 'b', 'c'):
        m.get(k, lambda k=k: compute(k))
    m.get('a', lambda: compute('a'))            # hit, a becomes most recent
    m.get('d', lambda: compute('d'))            # evicts b
    assert list(m.data) == ['c', 'a', 'd'] and len(m.data) == 3
    m.get('b', lambda: compute('b'))            # recomputed, evicts c
    assert calls == ['a', 'b', 'c', 'd', 'b'] and len(m.data) <= 3
    for i in range(50):
        m.get(f'k{i}', lambda i=i: compute(i))
    assert len(m.data) == 3
    m.clear()
    assert len(m.data) == 0


def test_memo_v79_none_key_bypasses_and_returns_copies():
    m = memo_v79.Memo(size=2)
    n = []
    for key in (None, ('x', None)):
        m.get(key, lambda: n.append(1) or [1])
        m.get(key, lambda: n.append(1) or [1])
    assert len(n) == 4 and len(m.data) == 0
    a = m.get('k', lambda: {'l': [1]})
    a['l'].append(2)
    assert m.get('k', lambda: {'l': [0]}) == {'l': [1]}
    df = pd.DataFrame({'a': [1]})
    pair = memo_v79.clone_frames((df, df))
    pair[0].loc[0, 'a'] = 5
    assert df.loc[0, 'a'] == 1 and pair[1].loc[0, 'a'] == 1


def test_memo_v79_digests():
    a = pd.DataFrame({'x': [1, 2], 'y': ['p', 'q']})
    assert memo_v79.frame_digest(a) == memo_v79.frame_digest(a.copy())
    b = a.copy()
    b.loc[0, 'x'] = 9
    assert memo_v79.frame_digest(a) != memo_v79.frame_digest(b)
    a.attrs['z'] = 1
    c = a.copy()
    assert memo_v79.frame_digest(a) == memo_v79.frame_digest(c)   # attrs are not part of the digest
    assert memo_v79.frame_digest([1]) is None
    assert memo_v79.value_digest({'b': 1, 'a': [1, 2]}) == memo_v79.value_digest({'a': [1, 2], 'b': 1})
    assert memo_v79.value_digest({'a': object()}) is None
    assert memo_v79.value_digest(object()) is None


def test_app_memos_are_bounded():
    po._COMPARE_MEMO = None
    oddsc._QUOTES_MEMO = None
    pt._SLATE_MEMO = None
    for s in range(12):
        po.compare_odds(_quotes(shift=s))
        oddsc.quotes_from_odds_api(_odds_frame().assign(american_odds=100 + s), _IDX)
    games, rows = _slate()
    for s in range(12):
        pt.slate_targets(games, rows, f'2026-10-{s + 1:02d}')
    assert len(po._COMPARE_MEMO.data) <= 6
    assert len(oddsc._QUOTES_MEMO.data) <= 4
    assert len(pt._SLATE_MEMO.data) <= 6
