"""V7.0 full-grid Tight flags: every close cluster is marked; every book column stays visible."""
import re

import odds_board_v61 as ob
from test_v61_odds_board import DAY, GAMES, NOW, _quotes


def _rows(now=NOW):
    return ob.build_rows(ob.normalize(_quotes(), GAMES, DAY, now=now)[0])


def test_tight_cluster_constant_and_implied_prob():
    assert ob.TIGHT_CLUSTER == (3, 0.05)
    # American implied probability (raw, with vig).
    assert abs(ob.implied_prob(-110) - 110 / 210) < 1e-12
    assert abs(ob.implied_prob(100) - 0.5) < 1e-12
    assert abs(ob.implied_prob(400) - 0.2) < 1e-12
    assert ob.implied_prob(None) is None and ob.implied_prob(50) is None


def test_is_tight_cluster_needs_three_books_ties_and_longshots():
    # Two books, even if they agree or sit 20 cents apart, is never Tight.
    assert ob.is_tight_cluster({'A': -110, 'B': -110}) is False
    assert ob.is_tight_cluster({'A': -110, 'B': -130}) is False
    assert ob.is_tight_cluster({'A': 200}) is False
    assert ob.is_tight_cluster({}) is False
    # Three identical prices: Tight.
    assert ob.is_tight_cluster({'A': -110, 'B': -110, 'C': -110}) is True
    # About 20 cents near even money, 3 books: Tight (4.1pp < 5pp).
    assert ob.spread_cents([-110, -120, -130]) == 20
    assert ob.is_tight_cluster({'A': -110, 'B': -120, 'C': -130}) is True
    # A clearly loose even-money line is not Tight.
    assert ob.is_tight_cluster({'A': -110, 'B': -150, 'C': 130}) is False
    # Longshots: a large cent spread can still be Tight when implied probabilities sit close.
    # +400 / +450 / +480 = 80 cents, but only ~2.8pp.
    assert ob.spread_cents([400, 450, 480]) == 80
    assert ob.is_tight_cluster({'A': 400, 'B': 450, 'C': 480}) is True
    # Longshots that actually disagree in probability are not Tight.
    assert ob.is_tight_cluster({'A': 400, 'B': 700, 'C': 900}) is False
    # Invalid / missing prices are ignored; two valid books is not enough.
    assert ob.is_tight_cluster({'A': 150, 'B': 150, 'C': None, 'D': 'x'}) is False
    assert ob.is_tight_cluster({'A': 150, 'B': 155, 'C': 160, 'D': None}) is True


def test_full_grid_renders_every_book_column_on_every_row():
    rows = _rows()
    cols = ob.books(rows)
    assert cols == ['FanDuel', 'DraftKings', 'BetMGM', 'Caesars', 'Fanatics']
    h = ob.table_html(rows, cols)
    # Every book is a header, in that order; no column is omitted just because it is not Best or an outlier.
    headers = re.findall(r'<th class="obd-b">([^<]+)</th>', h)
    assert headers == cols
    bodies = re.findall(r'<tr class="obd-r[^"]*">(.*?)</tr>', h)
    assert len(bodies) == len(rows) >= 2
    for body, row in zip(bodies, rows):
        cells = re.findall(r'<td class="', body)
        assert len(cells) == len(cols)
        # A book with no price still gets a cell, not a dropped column.
        if any(b not in row['prices'] for b in cols):
            assert 'class="obd-na"' in body
    css = open('assets/v58.css', encoding='utf-8').read()
    assert '.v61-obd .obd-w{overflow-x:auto' in css
    assert '.v61-obd .obd-t .obd-s{position:sticky;left:0' in css
    assert 'width:max-content;min-width:100%' in css
    assert 'th.obd-b' in css and 'min-width:4.75rem' in css
    # No rule hides book columns at any breakpoint.
    assert not re.search(r'\.obd-b[^ {]*\{[^}]*display:\s*none', css)
    assert not re.search(r'\.obd-t td[^ {]*\{[^}]*display:\s*none', css)


def test_tight_badge_marks_every_close_cluster_and_is_scoped_by_game():
    rows = _rows()
    pan = next(r for r in rows if r['label'] == 'Artemi Panarin')
    dai = next(r for r in rows if r['label'] == 'Leon Draisaitl')
    # Four books, ~2.3pp even though the cent spread is 40: Tight (longshot-normalized).
    assert pan['n'] == 4 and pan['spread'] == 40
    assert ob.is_tight_cluster(pan['prices']) is True
    # Only two books: not Tight, even though flag() still calls this 'tight' for the paper log.
    assert dai['n'] == 2 and dai['flag'] == 'tight'
    assert ob.is_tight_cluster(dai['prices']) is False

    h = ob.table_html(rows, ob.books(rows))
    assert 'class="obd-k tight">Tight</span>' in h   # legend
    assert 'A Tight badge means the books on that line agree closely' in h
    # Panarin's row is tinted and badged; Draisaitl's is not.
    pan_tr = next(b for b in re.findall(r'<tr class="obd-r[^"]*">.*?</tr>', h) if 'Artemi Panarin' in b)
    dai_tr = next(b for b in re.findall(r'<tr class="obd-r[^"]*">.*?</tr>', h) if 'Leon Draisaitl' in b)
    assert 'class="obd-r' in pan_tr and 'tight' in pan_tr.split('>')[0]
    assert 'obd-tightmark">Tight</span>' in pan_tr
    assert 'obd-tightmark' not in dai_tr

    car = [r for r in rows if r['game_key'] == ob.game_key_for(GAMES, 'CAR @ NYR')]
    edm = [r for r in rows if r['game_key'] == ob.game_key_for(GAMES, 'EDM @ STL')]
    h_car = ob.table_html(car, ob.books(car))
    h_edm = ob.table_html(edm, ob.books(edm))
    assert 'Artemi Panarin' in h_car and 'obd-tightmark">Tight</span>' in h_car
    assert 'Leon Draisaitl' not in h_car
    assert 'Leon Draisaitl' in h_edm and 'obd-tightmark' not in h_edm
    # Top cards are still present and unchanged in role.
    assert 'Tightest consensus' in h and 'Shortest-priced favorite' in h and 'Based on odds' in h
    assert 'Tightest consensus' in h_car and 'Tightest consensus' in h_edm


def test_tight_only_filter_uses_cluster_rule_not_the_five_cent_flag():
    rows = _rows()
    assert ob.FLAG_FILTERS == ('All', 'Discrepancy', 'Tight only', 'BetMGM +333')
    # New UI filter: only the 3+ book probability cluster (Panarin), not the 2-book 2¢ line.
    assert [r['label'] for r in ob.filter_rows(rows, 'Tight only')] == ['Artemi Panarin']
    # Game scope still applies.
    car = ob.game_key_for(GAMES, 'CAR @ NYR')
    edm = ob.game_key_for(GAMES, 'EDM @ STL')
    assert [r['label'] for r in ob.filter_rows(rows, 'Tight only', game_key=car)] == ['Artemi Panarin']
    assert ob.filter_rows(rows, 'Tight only', game_key=edm) == []
    # Legacy 'Tight' filter (flag() / 5 cents / 2 books) is unchanged.
    assert [r['label'] for r in ob.filter_rows(rows, 'Tight')] == ['Leon Draisaitl']
    src = open('tabs/odds.py', encoding='utf-8').read()
    assert "list(_obd.FLAG_FILTERS)" in src
    assert 'books(_obd_scoped)' in src   # full grid keeps every book column after a Tight only filter
