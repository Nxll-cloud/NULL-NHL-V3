"""V5.6 offline AppTests: pregame prior, live (real captured PBP), final, DEMO replay, Matchup Center goalies,
Numbers 'By Game' and Edge Flags. Every HTTP call is faked; the live feeds come from real captured fixtures."""
import json
import re
import sys
from datetime import date
from types import SimpleNamespace

import pytest

from v54_testkit import HERE, run_app, markdown

F = HERE / 'test_fixtures_v56'
TABS = {'home': '🏠 Home', 'mc': '🎯 Matchup Center', 'numbers': '🔮 Numbers', 'nextgoal': '⏱ Live Next Goal', 'edgeflags': '🚩 Edge Flags'}
EXTRA = json.loads((F / 'slate_extra_2026020164.json').read_text())['games']


def _tab(at, key):
    return next(t for t in at.tabs if t.label == TABS[key])   # at.tabs also lists nested tabs, so match by label


def _md(block):
    return ' '.join([m.value for m in block.markdown] + [h.value for h in block.get('html')])


@pytest.fixture(scope='module')
def mp():
    m = pytest.MonkeyPatch()
    yield m
    m.undo()


@pytest.fixture(scope='module')
def pregame(mp, tmp_path_factory):
    # Keep the offline snapshot mock in place even after a source file was edited.
    mp.setitem(sys.modules, '_np_module_mtimes', SimpleNamespace(seen={}, last=0))
    return run_app(mp, tmp_path_factory.mktemp('pre'), session={'playbook_v42_date': date(2026, 10, 22)})


@pytest.fixture(scope='module')
def live(mp, tmp_path_factory):
    return run_app(mp, tmp_path_factory.mktemp('live'), extra_games=EXTRA,
                   pbp_files={'score.json': F / 'score_20261022_live.json', '2026020164.json': F / 'pbp_live_2026020164.json',
                              '2026020154.json': F / 'pbp_2026020154.json'})


def test_pregame_prior(pregame):
    assert not pregame.exception
    ng = _md(_tab(pregame, 'nextgoal'))
    assert 'PREGAME PRIOR' in ng and 'NSH @ BOS' in ng
    assert 'ngp-wrap' in ng and 'pregame prior' in ng.lower()


def test_demo_replay_labelled_and_steps(pregame):
    # V5.9: the replay is a fallback; with every real game pregame it shows under the (empty) Live filter
    pregame.session_state['v56_ng_filter'] = 'Live'
    pregame.run()
    ng = _md(_tab(pregame, 'nextgoal'))
    assert 'DEMO replay' in ng and 'MIN @ CGY' in ng and '2026020162' in ng
    step = pregame.session_state['v56_demo_step']
    pregame.button(key='v56_demo_next').click().run()
    assert not pregame.exception
    assert pregame.session_state['v56_demo_step'] == step + 1
    assert 'vs previous replay step' in _md(_tab(pregame, 'nextgoal'))
    pregame.button(key='v56_demo_first').click().run()
    assert pregame.session_state['v56_demo_step'] == 0
    pregame.session_state['v56_ng_filter'] = 'All'
    pregame.run()


def test_live_game_from_real_pbp(live):
    assert not live.exception
    ng = _md(_tab(live, 'nextgoal'))
    assert 'UTA' in ng and 'SEA' in ng and 'LIVE' in ng and 'P2' in ng
    assert 'vs pregame prior' in ng          # first sight of a live game compares with the pregame prior
    home = _md(_tab(live, 'home'))
    assert 'lstrip' not in home              # V5.9: live strip moved off Home ...
    tab = _tab(live, 'nextgoal')
    first = ([h.value for h in tab.get('html')] or [''])[0]
    sec = first.split('<script', 1)[0]       # the shared v55.js handler text mentions data-ngtab; check the strip markup only
    assert 'class="lstrip' in sec and 'data-ngtab' not in sec and 'ngjump' not in sec   # ... to Live Next Goal, no tap-jump
    # order on the tab: the 'Live Next Goal' banner first, then the strip (tab children in render order)
    kids = [tab.children[k] for k in sorted(tab.children)]
    vals = [getattr(c, 'value', '') or '' for c in kids]
    i_banner = next(i for i, v in enumerate(vals) if isinstance(v, str) and 'NULL’S PLAYBOOK · LIVE' in v)
    # The strip now lives in a replaceable container so fragment updates cannot leave it stale.
    def contains_strip(c):
        if 'class="lstrip' in str(getattr(c, 'value', '')):
            return True
        return any(contains_strip(x) for x in getattr(c, 'children', {}).values())
    i_strip = next(i for i, c in enumerate(kids) if contains_strip(c))
    assert i_banner == 0 and i_strip == 1, (i_banner, i_strip)


def test_live_nextgoal_defaults_to_all_skaters_with_sog(live):
    tab = _tab(live, 'nextgoal')
    control = tab.select_slider(key='v56_ng_top')
    assert control.value == 'All skaters'
    panel = next(h.value for h in tab.get('html') if 'data-ng="ng-2026020164-' in h.value)
    rows = re.findall(r'data-ng="ng-2026020164-(\d+)".*?<span class="ngs ng-sog"><em>(\d+)</em>', panel)
    assert len(rows) == 36
    assert len({pid for pid, _ in rows}) == len(rows)
    assert any(shots == '0' for _, shots in rows) and any(int(shots) > 0 for _, shots in rows)
    control.set_value(5).run()
    panel = next(h.value for h in _tab(live, 'nextgoal').get('html') if 'data-ng="ng-2026020164-' in h.value)
    assert panel.count('data-ng="ng-2026020164-') == 5
    live.select_slider(key='v56_ng_top').set_value('All skaters').run()


def test_final_game(live):
    ng = _md(_tab(live, 'nextgoal'))
    assert 'Final' in ng and 'no further goal is possible' in ng
    home = _md(_tab(live, 'home'))
    assert 'class="scr"' in home             # board tiles carry scores


def test_matchup_center_goalies_threats_and_toggle(live):
    mcx = _md(_tab(live, 'mc'))
    assert 'Goalies: Goals Allowed &amp; Tonight’s Threats' in mcx and 'Goalie vs opposing threats' in mcx
    assert 'gtgrid' in mcx and 'since 20' in mcx
    assert live.toggle(key='v56_mc_sort_flag') is not None
    live.toggle(key='v56_mc_sort_flag').set_value(True).run()
    assert not live.exception


def test_numbers_by_game_default_and_old_views_intact(pregame):
    nums = _md(_tab(pregame, 'numbers'))
    assert 'nbgrid' in nums and 'nleg' in nums
    pregame.selectbox(key='v48_view').set_value('Games').run()
    assert not pregame.exception and 'np-num-match' in _md(_tab(pregame, 'numbers'))


def test_edge_flags_demo_without_key(pregame):
    ef = _md(_tab(pregame, 'edgeflags'))
    assert 'efgrid' in ef and 'DEMO opening lines' in ef


def test_home_hero_uses_official_game_state(live):
    import re
    home = _md(_tab(live, 'home'))
    hero = re.search(r'<section class="hero.*?</section>', home, re.S)
    assert hero and 'when done' in hero.group(0) and 'Live now' not in hero.group(0)   # featured game is FINAL in the score fixture
