"""Section boxes at the top of the odds board, and per-game 🎯 / ⭐ row marks in the live render path."""
import re

import pandas as pd

import odds_board_v61 as ob
import v55_ui as v5
from test_v61_odds_board import DAY, GAMES, NOW, q
from test_v70_odds_board_tight_cluster import _rows
from test_v73_odds_board_callout_cards import _wide_row


def _id(r):
    return (r.get('game_key') or '', r.get('label') or '', r.get('market') or '')


def test_callouts_are_three_bordered_sections_with_headers():
    rows = _rows() + [_wide_row()]
    h = ob.callouts_html(rows, market='Anytime goal')
    assert h.startswith('<div class="v61-obd obd-callwrap">')
    for kind, title in (
        ('agree', 'Where books agree'),
        ('disc', 'Where they disagree in a way worth a look'),
        ('out', 'Single books far off the pack'),
    ):
        assert f'class="obd-sec obd-sec-{kind}"' in h
        assert f'aria-label="{title}"' in h
        assert f'<h3 class="obd-lead">{title} · Anytime goal.</h3>' in h
    # Agree holds the two cards side by side; disc/out hold the lists.
    agree = h.split('obd-sec-agree', 1)[1].split('obd-sec-disc', 1)[0]
    assert 'aria-label="Tightest consensus"' in agree and 'aria-label="Shortest-priced favorite"' in agree
    assert 'class="obd-calls"' in agree
    assert 'aria-label="Interesting discrepancies"' not in agree
    disc = h.split('obd-sec-disc', 1)[1].split('obd-sec-out', 1)[0]
    assert 'Interesting discrepancies' in disc and 'Tightest consensus' not in disc
    out = h.split('obd-sec-out', 1)[1]
    assert 'aria-label="Outliers"' in out and 'Interesting discrepancies' not in out
    # Reading order: agree pair, then discrepancies, then outliers.
    assert h.index('obd-sec-agree') < h.index('obd-sec-disc') < h.index('obd-sec-out')
    css = open('assets/v58.css', encoding='utf-8').read()
    assert re.search(r'\.v61-obd \.obd-sec\{[^}]*border:1px solid var\(--line\)', css)
    assert '.v61-obd .obd-calls{display:grid;grid-template-columns:1fr 1fr' in css
    assert '@media (max-width:767px){.v61-obd .obd-calls{grid-template-columns:1fr}' in css


def test_per_game_marks_one_of_each_and_ties_are_deterministic():
    # Two games. CAR: Panarin is tighter (4 books, 40¢ spread vs Jarvis wide). Favorite is the shorter price.
    # EDM: only Draisaitl with 2 books (tight-ish). A 1-book line in a third game gets ⭐ but no 🎯.
    rows, _ = ob.normalize(pd.DataFrame([
        q('FanDuel', 300, player='Artemi Panarin'), q('DraftKings', 340, player='Artemi Panarin'),
        q('BetMGM', 325, player='Artemi Panarin'), q('Fanatics', 320, player='Artemi Panarin'),
        q('FanDuel', 200, player='Seth Jarvis'), q('DraftKings', 400, player='Seth Jarvis'),
        q('FanDuel', 500, player='Leon Draisaitl', away='EDM', home='STL'),
        q('Fanatics', 502, player='Leon Draisaitl', away='EDM', home='STL'),
    ]), GAMES, DAY, now=NOW)
    built = ob.build_rows(rows)
    marks = ob.per_game_marks(built)
    by_game = {}
    for r in built:
        by_game.setdefault(r['game_key'], []).append(r)
    # At most one 🎯 and one ⭐ per game.
    for gk, group in by_game.items():
        cons = [r for r in group if 'cons' in marks.get(_id(r), ())]
        fav = [r for r in group if 'fav' in marks.get(_id(r), ())]
        assert len(cons) <= 1 and len(fav) <= 1
    pan = next(r for r in built if r['label'] == 'Artemi Panarin')
    jar = next(r for r in built if r['label'] == 'Seth Jarvis')
    dra = next(r for r in built if r['label'] == 'Leon Draisaitl')
    assert 'cons' in marks[_id(pan)]          # tighter 40¢ / 4 books vs Jarvis
    assert 'cons' not in marks.get(_id(jar), ())
    assert 'cons' in marks[_id(dra)]
    # A solo 1-book game: favorite can still pick it; no 🎯.
    solo = {'label': 'Only One', 'prices': {'FanDuel': 250}, 'n': 1, 'market': 'Anytime goal',
            'away': 'BOS', 'home': 'TOR', 'game_key': 'g3', 'start': '', 'best': {'FanDuel'},
            'sources': {}, 'spread': None, 'flag': '', 'state': 'pre'}
    sm = ob.per_game_marks([solo])
    assert sm[_id(solo)] == {'fav'}

    # Ties for tightest: same spread and book count, earlier start then label wins (same as the card).
    a = {**pan, 'label': 'Alpha', 'game_key': 'tie', 'start': '2026-11-22T17:00:00Z', 'spread': 10, 'n': 3,
         'prices': {'FanDuel': 300, 'DraftKings': 310, 'BetMGM': 305}, 'market': 'Anytime goal'}
    b = {**pan, 'label': 'Beta', 'game_key': 'tie', 'start': '2026-11-22T17:00:00Z', 'spread': 10, 'n': 3,
         'prices': {'FanDuel': 300, 'DraftKings': 310, 'BetMGM': 305}, 'market': 'Anytime goal'}
    tied = ob.per_game_marks([b, a])  # input order must not matter
    assert 'cons' in tied[_id(a)] and 'cons' not in tied.get(_id(b), ())
    assert ob.per_game_marks([a, b]) == tied


