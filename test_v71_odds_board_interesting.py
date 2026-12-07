"""Interesting discrepancies on the multi-book odds board: 8pp gap, tier-one book, top 3 per game."""
import re

import odds_board_v61 as ob

from test_v70_odds_board_tight_cluster import _rows


# +100 vs +138 = 7.983 pp (just below). +100 vs +139 = 8.159 pp (above).
# +345 vs +591 = 8.00013 pp (at the 8 pp threshold).
BELOW = {'FanDuel': 100, 'DraftKings': 138}
AT = {'FanDuel': 345, 'DraftKings': 591}
ABOVE = {'FanDuel': 100, 'DraftKings': 139}


def _row(label, prices, game='g1', market='Anytime goal', away='CAR', home='NYR', start=''):
    return {
        'label': label, 'prices': prices, 'n': len(prices), 'market': market,
        'away': away, 'home': home, 'game_key': game, 'start': start,
        'best': ob.best_books(prices), 'sources': {},
    }


def test_interesting_constant():
    min_gap, cap, check_at, tier = ob.INTERESTING
    assert min_gap == 0.08
    assert cap == 3
    assert check_at == 0.25
    for name in ('FanDuel', 'DraftKings', 'BetMGM', 'Caesars', 'Fanatics',
                 'ESPN Bet', 'theScore Bet', 'bet365', 'BetRivers'):
        assert name in tier


def test_just_below_eight_pp_does_not_flag():
    gap = ob.interesting_gap(BELOW)
    assert gap is not None and gap < 0.08
    assert ob.interesting_candidate(BELOW) is None
    assert ob.list_interesting([_row('Just short', BELOW)]) == []


def test_at_and_above_eight_pp_flags():
    # First integer-American pair that reaches the cutoff (~8.0001 pp).
    gap_at = ob.interesting_gap(AT)
    assert gap_at is not None and gap_at >= 0.08
    item = ob.interesting_candidate(AT)
    assert item is not None
    assert item['gap'] == gap_at
    assert item['check_line'] is False
    # Comfortably above: +100 vs +139.
    above = ob.interesting_candidate(ABOVE)
    assert above is not None and above['gap'] >= 0.08
    # The rule is "at least 8 pp", i.e. >= 0.08, not a strict greater-than.
    min_gap, _cap, _check, _tier = ob.INTERESTING
    assert min_gap == 0.08


def test_tier_one_required_with_and_without_a_major_book():
    soft = {'Bovada': 100, 'Fliff': 200, 'PrizePicks': 300}
    assert ob.interesting_gap(soft) >= 0.08
    assert ob.line_has_tier_one(soft) is False
    assert ob.interesting_candidate(soft) is None
    assert ob.list_interesting([_row('Soft only', soft)]) == []
    with_major = {'FanDuel': 100, 'Fliff': 200, 'PrizePicks': 300}
    assert ob.line_has_tier_one(with_major) is True
    hit = ob.interesting_candidate(with_major)
    assert hit is not None
    assert hit['short_book'] == 'FanDuel' and hit['long_book'] == 'PrizePicks'


def test_tier_one_matches_keys_and_titles_case_insensitively():
    for book in ('FanDuel', 'fanduel', 'FANDUEL', 'fan-duel',
                 'DraftKings', 'draftkings', 'BetMGM', 'betmgm',
                 'Caesars', 'williamhill_us', 'WilliamHill',
                 'Fanatics', 'fanatics',
                 'ESPN Bet', 'espnbet', 'espn_bet', 'espnbetus', 'theScore Bet', 'thescorebet',
                 'bet365', 'Bet365',
                 'BetRivers', 'betrivers'):
        assert ob.is_tier_one(book), book
    for book in ('Bovada', 'Fliff', 'PrizePicks', 'Pinnacle', 'Kalshi', '', None):
        assert ob.is_tier_one(book) is False, book
    # A PropLine Caesars key on an 8pp+ line is enough to flag.
    caesars_key = {'williamhill_us': 100, 'Bovada': 139}
    assert ob.interesting_candidate(caesars_key) is not None


def test_ranked_by_gap_largest_first():
    rows = [
        _row('Smaller', {'FanDuel': 100, 'DraftKings': 139}, game='g1'),          # ~8.16 pp
        _row('Larger', {'FanDuel': 100, 'DraftKings': 200}, game='g1'),           # 16.67 pp
        _row('Middle', {'FanDuel': -150, 'DraftKings': 120}, game='g1'),          # ~14.5 pp
    ]
    got = ob.list_interesting(rows)
    assert [i['label'] for i in got] == ['Larger', 'Middle', 'Smaller']
    assert got[0]['gap'] > got[1]['gap'] > got[2]['gap']


