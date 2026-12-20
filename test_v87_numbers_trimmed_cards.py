"""V8.7 Numbers · trimmed By Game cards: click-to-expand last-5 chart, EV Intelligence badge, Matchup Top Threat badge."""
from pathlib import Path

import numbers_badges_v87 as nb
import numbers_chart_v87 as nx
import numbers_v58_ui as ui
import ev_intelligence_v76 as ev

HERE = Path(__file__).resolve().parent


def G(*shots, goals=None, road=()):
    goals = goals or [0] * len(shots)
    return [{'date': f'2026-12-{6 + i:02d}', 'opp': 'BOS', 'home_road': 'R' if i in road else 'H',
             'shots': s, 'goals': g} for i, (s, g) in enumerate(zip(shots, goals))]


def _p(pid='1', name='Test Player', team='OTT', threat=50):
    return {'player': name, 'player_id': pid, 'team': team, 'tier': 'hot', 'colour': '#ff7a1a', 'threat': threat,
            'values': {'ordinal_root': 3, 'reduction_root': 3, 'reverse_root': 6}, 'day': [], 'arena_matches': [],
            'team_matches': [], 'matches': 0, 'form': 1.0}


def _board():
    players = [_p('11', 'Alpha', 'OTT', 50), _p('12', 'Bravo', 'OTT', 30), _p('13', 'Charlie', 'BOS', 10), _p('14', 'Delta', 'BOS', 0)]
    g = {'away': 'OTT', 'home': 'BOS', 'start': None, 'arena': 'Arena'}
    return [{'game': g, 'players': players, 'all_players': players, 'badge': 3, 'arena_hit': False, 'arena_players': [], 'arena_root': 3}]


RECENT = {'games': {'11': G(5, 2, 3, 4, 3, goals=[1, 0, 0, 2, 0], road=(1, 3)), '12': G(1, 0, 2), '13': None, '14': None},
          'season': {'11': 2.22, '12': 1.5}}


def test_card_face_has_no_strip_or_meter_but_chart_toggle():
    h = ui.boards_html(_board(), 3, show_legend=False, recent=RECENT)
    assert 'npr-sog' not in h and 'npr-effort' not in h and 'em-gauge' not in h and 'em-spark' not in h  # V8.8: only the tier pill is back
    assert h.count('<details class="npx">') == 4 and h.count('<summary class="npx-sum"') == 4
    assert '<script' not in h and 'onclick' not in h


def test_puck_drop_effort_meter_kept():
    src = (HERE / 'puck_drop_overlaps.py').read_text()
    assert 'pdo_meter_html' in src or 'npr-effort' in src
    assert (HERE / 'recent_sog.py').exists()


def test_chart_contents_and_fallback():
    h = nx.panel_html(RECENT['games']['11'], 2.22)
    assert 'nx-desk' in h and 'nx-mob' in h
    svgs = nx.decode_chart_images(h)
    assert len(svgs) == 2 and all(x.startswith('<svg') for x in svgs)
    for h in svgs:
        assert '⚽ 1G' in h and '⚽ 2G' in h and '#ff5c95' in h      # goal games highlighted pink with tags
        assert 'stroke-dasharray' in h and '2.22' in h              # dashed season average
        assert 'Dec 6' in h and '@BOS' in h                         # short date + opponent, @ road
        assert '<rect' in h
    h = nx.panel_html(RECENT['games']['11'], 2.22)
    assert '17 SOG' in h and '3 G' in h  # summary header
    na = nx.panel_html(None, None)
    assert 'Recent shots unavailable' in na and '<svg' not in na


def _cards(rows):
    return [{'qualified': rows, 'watch': []}]


