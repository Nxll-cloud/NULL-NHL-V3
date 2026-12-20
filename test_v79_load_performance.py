"""V7.9 load-time regressions: identical outputs from the memoized name parsers, parallel goalie logs and the
cross-goalie play-by-play warm-up, plus the Storylines wait that no longer blocks every rerun. Fixtures only, no network."""
import team_names   # V8.4: canonical team abbreviations / names
import re
import threading
from pathlib import Path

import edgelab_prices_v60 as elp
import goalie_pos_v59 as gp
import goalie_weak_v59 as gw
import odds_scorers_v59 as oddsc
from test_v69_goalie_board import G, _getter, _log, _pbp, _shots

HERE = Path(__file__).resolve().parent


def _old_team(value):   # the pre-V7.9 linear scan, verbatim
    key = elp.name_key(value).replace(' ', '')
    for code, full in elp.TEAM_NAMES.items():
        if key in (elp.name_key(code).replace(' ', ''), elp.name_key(full).replace(' ', '')):
            return code
    return ''


def test_team_index_matches_old_linear_scan():
    values = list(elp.TEAM_NAMES) + list(elp.TEAM_NAMES.values())
    values += [v.lower() for v in values] + [v.upper() + '  ' for v in values]
    values += ['', ' ', 'nan', None, 3.0, float('nan'), 'Montréal Canadiens', 'St. Louis Blues', 'Utah', 'Nowhere FC', 'NYR ']
    for v in values:
        assert elp.team(v) == (_old_team(v) or team_names.canonical_abbr(v)), v   # V8.4: the shared table adds city / alias spellings


def test_name_key_memo_is_identical_and_bounded():
    for v in ['Tim Stützle', 'J.T. Miller', '  Mitch Marner ', 'NaN', 'unknown', '', 'Zach Werenski (CBJ)']:
        assert elp.name_key(v) == elp._name_key_str.__wrapped__(v)
    for v in [None, 7, 2.5, float('nan'), ['x'], {'a': 1}]:
        assert elp.name_key(v) == ''          # non-strings: same '' as before, never an unhashable error
    assert 0 < elp._name_key_str.cache_info().maxsize <= 16384


def test_name_parsers_memo_identical_for_strings_and_non_strings():
    names = ['Horvat, Bo (NYI)', 'Nathan MacKinnon (COL) #29', 'J. T. Miller', 'Mitchell Marner', 'Elias Pettersson #40',
             'Smith, Jr.', 'Brandt Clark', 'Tim Stützle', 'Nick (Nick)', '', '   ']
    for n in names:
        assert oddsc.parse_name_suffix(n) == oddsc._parse_name_suffix(n)
        assert oddsc.norm_name(n) == oddsc._norm_name(n)
        assert oddsc.norm_name(n) == oddsc.norm_name(n)          # cached second call
    for n in [None, 0, 12, float('nan')]:
        assert oddsc.norm_name(n) == oddsc._norm_name(n)
        assert oddsc.parse_name_suffix(n) == oddsc._parse_name_suffix(n)
    assert oddsc.names_alias('Mitch Marner', 'Mitchell Marner') and not oddsc.names_alias('Mitch Marner', 'Mitch Martin')
    for fn in (oddsc._norm_name_str, oddsc._parse_name_suffix_str):
        assert 0 < fn.cache_info().maxsize <= 16384


def _logs():
    return {(20242025, 2): [_log(2024020001, '2025-01-03', 'MTL')],
            (20252026, 2): [_log(2025020001, '2025-11-03', 'MTL'), _log(2025020300, '2025-12-03', 'BOS')],
            (20252026, 3): [_log(2025030111, '2026-04-25', 'TOR')],
            (20262027, 2): [_log(2026020010, '2026-10-10', 'TOR'), _log(2026020099, '2026-10-30', 'MTL')]}


def _pbps():
    return {2025020001: _pbp(2025020001, _shots((11, 2, 4)), 8, 'MTL'),
            2025020300: _pbp(2025020300, _shots((11, 1, 4)), 6, 'BOS'),
            2025030111: _pbp(2025030111, _shots((12, 1, 1)), 10, 'TOR'),
            2026020010: _pbp(2026020010, _shots((11, 1, 2)), 10, 'TOR')}