def test_top_three_cap_per_game():
    # Four qualifying lines in one game: only the three widest gaps are kept.
    # A fifth line in another game still appears (cap is per game, not per slate).
    rows = [
        _row('A-8', {'FanDuel': 100, 'DraftKings': 139}, game='g1'),     # ~8.16
        _row('A-10', {'FanDuel': 100, 'DraftKings': 150}, game='g1'),    # 10.0
        _row('A-12', {'FanDuel': 100, 'DraftKings': 167}, game='g1'),    # ~12.5
        _row('A-16', {'FanDuel': 100, 'DraftKings': 200}, game='g1'),    # 16.67
        _row('B-20', {'FanDuel': 100, 'DraftKings': 233}, game='g2'),    # ~20.0
    ]
    got = ob.list_interesting(rows)
    assert [i['label'] for i in got if i['game_key'] == 'g1'] == ['A-16', 'A-12', 'A-10']
    assert 'A-8' not in [i['label'] for i in got]
    assert [i['label'] for i in got if i['game_key'] == 'g2'] == ['B-20']
    # Global order is still gap descending, so the other game's wider gap leads.
    assert [i['label'] for i in got] == ['B-20', 'A-16', 'A-12', 'A-10']


def test_game_filter_scopes_the_list_and_the_marker():
    car = _row('Panarin-wide', {'FanDuel': 100, 'DraftKings': 200},
               game='car', away='CAR', home='NYR')
    edm = _row('Drai-wide', {'FanDuel': 200, 'DraftKings': 400},
               game='edm', away='EDM', home='STL')
    all_rows = [car, edm]
    assert {i['label'] for i in ob.list_interesting(all_rows)} == {'Panarin-wide', 'Drai-wide'}
    only_car = ob.list_interesting([car])
    assert [i['label'] for i in only_car] == ['Panarin-wide']
    h_car = ob.table_html([car], ['FanDuel', 'DraftKings'])
    h_edm = ob.table_html([edm], ['FanDuel', 'DraftKings'])
    assert 'Interesting discrepancies' in h_car and 'Panarin-wide' in h_car
    assert 'Drai-wide' not in h_car and 'EDM @ STL' not in h_car.split('Interesting discrepancies')[-1]
    assert 'Panarin-wide' not in h_edm
    assert 'class="obd-spark"' in h_car and 'class="obd-spark"' in h_edm
    # Marker is only on the scoped row.
    assert h_car.count('class="obd-spark"') == 1
    assert re.search(r'<tr class="obd-r[^"]*\bnotable', h_car)


def test_check_line_is_labelled_not_hidden():
    # -110 vs +400 is ~33.8 pp, well above the 25 pp check-line label, and still listed.
    prices = {'FanDuel': -110, 'DraftKings': 400}
    gap = ob.interesting_gap(prices)
    assert gap >= 0.25
    item = ob.interesting_candidate(prices)
    assert item is not None and item['check_line'] is True
    rows = [_row('Suspicious', prices)]
    got = ob.list_interesting(rows)
    assert got and got[0]['check_line'] is True and got[0]['label'] == 'Suspicious'
    h = ob.table_html(rows, ['FanDuel', 'DraftKings'])
    assert 'check line' in h and 'Interesting discrepancies' in h and 'Suspicious' in h


def test_no_flags_when_nothing_qualifies():
    rows = _rows()  # fixture Panarin (~2.3 pp) and Draisaitl (~0.03 pp)
    assert all((ob.interesting_gap(r['prices']) or 0) < 0.08 for r in rows)
    assert ob.list_interesting(rows) == []
    h = ob.table_html(rows, ob.books(rows))
    assert 'Interesting discrepancies' in h and 'None tonight' in h
    assert 'class="obd-spark"' not in h
    assert '⚡ Notable' not in h
    # Tight badges and Outliers callouts are still present / available and unchanged.
    assert 'Tightest consensus' in h and 'Shortest-priced favorite' in h
    assert 'class="obd-tightmark">Tight</span>' in h   # Panarin is a tight cluster


def test_marker_only_on_capped_rows_and_outliers_stay_separate():
    rows = [
        _row('Keep', {'FanDuel': 100, 'DraftKings': 200, 'BetMGM': 110}),
        _row('Below', {'FanDuel': 100, 'DraftKings': 138}),
    ]
    h = ob.table_html(rows, ['FanDuel', 'DraftKings', 'BetMGM'])
    assert 'Interesting discrepancies' in h and 'Keep' in h
    assert h.count('class="obd-spark"') == 1
    assert 'Outliers' in h   # amber/red books still have their own list
    # The interesting list is its own block, not folded into Outliers.
    assert 'aria-label="Interesting discrepancies"' in h
    assert 'aria-label="Outliers"' in h
    assert h.index('Interesting discrepancies') < h.index('aria-label="Outliers"')
