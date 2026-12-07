"""Trailing team/jersey suffixes on player names: merge rows, fill team, never mangle real names."""
from datetime import datetime, timezone

import pandas as pd

import firstgoal_v60 as fg
import odds_board_v61 as ob
import odds_intelligence_v46 as oi
import odds_scorers_v59 as oddsc

DAY = '2026-12-07'
NOW = datetime(2026, 12, 7, 17, 30, tzinfo=timezone.utc)
GAMES = [
    {'Game ID': 2026020500, 'Away': 'COL', 'Home': 'NYI', 'Start (UTC)': '2026-12-08T00:00:00Z', 'Status': 'FUT'},
    {'Game ID': 2026020501, 'Away': 'OTT', 'Home': 'TOR', 'Start (UTC)': '2026-12-08T00:30:00Z', 'Status': 'FUT'},
]


def _q(player, book, price, home='New York Islanders', away='Colorado Avalanche', team='',
       start='2026-12-08T00:00:00Z'):
    return {'event_id': 'e', 'player': player, 'team': team, 'market': 'player_goal_scorer_anytime',
            'selection': 'Yes', 'line': '', 'sportsbook': book, 'american_odds': price,
            'updated_at': '2026-12-07T16:00:00Z', 'home_team': home, 'away_team': away,
            'commence_time': start, 'source': 'The Odds API'}


def _canon(quotes):
    return ob.normalize(pd.DataFrame(quotes), GAMES, DAY, now=NOW)[0]


def _rows(quotes):
    return ob.build_rows(_canon(quotes))


def test_norm_name_strips_team_and_jersey_suffixes():
    assert oddsc.norm_name('Adam Beckman (COL)') == oddsc.norm_name('Adam Beckman') == 'adam beckman'
    assert oddsc.norm_name('Adam Beckman ( col )') == 'adam beckman'
    assert oddsc.norm_name('Adam Beckman (Colorado Avalanche)') == 'adam beckman'
    assert oddsc.norm_name('Elias Nils Pettersson #25') == oddsc.norm_name('Elias Nils Pettersson') == 'elias nils pettersson'
    assert oddsc.norm_name('Elias Nils Pettersson # 25') == 'elias nils pettersson'
    assert oddsc.split_name_suffix('Adam Beckman (COL)') == ('Adam Beckman', 'COL')
    assert oddsc.split_name_suffix('Adam Beckman ( col )') == ('Adam Beckman', 'COL')
    assert oddsc.split_name_suffix('Adam Beckman (Colorado Avalanche)') == ('Adam Beckman', 'COL')
    assert oddsc.split_name_suffix('Elias Nils Pettersson #25') == ('Elias Nils Pettersson', '')
    assert oddsc.split_name_suffix('Elias Nils Pettersson # 25') == ('Elias Nils Pettersson', '')
    # Both suffixes, in either order
    assert oddsc.split_name_suffix('Adam Beckman (COL) #25') == ('Adam Beckman', 'COL')
    assert oddsc.split_name_suffix('Adam Beckman #25 (COL)') == ('Adam Beckman', 'COL')


def test_non_team_parentheses_are_not_stripped():
    assert oddsc.split_name_suffix('Nicholas (Nick) Suzuki') == ('Nicholas (Nick) Suzuki', '')
    assert oddsc.norm_name('Nicholas (Nick) Suzuki') == 'nicholas nick suzuki'
    assert oddsc.display_name('Nicholas (Nick) Suzuki') == 'Nicholas (Nick) Suzuki'
    assert oddsc.split_name_suffix('Player (Jr.)') == ('Player (Jr.)', '')
    assert oddsc.split_name_suffix('Alex (The Great) Ovechkin') == ('Alex (The Great) Ovechkin', '')


def test_display_name_uses_the_clean_form():
    assert oddsc.display_name('Adam Beckman (COL)', 'Adam Beckman') == 'Adam Beckman'
    assert oddsc.display_name('Elias Nils Pettersson #25', 'Elias Nils Pettersson') == 'Elias Nils Pettersson'


