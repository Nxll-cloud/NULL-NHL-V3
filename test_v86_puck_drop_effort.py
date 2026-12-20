"""V8.6 puck-drop overlaps: Effort Meter on each overlap card (reuses recent_sog). Offline, fixture-only."""
import re
from pathlib import Path

import pytest

import puck_drop_overlaps as pdo
import recent_sog as rs

HERE = Path(__file__).resolve().parent
DAY = '2026-12-20'
START = '2026-12-20T23:30:00Z'


def G(*shots, goals=None):
    goals = goals or [0] * len(shots)
    return [{'date': f'2026-12-{i + 1:02d}', 'opp': 'BOS', 'home_road': 'H', 'shots': s, 'goals': g}
            for i, (s, g) in enumerate(zip(shots, goals))]


class St:
    def __init__(self, multi=False):
        self.html, self.caps, self.multi = [], [], multi

    def subheader(self, *a, **k): pass
    def caption(self, t, *a, **k): self.caps.append(t)
    def info(self, *a, **k): pass
    def selectbox(self, label, options, **k): return options[0]
    def checkbox(self, *a, **k): return self.multi
    def markdown(self, h, **k): self.html.append(h)


class UI:
    @staticmethod
    def top_picks_per_team(groups, mp): return {}
    @staticmethod
    def model_p_from_results(r): return {}
    @staticmethod
    def pick_ranks(x): return {}
    @staticmethod
    def _pkey(p): return p['player_id']


def _clock_num():
    _, c = pdo.clock(DAY, START)
    return c[0]


def _player(pid, name, team='OTT'):
    return {'player': name, 'player_id': pid, 'team': team, 'values': {}, 'life_path': [_clock_num()], 'jersey': None}


def _board(players):
    g = {'away': 'OTT', 'home': 'BOS', 'start': START, 'arena': 'Arena', 'arena_values': {}}
    return [{'game': g, 'all_players': players}]


class Board:
    def __init__(self, players): self.p = players
    def slate_boards(self, targets): return _board(self.p)


def render(players, **kw):
    st = St()
    pdo.render(st, DAY, ['x'], {}, Board(players), UI, [], **kw)
    return ''.join(st.html)


PLAYERS = lambda: [_player('11', 'Alpha Heat'), _player('12', 'Bravo Steady'), _player('13', 'Charlie Cold'), _player('14', 'Delta None')]
RECENT = {'games': {'11': G(3, 2, 3, 4, 3), '12': G(2, 2, 3, 2, 2), '13': G(1, 2, 0, 1, 1), '14': None},
          'season': {'11': 82 / 37, '12': 2.3, '13': 2.0, '14': 1.0}}


def test_cards_render_effort_meter_all_four_states():
    h = render(PLAYERS(), recent=RECENT)
    assert h.count('class="npr-effort') == 4
    for cls, label in [('em-heat', 'Heating Up'), ('em-steady', 'Steady'), ('em-cool', 'Cooling Off'), ('em-none', 'No trend')]:
        assert cls in h and label in h
    # gauge + sparkline + tier pill are all present, inside the card
    for part in ('em-gauge', 'em-spark', 'em-pill'):
        assert h.count(part) >= 4
    assert h.count('class="pdo-card') == 4
    # the meter is the same markup the Numbers rows use
    assert rs.meter_html(RECENT['games']['11'], RECENT['season']['11']) in h


def test_same_threshold_logic_as_numbers():
    for pid in ('11', '12', '13', '14'):
        tier = rs.compute_effort_meter(RECENT['games'][pid], RECENT['season'][pid])['tier']
        assert f'<div class="npr-effort em-{tier}"' in rs.pdo_meter_html(pid, RECENT)
    assert 'em-heat' in rs.pdo_meter_html('11', RECENT) and 'data-sog="3,2,3,4,3"' in rs.pdo_meter_html('11', RECENT)


