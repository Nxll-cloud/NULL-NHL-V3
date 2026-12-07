"""V6.4 multi-book board: merge name variants into one row; do not merge different teams."""
from datetime import datetime, timezone

import pandas as pd

import odds_board_v61 as ob
import odds_scorers_v59 as oddsc

DAY = '2026-12-07'
NOW = datetime(2026, 12, 7, 17, 30, tzinfo=timezone.utc)
# Two games so same-name / alias collisions can be tested across teams.
GAMES = [
    {'Game ID': 2026020500, 'Away': 'OTT', 'Home': 'TOR', 'Start (UTC)': '2026-12-08T00:00:00Z', 'Status': 'FUT'},
    {'Game ID': 2026020501, 'Away': 'BUF', 'Home': 'NYR', 'Start (UTC)': '2026-12-08T00:30:00Z', 'Status': 'FUT'},
]


def _q(player, book, price, home='Toronto Maple Leafs', away='Ottawa Senators', team='',
       start='2026-12-08T00:00:00Z'):
    return {'event_id': 'e', 'player': player, 'team': team, 'market': 'player_goal_scorer_anytime',
            'selection': 'Yes', 'line': '', 'sportsbook': book, 'american_odds': price,
            'updated_at': '2026-12-07T16:00:00Z', 'home_team': home, 'away_team': away,
            'commence_time': start, 'source': 'The Odds API'}


def _rows(quotes):
    return ob.build_rows(ob.normalize(pd.DataFrame(quotes), GAMES, DAY, now=NOW)[0])


def test_norm_name_reused_for_accents_and_initials():
    assert oddsc.norm_name('Tim Stützle') == oddsc.norm_name('Tim Stutzle') == 'tim stutzle'
    assert oddsc.norm_name('J.T. Miller') == oddsc.norm_name('JT Miller') == 'jt miller'
    assert oddsc.names_alias('Tim Stützle', 'Tim Stutzle')
    assert oddsc.names_alias('J.T. Miller', 'JT Miller')
    assert oddsc.names_alias('Mitch Marner', 'Mitchell Marner')
    assert not oddsc.names_alias('Mitch Marner', 'Mitch Miller')
    assert not oddsc.names_alias('Alex Tuch', 'Alex Ovechkin')
    assert oddsc.display_name('Tim Stutzle', 'Tim Stützle') == 'Tim Stützle'
    assert oddsc.display_name('JT Miller', 'J.T. Miller') == 'J.T. Miller'
    assert oddsc.display_name('Mitch Marner', 'Mitchell Marner') == 'Mitchell Marner'


def test_board_merges_accent_initial_and_nickname_variants():
    rows = _rows([
        _q('Tim Stützle', 'FanDuel', 150, team='OTT'),
        _q('Tim Stutzle', 'DraftKings', 155, team='OTT'),
        _q('J.T. Miller', 'FanDuel', 250, home='New York Rangers', away='Buffalo Sabres',
           team='NYR', start='2026-12-08T00:30:00Z'),
        _q('JT Miller', 'BetMGM', 260, home='New York Rangers', away='Buffalo Sabres',
           team='NYR', start='2026-12-08T00:30:00Z'),
        _q('Mitch Marner', 'FanDuel', 180, team='TOR'),
        _q('Mitchell Marner', 'DraftKings', 185, team='TOR'),
    ])
    by = {r['label']: r for r in rows}
    assert set(by) == {'Tim Stützle', 'J.T. Miller', 'Mitchell Marner'}
    assert by['Tim Stützle']['prices'] == {'FanDuel': 150, 'DraftKings': 155} and by['Tim Stützle']['n'] == 2
    assert by['J.T. Miller']['prices'] == {'FanDuel': 250, 'BetMGM': 260}
    assert by['Mitchell Marner']['prices'] == {'FanDuel': 180, 'DraftKings': 185}
    # flags recompute over the merged books
    assert by['Tim Stützle']['spread'] == 5


def test_different_teams_are_not_merged():
    """A genuine namesake (or an alias that happens to share a last name) on another team stays a separate row."""
    rows = _rows([
        _q('Alex Tuch', 'FanDuel', 200, home='New York Rangers', away='Buffalo Sabres',
           team='BUF', start='2026-12-08T00:30:00Z'),
        _q('Alexander Tuch', 'DraftKings', 210, home='Toronto Maple Leafs', away='Ottawa Senators',
           team='TOR', start='2026-12-08T00:00:00Z'),
    ])
    assert len(rows) == 2
    labels = {r['label'] for r in rows}
    assert 'Alex Tuch' in labels and 'Alexander Tuch' in labels
    assert all(r['n'] == 1 for r in rows)


def test_empty_team_still_merges_inside_the_same_game():
    rows = _rows([
        _q('Mitch Marner', 'FanDuel', 180),
        _q('Mitchell Marner', 'DraftKings', 185),
    ])
    assert len(rows) == 1 and rows[0]['label'] == 'Mitchell Marner' and rows[0]['n'] == 2