def test_anytime_and_first_goal_marks_stay_separate():
    at = {'label': 'Artemi Panarin', 'prices': {'FanDuel': 300, 'DraftKings': 340, 'BetMGM': 325},
          'n': 3, 'market': 'Anytime goal', 'away': 'CAR', 'home': 'NYR', 'game_key': 'g1',
          'start': '', 'best': {'DraftKings'}, 'sources': {}, 'spread': 40, 'flag': 'disc', 'state': 'pre'}
    fg = {'label': 'Artemi Panarin', 'prices': {'FanDuel': 900, 'DraftKings': 950, 'BetMGM': 925},
          'n': 3, 'market': 'First goal', 'away': 'CAR', 'home': 'NYR', 'game_key': 'g1',
          'start': '', 'best': {'DraftKings'}, 'sources': {}, 'spread': 50, 'flag': '', 'state': 'pre'}
    other_fg = {'label': 'Seth Jarvis', 'prices': {'FanDuel': 350, 'DraftKings': 900},
                'n': 2, 'market': 'First goal', 'away': 'CAR', 'home': 'NYR', 'game_key': 'g1',
                'start': '', 'best': {'DraftKings'}, 'sources': {}, 'spread': 550, 'flag': 'disc', 'state': 'pre'}
    marks = ob.per_game_marks([at, fg, other_fg])
    # Same player, two markets: each market gets its own 🎯 / ⭐.
    assert 'cons' in marks[_id(at)] and 'cons' in marks[_id(fg)]
    assert 'fav' in marks[_id(at)] or 'fav' in marks[_id(fg)] or 'fav' in marks[_id(other_fg)]
    # First-goal favorite is the shorter first-goal price (Panarin +900 vs Jarvis +350 → Jarvis).
    assert 'fav' in marks[_id(other_fg)]
    assert 'fav' in marks[_id(at)]   # only Anytime row in that market
    assert 'cons' not in marks.get(_id(other_fg), ())