def test_no_trend_when_recent_unavailable():
    assert 'em-none' in rs.pdo_meter_html('99', {'games': {}, 'season': {}})         # unknown player
    h = render(PLAYERS(), recent={'games': {}, 'season': {}})
    assert h.count('class="npr-effort em-none') == 4 and 'No trend' in h and 'Heating Up' not in h


def test_callable_provider_gets_shown_ids_once_and_failures_are_harmless():
    calls = []
    def provider(ids):
        calls.append(list(ids)); return RECENT
    h = render(PLAYERS(), recent=provider)
    assert len(calls) == 1 and sorted(calls[0]) == ['11', '12', '13', '14'] and 'Heating Up' in h
    def boom(ids): raise RuntimeError('feed down')
    assert render(PLAYERS(), recent=boom) == render(PLAYERS())      # falls back to the unchanged section
    assert render(PLAYERS(), recent=lambda ids: 'junk').count('em-none') >= 4


def test_default_is_backward_compatible_and_has_no_meter():
    base = render(PLAYERS())
    assert 'npr-effort' not in base and 'class="pdo-card' in base
    st = St()
    pdo.render(st, DAY, ['x'], {}, Board(PLAYERS()), UI, [])     # old 7-arg call still works
    assert ''.join(st.html) == base


def test_matching_scores_order_and_counts_unchanged():
    base = render(PLAYERS())
    new = render(PLAYERS(), recent=RECENT)

    def strip(h):
        return re.sub(r'<div class="npr-effort.*?</span></div>', '', h)

    assert strip(new) == base
    names = lambda h: re.findall(r'<div class="pdo-name"><span>([^<]+)', h)
    assert names(new) == names(base) and len(names(new)) == 4
    assert re.findall(r'pdo-line pdo-\w+">([^<]+)', new) == re.findall(r'pdo-line pdo-\w+">([^<]+)', base)
    # a non-matching player is still excluded when recent data exists for them
    pl = PLAYERS() + [dict(_player('15', 'Echo Nomatch'), life_path=[])]
    rec = {'games': {'15': G(9, 9, 9)}, 'season': {'15': 1.0}}
    assert 'Echo Nomatch' not in render(pl, recent=rec)


def test_effort_budget_caps_meters_not_cards(monkeypatch):
    monkeypatch.setattr(pdo, 'MAX_EFFORT', 2)
    h = render(PLAYERS(), recent=RECENT)
    assert h.count('class="pdo-card') == 4 and h.count('class="npr-effort') == 2


def test_prefetch_shares_cache_with_numbers_rows():
    calls = []
    payload = {'gameLog': [{'gameDate': f'2026-12-{d:02d}', 'opponentAbbrev': 'BOS', 'homeRoadFlag': 'H', 'shots': 3, 'goals': 0} for d in range(1, 8)]}

    class R:
        status_code = 200
        def json(self): return payload
        def raise_for_status(self): pass

    def getter(url, **k):
        calls.append(url); return R()

    cache = rs._Cache()
    rank = [{'Player ID': 8482116, 'Season SOG/G': 2.22}]
    a = rs.prefetch(['8482116'], rank, '20262027', DAY, getter=getter, cache=cache)
    n = len(calls)
    b = rs.fetch_recent_sog_batch(['8482116'], '20262027', DAY, getter=getter, cache=cache)   # By Game rows later: cache hit
    assert len(calls) == n and b == a['games'] and a['season'] == {'8482116': 2.22}
    assert rs.season_map(None) == {} and rs.season_map([{'Player ID': 1}]) in ({'1': None}, {})


def test_wiring_and_css_scope():
    src = (HERE / 'tabs' / 'numbers.py').read_text()
    assert 'recent=_pdo_recent' in src and '_pdo_rs.prefetch(' in src
    css = (HERE / 'assets' / 'v58.css').read_text()
    mob = (HERE / 'assets' / 'mobile.css').read_text()
    assert '.pdo .npr-effort' in css and '.pdo .em-pill' in css and '.pdo .em-pill' in mob
    assert '<' not in css and '<' not in mob