def test_parallel_goalie_logs_same_games_and_order_as_serial(tmp_path):
    a = gw.goalie_games(G, '2026-10-24', 20262027, _getter(_logs(), {}), root=tmp_path / 'a', workers=1)
    b = gw.goalie_games(G, '2026-10-24', 20262027, _getter(_logs(), {}), root=tmp_path / 'b', workers=6)
    assert a == b and [g['game_id'] for g in b[0]] == [2024020001, 2025020001, 2025020300, 2025030111, 2026020010]
    calls = []
    c = gw.goalie_games(G, '2026-10-24', 20262027, _getter(_logs(), {}, calls), root=tmp_path / 'b')
    assert c == b and calls == []                     # second call is served from disk

    def flaky(url, timeout=None):
        if '/20232024/' in url or '/20252026/3' in url:
            raise ConnectionError('offline')
        return _getter(_logs(), {})(url, timeout)
    s = gw.goalie_games(G, '2026-10-24', 20262027, flaky, root=tmp_path / 's', workers=1)
    p = gw.goalie_games(G, '2026-10-24', 20262027, flaky, root=tmp_path / 'p', workers=6)
    assert s == p and len(p[1]) == 3 and p[1][0].startswith(f'game log {G} 20232024/2')


def test_prefetch_warms_the_same_disk_cache_once_per_game(tmp_path):
    g2 = G + 1
    fresh = gp.load(G, '2026-10-24', 20262027, _getter(_logs(), _pbps()), root=tmp_path / 'ref_p', gweak_root=tmp_path / 'ref_w')
    gp._WARMED.clear()
    calls, lock = [], threading.Lock()
    base = _getter(_logs(), _pbps())

    def get(url, timeout=None):
        with lock:
            calls.append(url)
        return base(url, timeout)
    n = gp.prefetch([G, str(g2), f'{G}.0', None, 'x'], '2026-10-24', 20262027, get, root=tmp_path / 'p', gweak_root=tmp_path / 'w')
    pbp = [u for u in calls if 'play-by-play' in u]
    assert n == 4 and len(pbp) == 4 == len(set(pbp))  # union of both goalies' window games, each fetched once
    assert not any('2024020001' in u for u in calls)  # outside the 2-season window, exactly as load()

    def down(url, timeout=None):
        raise AssertionError('load() after prefetch must not touch the network: ' + url)
    warm = gp.load(G, '2026-10-24', 20262027, down, root=tmp_path / 'p', gweak_root=tmp_path / 'w')
    for k in ('split', 'games', 'games_listed', 'shooters', 'teams', 'detail_games', 'window', 'errors'):
        assert warm[k] == fresh[k], k
    calls.clear()
    assert gp.prefetch([G, g2], '2026-10-24', 20262027, get, root=tmp_path / 'p', gweak_root=tmp_path / 'w') == 0 and calls == []
    assert gp.prefetch([G + 5], '2026-10-24', 20262027, lambda *a, **k: 1 / 0, root=tmp_path / 'x', gweak_root=tmp_path / 'y') == 0
    assert gp.prefetch(None, '2026-10-24', 20262027, down) == 0
    gp._WARMED.update({(i, 'd', 's'): True for i in range(gp._WARMED_CAP + 5)})
    gp.prefetch([G + 9], '2026-10-24', 20262027, base, root=tmp_path / 'z', gweak_root=tmp_path / 'zw')
    assert len(gp._WARMED) <= gp._WARMED_CAP + 1      # bounded process memo
    gp._WARMED.clear()


def test_tabs_warm_goalies_and_storylines_wait_only_for_a_just_started_build():
    home = (HERE / 'tabs' / 'home.py').read_text(encoding='utf-8')
    matchup = (HERE / 'tabs' / 'matchup.py').read_text(encoding='utf-8')
    assert home.index('gpos.prefetch(') < home.index('gweak.home_markers(') < home.index('gpos.home_marks(')
    assert matchup.index('gpos.prefetch(') < matchup.index('_v59_pmark(_goalie),_mc_meta')
    story = (HERE / 'tabs' / 'storylines.py').read_text(encoding='utf-8')
    assert '_sl_job._t.join(timeout=1.5)' not in story and '_sl_job._t.join(timeout=_sl_wait)' in story
    assert re.search(r"_sl_wait=1\.5 if .* else max\(0\.0,1\.5-\(_sl_time\.time\(\)-_sl_started\)\)", story)


def test_storylines_rerun_does_not_block_on_a_long_running_build(monkeypatch, tmp_path):
    import sys
    import time
    from types import SimpleNamespace
    import storylines_v58 as slx
    from v54_testkit import run_app
    joins = []
    job = SimpleNamespace(running=True, error=None, result=None, done=3, total=90, started=time.time() - 60,
                          _t=SimpleNamespace(join=lambda **kw: joins.append(kw)))
    monkeypatch.setitem(sys.modules, '_np_module_mtimes', SimpleNamespace(seen={}, last=0))
    monkeypatch.setattr(slx, 'job_for', lambda *a, **k: job)
    app = run_app(monkeypatch, tmp_path)
    assert not app.exception and joins == []         # started a minute ago: no 1.5 s wait on this run
    job.started = time.time()
    app.run()
    assert not app.exception and joins and 0 < joins[-1]['timeout'] <= 1.5
