"""Odds board top section: four distinct cards in a CSS grid."""
import re

import odds_board_v61 as ob
from test_v61_odds_board import GAMES
from test_v70_odds_board_tight_cluster import _rows


def _wide_row():
    # 8pp+ gap with a tier-one book, and a non-best book far enough off to be an outlier.
    return {
        'label': 'Wide Line', 'prices': {'FanDuel': 100, 'DraftKings': 200, 'BetMGM': 110},
        'n': 3, 'market': 'Anytime goal', 'away': 'CAR', 'home': 'NYR', 'game_key': 'g1',
        'start': '', 'best': {'DraftKings'}, 'sources': {}, 'spread': 100, 'flag': 'disc',
    }


def test_all_four_cards_render_headers_and_fixture_data():
    rows = _rows() + [_wide_row()]
    h = ob.callouts_html(rows)
    for title in ('Tightest consensus', 'Shortest-priced favorite',
                  'Interesting discrepancies', 'Outliers'):
        assert f'aria-label="{title}"' in h and title in h
    assert 'Based on odds' in h
    # Tightest is Draisaitl (2¢); favorite is the shorter Panarin price.
    assert 'Leon Draisaitl' in h and 'Artemi Panarin' in h
    assert 'Wide Line' in h
    assert 'check line' not in h  # this gap is well under 25pp
    assert h.index('Tightest consensus') < h.index('Shortest-priced favorite')
    assert h.index('Interesting discrepancies') < h.index('aria-label="Outliers"')
    # All four sit in one grid so CSS can place them.
    assert 'class="obd-calls"' in h
    inner = h.split('class="obd-calls"', 1)[1]
    assert inner.count('<article ') == 4
    assert 'obd-call-list' in h and 'obd-li-name' in h
    assert 'obd-call-ico' in h


def test_empty_sections_show_none_tonight_inside_the_card():
    # Fixture rows: no interesting cluster (Panarin/Draisaitl gaps are small).
    h = ob.callouts_html(_rows())
    assert 'Interesting discrepancies' in h
    assert 'None tonight' in h
    # Tightest and favorite still use their existing empty-state copy when they have no pick,
    # but this fixture does have both, so those cards keep their data.
    assert 'Leon Draisaitl' in h and 'Based on odds' in h
    # A board with no comparable lines at all still keeps the two empty-state cards
    # plus muted Interesting / Outliers cards when callouts_html is given empty interesting
    # and a dummy one-book row (favorite can still pick it).
    solo = [{'label': 'Solo', 'prices': {'FanDuel': 150}, 'n': 1, 'market': 'Anytime goal',
             'away': 'A', 'home': 'B', 'game_key': 'g', 'start': '', 'best': set(),
             'sources': {}, 'spread': None, 'flag': ''}]
    empty = ob.callouts_html(solo, interesting=[])
    assert 'Need prices from at least two books' in empty
    assert 'None tonight' in empty
    assert empty.count('None tonight') == 2   # interesting + outliers
    assert 'Tightest consensus' in empty and 'Outliers' in empty
    # Completely empty board: omit the whole block (the tab already shows its empty state).
    assert ob.callouts_html([]) == ''
    assert ob.callouts_html([], interesting=[]) == ''


def test_callout_grid_classes_and_breakpoints():
    css = open('assets/v58.css', encoding='utf-8').read()
    # Desktop / tablet (768px and up): two columns. Mobile (under 768px): stack.
    assert re.search(r'\.v61-obd \.obd-calls\{[^}]*display:grid;[^}]*grid-template-columns:1fr 1fr', css)
    assert '@media (max-width:767px)' in css
    assert re.search(r'@media \(max-width:767px\)\{[^}]*\.obd-calls\{grid-template-columns:1fr\}', css)
    assert 'min-width:0' in css
    assert 'overflow-wrap:anywhere' in css
    # Theme tokens, not hard-coded dark-on-dark colors, for card chrome.
    for token in ('var(--line)', 'var(--glass)', 'var(--ink)', 'var(--mut)', 'var(--bg2)',
                  'var(--neon)', 'var(--ok)', 'var(--warn)', 'var(--hot)'):
        assert token in css
    assert '.obd-none' in css and '.obd-call-list' in css and '.obd-call-ico' in css


def test_check_line_and_game_scope_are_unchanged():
    prices = {'FanDuel': -110, 'DraftKings': 400}
    rows = [_wide_row(), {
        'label': 'Suspicious', 'prices': prices, 'n': 2, 'market': 'Anytime goal',
        'away': 'EDM', 'home': 'STL', 'game_key': 'edm', 'start': '', 'best': {'DraftKings'},
        'sources': {}, 'spread': 500, 'flag': 'disc',
    }]
    h_all = ob.callouts_html(rows)
    assert 'Wide Line' in h_all and 'Suspicious' in h_all and 'check line' in h_all
    only = [r for r in rows if r['game_key'] == 'edm']
    h = ob.callouts_html(only)
    assert 'Suspicious' in h and 'check line' in h
    assert 'Wide Line' not in h
