"""V6.6 multi-book board: best-price and discrepancy colour classification (no raw cent column)."""
import odds_board_v61 as ob


def test_best_books_ties_single_missing_and_american_sides():
    # Highest American payout wins: +450 beats +400, -110 beats -120.
    assert ob.best_books({'A': 450, 'B': 400, 'C': 390}) == {'A'}
    assert ob.best_books({'A': -110, 'B': -120, 'C': -105}) == {'C'}
    assert ob.best_books({'A': -110, 'B': 105, 'C': -120}) == {'B'}
    # Ties all get best; a single book (or one valid price) does not.
    assert ob.best_books({'A': 400, 'B': 400, 'C': 300}) == {'A', 'B'}
    assert ob.best_books({'A': -110, 'B': -110}) == {'A', 'B'}
    assert ob.best_books({'A': -110}) == set()
    assert ob.best_books({}) == set()
    # Missing / invalid prices are ignored.
    assert ob.best_books({'A': 150, 'B': None, 'C': 'x', 'D': 150}) == {'A', 'D'}
    assert ob.best_books({'A': 150, 'B': None, 'C': 50}) == set()


def test_classify_books_best_amber_red_and_edges():
    # +450 is best (green) even though it is far from the others — possible value, not a warning.
    marks = ob.classify_books({'DK': 450, 'FD': 400, 'MGM': 390})
    assert marks['DK'] == 'best'
    # FD 400 -> scale 300; others 350 and 290, median 320, gap 20 → not amber (threshold is > 20).
    # MGM 390 -> 290 vs median of 350, 300 = 325, gap 35 → amber.
    assert marks['FD'] == ''
    assert marks['MGM'] == 'amber'

    # Big outlier below consensus is red (> 40 cents from the median of the others).
    marks = ob.classify_books({'DK': 400, 'FD': 250, 'MGM': 320, 'CZ': 310})
    assert marks['DK'] == 'best'     # favorable outlier stays green
    assert marks['FD'] == 'red'      # +250 scale 150 vs median of 210/220/300 = 220, gap 70
    assert marks['MGM'] == ''        # close to the pack
    assert marks['CZ'] == ''

    # Two books, 25 cents apart: best green, the other amber (25 > 20, not > 40).
    assert ob.classify_books({'DK': -110, 'FD': -135}) == {'DK': 'best', 'FD': 'amber'}
    # Two books, 50 cents apart: worse book is red.
    assert ob.classify_books({'DK': -110, 'FD': -160}) == {'DK': 'best', 'FD': 'red'}
    # Ties: every book is best, no amber/red.
    assert ob.classify_books({'DK': -110, 'FD': -110, 'MGM': -110}) == {'DK': 'best', 'FD': 'best', 'MGM': 'best'}
    # Single book / missing prices.
    assert ob.classify_books({'DK': 150}) == {'DK': ''}
    assert ob.classify_books({}) == {}
    assert ob.classify_books({'DK': 150, 'FD': None, 'MGM': 'nope'}) == {'DK': ''}
    # Minus vs plus around even money: +110 beats -110; -110 is 20 cents off — not over the threshold.
    assert ob.classify_books({'A': 110, 'B': -110}) == {'A': 'best', 'B': ''}
    assert ob.classify_books({'A': 120, 'B': -110}) == {'A': 'best', 'B': 'amber'}


def test_row_discrepancy_filter_uses_cell_marks():
    # 21-cent row spread used to flag the whole row, but no book is >20 from the others' median.
    prices = {'A': 100, 'B': 110, 'C': 121}
    assert ob.spread_cents(prices.values()) == 21 and ob.flag(21, 3) == 'disc'
    assert ob.classify_books(prices) == {'C': 'best', 'A': '', 'B': ''}
    assert ob._row_has_disc(prices) is False
    # A true off-consensus book is picked up by the Discrepancy filter.
    rows = [{'label': 'close', 'prices': prices, 'away': 'CAR', 'home': 'NYR', 'start': '', 'market': 'x'},
            {'label': 'off', 'prices': {'A': 300, 'B': 310, 'C': 400}, 'away': 'CAR', 'home': 'NYR', 'start': '', 'market': 'x'}]
    assert [r['label'] for r in ob.filter_rows(rows, 'Discrepancy')] == ['off']


def test_defaults_and_html_hides_cents_column():
    assert ob.TIGHT_DEFAULT == 5 and ob.DISC_DEFAULT == 20 and ob.RED_DEFAULT == 40
    assert ob.FLAG_FILTERS == ('All', 'Discrepancy', 'Tight only')
    h = ob.table_html(
        [{'game_key': 'g', 'away': 'CAR', 'home': 'NYR', 'start': '2026-11-22T17:30:00Z', 'kind': 'prop',
          'market': 'Anytime goal', 'label': 'Artemi Panarin', 'order': 0,
          'prices': {'DraftKings': 450, 'FanDuel': 300, 'BetMGM': 320},
          'sources': {'DraftKings': 'The Odds API', 'FanDuel': 'The Odds API', 'BetMGM': 'The Odds API'},
          'n': 3, 'spread': 150, 'flag': 'disc', 'best': {'DraftKings'}, 'worst': {'FanDuel'}}],
        ['DraftKings', 'FanDuel', 'BetMGM'])
    assert 'Green = best price · Amber = differs from other books · Red = way off' in h
    assert '✓ Best' in h and 'Way off' in h and 'class="best"' in h and 'class="red"' in h
    assert 'Spread' not in h and 'TIGHT' not in h and '40¢<' not in h and 'class="obd-sp"' not in h
    assert 'best price' in h  # hover title