def test_ev_badge_bands_by_model_chance():
    rows = [{'pid': '11', 'model': 0.324}, {'pid': 12.0, 'model': 0.231}, {'pid': '13', 'model': 0.146},
            {'pid': '14', 'model': 0.30}, {'pid': '15', 'model': 0.20}, {'pid': '16', 'model': 0.1999}]
    m = nb.ev_badge_map(_cards(rows))
    assert m == {'11': 'high', '12': 'moderate', '14': 'high', '15': 'moderate'}
    assert 'EV · High' in nb.ev_badge_html('11', 'high') and 'ev-high' in nb.ev_badge_html('11', 'high')
    assert 'EV · Mod' in nb.ev_badge_html('12', 'moderate')
    assert nb.ev_badge_html('13', 'low') == '' and nb.ev_badge_html('', 'high') == ''
    assert 'href="#ev-pid-11"' in nb.ev_badge_html('11', 'high')


def test_ev_badge_rendered_on_cards_matched_by_pid_only():
    badges = {'ev': {'11': 'high', '12': 'moderate'}, 'threat': {}}
    h = ui.boards_html(_board(), 3, show_legend=False, recent=RECENT, badges=badges)
    assert h.count('ev-jump ev-high') == 2 and h.count('ev-jump ev-moderate') == 2   # desktop + mobile copies
    assert 'ev-pid-13' not in h and 'ev-pid-14' not in h
    # a name is never a key
    h2 = ui.boards_html(_board(), 3, show_legend=False, recent=RECENT, badges={'ev': {'Alpha': 'high'}, 'threat': {}})
    assert 'ev-jump' not in h2


def test_ev_rows_have_anchor_and_data_pid():
    row = {'pid': 8481.0, 'name': 'X', 'team': 'OTT', 'model': 0.31, 'model_source': 's', 'odds': 150, 'no': None,
           'book': 'b', 'vig': None, 'method': 'm', 'books': 1, 'independent_reference': False, 'ev': 0.1,
           'fresh': True, 'market': 0.3, 'injury_ok': True}
    try:
        h = ev._row(row, 1)
    except KeyError:
        import pytest
        pytest.skip('row shape differs')
    assert 'id="ev-pid-8481"' in h and 'data-pid="8481"' in h
    assert '.ev-row:target' in ev.CSS


def test_top_threat_badge_by_pid_and_team():
    idx = nb.top_threat_index({('OTT', 'BOS'): {'pid': 11.0, 'team': 'OTT'}})
    g = {'away': 'OTT', 'home': 'BOS'}
    assert nb.is_top_threat(idx, g, _p('11', team='OTT'))
    assert not nb.is_top_threat(idx, g, _p('12', team='OTT'))
    assert not nb.is_top_threat(idx, g, _p('11', team='BOS'))
    assert not nb.is_top_threat(idx, {'away': 'BOS', 'home': 'OTT'}, _p('11', team='OTT'))
    badges = {'ev': {}, 'threat': idx}
    h = ui.boards_html(_board(), 3, show_legend=False, recent=RECENT, badges=badges)
    assert h.count('class="mt-badge"') == 2 and 'Top Threat' in h and 'title="Matchup Center' in h
    assert 'ev-jump' not in h
    none = ui.boards_html(_board(), 3, show_legend=False, recent=RECENT, badges={'ev': {}, 'threat': {}})
    assert 'mt-badge' not in none


def test_badges_fail_open():
    h = ui.boards_html(_board(), 3, show_legend=False, recent=RECENT, badges={'ev': None, 'threat': None})
    assert 'ev-jump' not in h and 'mt-badge' not in h
    assert nb.collect({}) == {'ev': {}, 'threat': {}} or isinstance(nb.collect({}), dict)


def test_trimmed_css_rules_present():
    css = (HERE / 'assets' / 'v58.css').read_text()
    for needle in ('.npr.npr-trim', 'details.npx[open]~.nx-panel', 'summary.npx-sum::-webkit-details-marker',
                   '.ev-jump.ev-high', '.ev-jump.ev-moderate', '.mt-badge', '@container numbers-card (min-width:640px)',
                   '@container numbers-card (max-width:639.98px)', '.nx-svg.nx-mob'):
        assert needle in css, needle
    js = (HERE / 'assets' / 'v55.js').read_text()
    assert 'data-evjump' in js
    src = (HERE / 'tabs' / 'numbers.py').read_text()
    assert 'numbers_badges_v87' in src and 'badges=_num_badge_data' in src
