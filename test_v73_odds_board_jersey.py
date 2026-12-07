"""Multi-book board: roster jersey chips, suffix merge, and conflicting-number guard."""
from datetime import datetime, timezone

import pandas as pd

import odds_board_v61 as ob
import odds_scorers_v59 as oddsc

DAY = '2026-12-07'
NOW = datetime(2026, 12, 7, 17, 30, tzinfo=timezone.utc)
GAMES = [
    {'Game ID': 2026020500, 'Away': 'COL', 'Home': 'NYI', 'Start (UTC)': '2026-12-08T00:00:00Z', 'Status': 'FUT'},
    {'Game ID': 2026020501, 'Away': 'OTT', 'Home': 'TOR', 'Start (UTC)': '2026-12-08T00:30:00Z', 'Status': 'FUT'},
]
RANKINGS = [
    {'Player': 'Elias Nils Pettersson', 'Team': 'COL', 'Jersey': 25, 'Player ID': 1},
    {'Player': 'Adam Beckman', 'Team': 'COL', 'Jersey': 41, 'Player ID': 2},
    {'Player': 'Mitch Marner', 'Team': 'TOR', 'Jersey': 16, 'Player ID': 3},
    {'Player': 'Alex Chen', 'Team': 'COL', 'Jersey': 8, 'Player ID': 4},
    {'Player': 'Alex Chen', 'Team': 'NYI', 'Jersey': 23, 'Player ID': 5},
]


def _q(player, book, price, home='New York Islanders', away='Colorado Avalanche', team='',
       start='2026-12-08T00:00:00Z'):
    return {'event_id': 'e', 'player': player, 'team': team, 'market': 'player_goal_scorer_anytime',
            'selection': 'Yes', 'line': '', 'sportsbook': book, 'american_odds': price,
            'updated_at': '2026-12-07T16:00:00Z', 'home_team': home, 'away_team': away,
            'commence_time': start, 'source': 'The Odds API'}


def _rows(quotes, rankings=RANKINGS):
    canon, _ = ob.normalize(pd.DataFrame(quotes), GAMES, DAY, now=NOW)
    return ob.build_rows(canon, jerseys=ob.jersey_index(rankings))


def test_parse_extracts_trailing_jersey():
    assert oddsc.parse_name_suffix('Elias Nils Pettersson #25') == ('Elias Nils Pettersson', '', 25)
    assert oddsc.parse_name_suffix('Elias Nils Pettersson # 25') == ('Elias Nils Pettersson', '', 25)
    assert oddsc.suffix_jersey('Adam Beckman (COL) #41') == 41
    assert oddsc.suffix_jersey('Adam Beckman') is None


def test_jersey_chip_renders_next_to_name():
    rows = _rows([_q('Adam Beckman', 'FanDuel', 400, team='COL')])
    assert len(rows) == 1 and rows[0]['jersey'] == 41
    h = ob.table_html(rows, ob.books(rows))
    assert 'obd-jn' in h and '#41' in h and 'Adam Beckman' in h
    assert '<span class="obd-name">Adam Beckman</span><span class="obd-jn">#41</span>' in h


def test_missing_jersey_renders_blank():
    rows = _rows([_q('Mystery Player', 'FanDuel', 800, team='COL')])
    assert len(rows) == 1 and rows[0]['jersey'] is None
    h = ob.table_html(rows, ob.books(rows))
    assert 'Mystery Player' in h
    assert 'obd-jn' not in h
    assert '#' not in h.split('Mystery Player')[1].split('</span>')[0]


def test_number_suffix_merges_when_roster_agrees():
    rows = _rows([
        _q('Elias Nils Pettersson', 'FanDuel', 300, team='COL'),
        _q('Elias Nils Pettersson #25', 'Bovada', 310),
    ])
    assert len(rows) == 1
    assert rows[0]['label'] == 'Elias Nils Pettersson'
    assert rows[0]['n'] == 2 and rows[0]['jersey'] == 25
    assert rows[0]['prices'] == {'FanDuel': 300, 'Bovada': 310}


def test_conflicting_numbers_do_not_merge():
    """A #25 suffix and a #40 suffix (or a roster mismatch) never force a merge on their own,
    even when the stripped names are aliases or identical."""
    # Same stripped name, conflicting suffixes, same team
    rows = _rows([
        _q('Elias Nils Pettersson #25', 'FanDuel', 300, team='COL'),
        _q('Elias Nils Pettersson #40', 'Bovada', 310, team='COL'),
    ])
    assert len(rows) == 2
    assert all(r['n'] == 1 for r in rows)
    # Alias names (Mitch / Mitchell) with conflicting numbers also stay apart
    rows = _rows([
        _q('Mitch Marner #16', 'FanDuel', 180, team='TOR',
           home='Toronto Maple Leafs', away='Ottawa Senators', start='2026-12-08T00:30:00Z'),
        _q('Mitchell Marner #91', 'DraftKings', 185, team='TOR',
           home='Toronto Maple Leafs', away='Ottawa Senators', start='2026-12-08T00:30:00Z'),
    ], rankings=RANKINGS)
    assert len(rows) == 2 and all(r['n'] == 1 for r in rows)


def test_same_name_opposite_teams_stay_separate_with_jerseys():
    rows = _rows([
        _q('Alex Chen (COL)', 'FanDuel', 500),
        _q('Alex Chen (NYI)', 'DraftKings', 510),
    ])
    assert len(rows) == 2
    by_team = {r['team_code']: r for r in rows}
    assert by_team['COL']['jersey'] == 8 and by_team['NYI']['jersey'] == 23
    assert all(r['label'] == 'Alex Chen' for r in rows)


def test_lookup_is_by_name_and_team_and_css_keeps_13px_floor():
    idx = ob.jersey_index(RANKINGS)
    assert ob.lookup_jersey('Adam Beckman', 'COL', idx) == 41
    assert ob.lookup_jersey('Adam Beckman (COL)', '', idx) == 41  # suffix supplies team? team arg is ''
    # Without a team, a unique name still resolves; an ambiguous name does not
    assert ob.lookup_jersey('Mitch Marner', '', idx) == 16
    assert ob.lookup_jersey('Alex Chen', '', idx) is None
    assert ob.lookup_jersey('Alex Chen', 'NYI', idx) == 23
    css = open('assets/v58.css').read()
    assert '.obd-jn' in css and 'font:650 13px' in css
    assert css.count('.v61-obd .obd-jn{font-size:13px}') + css.count('.obd-jn{font-size:13px}') >= 2