def test_grid_rows_render_marks_in_fixed_order_for_both_markets():
    # Build mixed Anytime + First goal rows for one player and a wide first-goal line.
    both = pd.concat([
        pd.DataFrame([
            q('FanDuel', 300, player='Artemi Panarin'), q('DraftKings', 340, player='Artemi Panarin'),
            q('BetMGM', 325, player='Artemi Panarin'),
            q('FanDuel', 900, player='Artemi Panarin', market='player_goal_scorer_first'),
            q('DraftKings', 950, player='Artemi Panarin', market='player_goal_scorer_first'),
            q('BetMGM', 925, player='Artemi Panarin', market='player_goal_scorer_first'),
            q('FanDuel', 350, player='Seth Jarvis', market='player_goal_scorer_first'),
            q('DraftKings', 900, player='Seth Jarvis', market='player_goal_scorer_first'),
            q('BetMGM', 700, player='Seth Jarvis', market='player_goal_scorer_first'),
        ]),
    ], ignore_index=True)
    at = ob.build_rows(ob.normalize(both, GAMES, DAY, now=NOW, market_filter=ob.ANYTIME_GOAL)[0])
    fg = ob.build_rows(ob.normalize(both, GAMES, DAY, now=NOW, market_filter=ob.FIRST_GOAL)[0])
    h_at = ob.table_html(at, ob.books(at), include_callouts=False, market='Anytime goal')
    h_fg = ob.table_html(fg, ob.books(fg), include_callouts=False, market='First goal scorer')
    # 🎯 and ⭐ appear on player rows for both markets, after the name (and jersey if any), before Tight.
    for h, rows in ((h_at, at), (h_fg, fg)):
        body = h.split('<tbody>', 1)[-1]
        assert 'class="obd-row-cons"' in body and 'class="obd-row-fav"' in body
        assert body.index('obd-name') < body.index('obd-rowmarks')
        if 'obd-jn' in body:
            assert body.index('obd-jn') < body.index('obd-rowmarks')
        if 'obd-flags' in body and 'obd-tightmark' in body:
            assert body.index('obd-rowmarks') < body.index('obd-flags')
    assert '🎯 Tightest consensus is the line whose books agree most closely in that game' in h_at
    assert 'First goal scorer' in h_fg and 'Anytime goal' in h_at
    # ⚡ stays available on a notable first-goal row (Jarvis).
    assert 'class="obd-spark"' in h_fg


def test_sections_and_row_marks_render_in_the_live_html_block_path():
    """Same wrap + page CSS injection as tabs/odds.py html_block / stylesheet(), not a bare harness fragment."""
    rows = ob.build_rows(ob.normalize(pd.DataFrame([
        q('FanDuel', 300, player='Artemi Panarin'), q('DraftKings', 340, player='Artemi Panarin'),
        q('BetMGM', 325, player='Artemi Panarin'),
        q('FanDuel', 200, player='Seth Jarvis'), q('DraftKings', 400, player='Seth Jarvis'), q('BetMGM', 220, player='Seth Jarvis'),
    ]), GAMES, DAY, now=NOW)[0])
    calls = ob.callouts_html(rows)
    table = ob.table_html(rows, ob.books(rows), include_callouts=False)
    wrapped_calls = v5.wrap(calls, 'dark', 'v61-obdw')
    wrapped_table = v5.wrap(table, 'dark', 'v61-obdw')
    css = v5.design_css('dark')          # what app.py injects via ui.stylesheet()
    # Live wrapper is outside the fragment; the fragment still carries .v61-obd so scoped rules match.
    assert 'class="v55 v55-app v61-obdw"' in wrapped_calls
    assert 'class="v61-obd obd-callwrap"' in wrapped_calls
    assert 'class="obd-sec obd-sec-agree"' in wrapped_calls
    assert re.search(r'\.v61-obd \.obd-sec\{[^}]*border:1px solid var\(--line\)', css)
    assert re.search(r'\.v61-obd \.obd-row-cons', css)
    assert re.search(r'\.v61-obd \.obd-name\{[^}]*text-overflow:ellipsis', css)
    assert 'class="obd-row-cons"' in wrapped_table and 'class="obd-row-fav"' in wrapped_table
    # Selectors scoped under .v61-obd actually match the live-wrapped markup.
    assert re.search(r'class="v61-obd[^"]*".*class="obd-sec obd-sec-agree"', wrapped_calls, re.S)
    assert re.search(r'class="v55 v55-app v61-obdw".*class="obd-row-cons"', wrapped_table, re.S)
    # Cell CSS is untouched by this change: still the existing price-box rules.
    assert '.v61-obd .obd-t td.best,.v61-obd .obd-t td.amber,.v61-obd .obd-t td.red{white-space:normal' in css