def test_team_suffix_and_plain_name_merge_into_one_board_row():
    rows = _rows([
        _q('Adam Beckman', 'FanDuel', 400),
        _q('Adam Beckman', 'DraftKings', 410),
        _q('Adam Beckman (COL)', 'Bovada', 420),
    ])
    assert len(rows) == 1
    r = rows[0]
    assert r['label'] == 'Adam Beckman'
    assert r['n'] == 3
    assert r['prices'] == {'FanDuel': 400, 'DraftKings': 410, 'Bovada': 420}


def test_jersey_suffix_merges_with_plain_name():
    rows = _rows([
        _q('Elias Nils Pettersson', 'FanDuel', 300),
        _q('Elias Nils Pettersson #25', 'Bovada', 310),
    ])
    assert len(rows) == 1
    assert rows[0]['label'] == 'Elias Nils Pettersson' and rows[0]['n'] == 2
    assert rows[0]['prices'] == {'FanDuel': 300, 'Bovada': 310}


def test_suffix_fills_team_when_missing():
    canon = _canon([_q('Adam Beckman (COL)', 'Bovada', 420)])
    assert len(canon) == 1
    assert canon[0]['team_code'] == 'COL'
    assert canon[0]['player'] == 'Adam Beckman'
    # Full team name in parentheses also fills the code
    canon = _canon([_q('Adam Beckman (Colorado Avalanche)', 'Bovada', 420)])
    assert canon[0]['team_code'] == 'COL' and canon[0]['player'] == 'Adam Beckman'


def test_conflicting_suffix_does_not_override_provided_team():
    canon = _canon([_q('Adam Beckman (NYI)', 'FanDuel', 400, team='COL')])
    assert len(canon) == 1
    assert canon[0]['team_code'] == 'COL'
    assert canon[0]['player'] == 'Adam Beckman'


def test_same_name_opposite_teams_in_one_game_stay_separate():
    rows = _rows([
        _q('Alex Chen (COL)', 'FanDuel', 500),
        _q('Alex Chen (NYI)', 'DraftKings', 510),
    ])
    assert len(rows) == 2
    assert all(r['label'] == 'Alex Chen' for r in rows)
    assert all(r['n'] == 1 for r in rows)
    by_book = {next(iter(r['prices'])): r for r in rows}
    assert set(by_book) == {'FanDuel', 'DraftKings'}
    # Also when the team is provided on the quote rather than as a suffix
    rows = _rows([
        _q('Alex Chen', 'FanDuel', 500, team='COL'),
        _q('Alex Chen', 'DraftKings', 510, team='NYI'),
    ])
    assert len(rows) == 2 and all(r['n'] == 1 for r in rows)


def test_projected_scorers_and_first_goal_also_merge():
    quotes = [
        {'player': 'Adam Beckman', 'team': '', 'game': 'COL @ NYI', 'book': 'FanDuel', 'american': 400},
        {'player': 'Adam Beckman (COL)', 'team': '', 'game': 'COL @ NYI', 'book': 'Bovada', 'american': 420},
    ]
    rows = oddsc.aggregate(quotes)
    assert len(rows) == 1
    assert rows[0]['player'] == 'Adam Beckman'
    assert rows[0]['team'] == 'COL'
    assert rows[0]['n_books'] == 2 and set(rows[0]['books']) == {'FanDuel', 'Bovada'}

    fg_rows = fg.aggregate([
        {'player': 'Adam Beckman', 'team': '', 'game': 'COL @ NYI', 'book': 'FanDuel',
         'price': 400, 'updated': '2026-12-07T16:00:00Z', 'pid': ''},
        {'player': 'Adam Beckman (COL)', 'team': 'COL', 'game': 'COL @ NYI', 'book': 'Bovada',
         'price': 420, 'updated': '2026-12-07T16:00:00Z', 'pid': ''},
    ])
    # firstgoal.aggregate groups by oddsc.norm_name, so these merge
    assert len(fg_rows) == 1
    assert fg_rows[0]['player'] == 'Adam Beckman'
    assert fg_rows[0]['team'] == 'COL' and fg_rows[0]['books'] == 2


