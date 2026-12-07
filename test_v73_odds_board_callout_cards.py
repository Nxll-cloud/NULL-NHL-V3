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
    assert h.index('Where books agree') < h.index('Tightest consensus')
    assert h.index('Tightest consensus') < h.index('Shortest-priced favorite')
    assert h.index('Shortest-priced favorite') < h.index('Where they disagree in a way worth a look')
    assert h.index('Where they disagree in a way worth a look') < h.index('Interesting discrepancies')
    assert h.index('Interesting discrepancies') < h.index('Single books far off the pack')
    assert h.index('Single books far off the pack') < h.index('aria-label="Outliers"')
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
    assert 'Where books agree' in empty and 'Where they disagree in a way worth a look' in empty
    assert 'Single books far off the pack' in empty
    assert 'None tonight' in empty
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


def test_table_has_full_board_lead_and_flag_wrapper():
    h = ob.table_html(_rows() + [_wide_row()], ob.books(_rows() + [_wide_row()]))
    assert 'The full board.' in h
    assert h.index('aria-label="Outliers"') < h.index('The full board.')
    assert 'class="obd-flags"' in h
    assert 'obd-tightmark">Tight</span>' in h
    assert 'class="obd-spark"' in h
    assert 'Based on odds' in h


def test_edge_flag_css_is_width_aware_and_13px_minimum():
    css = open('assets/v58.css', encoding='utf-8').read()
    assert 'container-type:inline-size' in css
    assert 'container-name:obd-sticky' in css
    assert '@container obd-sticky (max-width:168px)' in css
    assert '.v61-obd .obd-flags{display:flex;flex-wrap:wrap' in css
    assert 'font-size:max(13px,.8125rem)' in css
    # Price-cell labels wrap under the American odds instead of clipping.
    assert '.v61-obd .obd-t td.best,.v61-obd .obd-t td.amber,.v61-obd .obd-t td.red{white-space:normal' in css
    assert '.v61-obd .obd-int,.v61-obd .obd-out{grid-column:1/-1}' in css
    # Tightest + favorite stay side by side at 768px+; lists stack in reading order.
    assert re.search(r'\.v61-obd \.obd-calls\{[^}]*grid-template-columns:1fr 1fr', css)


def test_card_symbols_and_legend_chips():
    """🎯 on Tightest consensus, ⭐ on Shortest-priced favorite; both in the legend; emoji is decorative."""
    rows = _rows()
    h = ob.callouts_html(rows)
    assert 'Tightest consensus' in h and 'Shortest-priced favorite' in h
    assert 'Based on odds' in h
    # Decorative emoji are aria-hidden; heading text and aria-labels stay text-only.
    assert 'aria-label="Tightest consensus"' in h
    assert 'aria-label="Shortest-priced favorite"' in h
    assert 'aria-label="🎯' not in h and 'aria-label="⭐' not in h
    assert re.search(r'<span class="obd-sym" aria-hidden="true">🎯</span>Tightest consensus', h)
    assert re.search(r'<span class="obd-sym" aria-hidden="true">⭐</span>Shortest-priced favorite', h)
    # Empty cards keep the same heading symbols.
    one = [{**rows[0], 'prices': {'FanDuel': 150}, 'n': 1, 'best': {'FanDuel'}, 'spread': 0}]
    empty = ob.callouts_html(one)
    assert empty.count('aria-hidden="true">🎯</span>Tightest consensus') == 1
    assert empty.count('aria-hidden="true">⭐</span>Shortest-priced favorite') == 1
    assert 'Based on odds' in empty
    board = ob.table_html(rows, ob.books(rows), include_callouts=False)
    assert 'obd-k obd-cons' in board and 'obd-k obd-fav' in board
    assert re.search(r'<span class="obd-sym" aria-hidden="true">🎯</span> Tightest consensus', board)
    assert re.search(r'<span class="obd-sym" aria-hidden="true">⭐</span> Shortest-priced favorite', board)
    assert 'Tightest consensus is the line whose books agree most closely' in board
    assert 'Shortest-priced favorite is the shortest-priced player on the board, based on odds' in board
    # No new symbols on grid player rows (only the existing ⚡ when a line is notable)
    body = board.split('<tbody>', 1)[-1]
    assert '🎯' not in body and '⭐' not in body
    css = open('assets/v58.css', encoding='utf-8').read()
    assert '.v61-obd .obd-sym{flex:0 0 auto' in css
    assert '.obd-sym' in css and 'font-size:max(13px,.8125rem)' in css
    assert '.obd-leg{display:flex;flex-wrap:wrap' in css