def test_market_scanner_normalized_name_strips_suffixes():
    assert oi.normalized_name('Adam Beckman (COL)') == oi.normalized_name('Adam Beckman')
    assert oi.normalized_name('Elias Nils Pettersson #25') == oi.normalized_name('Elias Nils Pettersson')
    assert oi.normalized_name('Nicholas (Nick) Suzuki') == oi.normalized_name('Nicholas (Nick) Suzuki')
    # A suffixed quote still joins a unique model row
    disc = pd.DataFrame([{
        'event_id': 'e1', 'player': 'Adam Beckman (COL)', 'market': 'player_goal_scorer_anytime',
        'selection': 'Yes', 'line': '', 'best_odds': 400, 'worst_odds': 300,
        'decimal_price_improvement_pct': 20.0, 'sportsbooks_compared': 2,
        'best_sportsbook': 'Bovada', 'worst_sportsbook': 'FanDuel',
    }])
    ranked = pd.DataFrame([{
        'Player': 'Adam Beckman', 'Team': 'COL', 'Player ID': 42,
        'Statistical rank': 7, 'V3.2 Adjusted Index': 110.0,
    }])
    out = oi.attach_model(disc, ranked)
    assert out.iloc[0]['model_rank'] == 7 and out.iloc[0]['team'] == 'COL'


def test_last_first_comma_merges_with_first_last():
    """BetRivers/Unibet 'Horvat, Bo' (no team) folds into the main 'Bo Horvat' row."""
    assert oddsc.flip_last_first('Horvat, Bo') == 'Bo Horvat'
    assert oddsc.flip_last_first('Horvat,  Bo') == 'Bo Horvat'
    assert oddsc.norm_name('Horvat, Bo') == oddsc.norm_name('Bo Horvat') == 'bo horvat'
    assert oddsc.display_name('Horvat, Bo', 'Bo Horvat') == 'Bo Horvat'
    rows = _rows([
        _q('Bo Horvat', 'FanDuel', 200, team='NYI'),
        _q('Horvat, Bo', 'BetRivers', 210),
        _q('Horvat, Bo', 'Unibet', 205),
    ])
    assert len(rows) == 1
    assert rows[0]['label'] == 'Bo Horvat' and rows[0]['n'] == 3
    assert rows[0]['prices'] == {'FanDuel': 200, 'BetRivers': 210, 'Unibet': 205}


def test_comma_combined_with_team_or_jersey_suffix():
    assert oddsc.parse_name_suffix('Horvat, Bo (NYI)') == ('Bo Horvat', 'NYI', None)
    assert oddsc.parse_name_suffix('Horvat, Bo #14') == ('Bo Horvat', '', 14)
    assert oddsc.parse_name_suffix('Horvat, Bo (NYI) #14') == ('Bo Horvat', 'NYI', 14)
    rows = _rows([
        _q('Bo Horvat', 'FanDuel', 200),
        _q('Horvat, Bo (NYI)', 'BetRivers', 210),
    ])
    assert len(rows) == 1 and rows[0]['label'] == 'Bo Horvat' and rows[0]['n'] == 2
    canon = _canon([_q('Horvat, Bo (NYI)', 'BetRivers', 210)])
    assert canon[0]['team_code'] == 'NYI' and canon[0]['player'] == 'Bo Horvat'


def test_comma_jr_suffix_is_not_flipped():
    assert oddsc.flip_last_first('Smith, Jr.') == 'Smith, Jr.'
    assert oddsc.flip_last_first('Smith, Jr') == 'Smith, Jr'
    assert oddsc.flip_last_first('Smith, SR.') == 'Smith, SR.'
    assert oddsc.display_name('Smith, Jr.') == 'Smith, Jr.'
    assert 'jr. smith' not in oddsc.display_name('Smith, Jr.').lower()


def test_non_comma_names_are_not_mangled():
    assert oddsc.flip_last_first('Bo Horvat') == 'Bo Horvat'
    assert oddsc.flip_last_first('Adam Beckman (COL)') == 'Adam Beckman (COL)'
    assert oddsc.split_name_suffix('Nicholas (Nick) Suzuki') == ('Nicholas (Nick) Suzuki', '')
    assert oddsc.norm_name('J.T. Miller') == 'jt miller'


def test_comma_names_on_opposite_teams_stay_separate():
    rows = _rows([
        _q('Chen, Alex (COL)', 'FanDuel', 500),
        _q('Chen, Alex (NYI)', 'DraftKings', 510),
    ])
    assert len(rows) == 2
    assert all(r['label'] == 'Alex Chen' for r in rows)
    assert all(r['n'] == 1 for r in rows)
