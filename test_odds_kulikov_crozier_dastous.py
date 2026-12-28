"""Live PropLine spellings of Kulikov, Crozier and D'Astous merge to one odds-board row."""
from datetime import datetime, timezone

import pandas as pd

import odds_board_v61 as ob
import odds_scorers_v59 as oddsc
import player_names as pn

DAY = '2026-12-28'
NOW = datetime(2026, 12, 28, 20, 0, tzinfo=timezone.utc)
NSH_FLA = {'Game ID': 2026020621, 'Away': 'NSH', 'Home': 'FLA',
           'Start (UTC)': '2026-12-29T00:00:00Z', 'Status': 'FUT'}
TBL_CAR = {'Game ID': 2026020623, 'Away': 'TBL', 'Home': 'CAR',
           'Start (UTC)': '2026-12-29T00:00:00Z', 'Status': 'FUT'}
GAMES = [NSH_FLA, TBL_CAR]

RANKINGS = [
    {'Player': 'Dmitry Kulikov', 'Player ID': 8475179, 'Team': 'FLA', 'Jersey': 7},
    {'Player': 'Max Crozier', 'Player ID': 8481719, 'Team': 'TBL', 'Jersey': 24},
    {'Player': "Charle-Edouard D'Astous", 'Player ID': 8480426, 'Team': 'TBL', 'Jersey': 51},
]


def _q(player, book, price, *, home, away, market='player_goal_scorer_anytime', selection='Yes',
       line='', team='', start='2026-12-29T00:00:00Z'):
    return {'event_id': 'e', 'player': player, 'team': team, 'market': market,
            'selection': selection, 'line': line, 'sportsbook': book, 'american_odds': price,
            'updated_at': '2026-12-28T18:00:00Z', 'home_team': home, 'away_team': away,
            'commence_time': start, 'source': 'PropLine'}


def _rows(quotes, market_filter='Anytime goal (Yes)'):
    canon = ob.normalize(pd.DataFrame(quotes), GAMES, DAY, now=NOW, market_filter=market_filter)[0]
    return ob.build_rows(canon, jerseys=ob.jersey_index(RANKINGS))


def test_kulikov_dmitri_and_bovada_suffix_merge_to_dmitry():
    rows = _rows([
        _q('Dmitry Kulikov', 'DraftKings', 2500, home='Florida Panthers', away='Nashville Predators', team='FLA'),
        _q('Dmitry Kulikov (FLA)', 'Bovada', 2500, home='Florida Panthers', away='Nashville Predators'),
        _q('Dmitri Kulikov', 'BetRivers', 900, home='Florida Panthers', away='Nashville Predators'),
        _q('Kulikov, Dmitri', 'Unibet', 910, home='Florida Panthers', away='Nashville Predators'),
    ])
    assert len(rows) == 1
    row = rows[0]
    assert row['label'] == 'Dmitry Kulikov'
    assert row['jersey'] == 7
    assert row['team_code'] == 'FLA'
    assert row['prices'] == {'DraftKings': 2500, 'Bovada': 2500, 'BetRivers': 900, 'Unibet': 910}
    assert pn.match_key('Dmitri Kulikov') == pn.match_key('Dmitry Kulikov') == 'dmitry kulikov'
    # Dmitri/Dmitry stays distinct for every other surname.
    assert not oddsc.names_alias('Dmitri Otherplayer', 'Dmitry Otherplayer')
    assert pn.match_key('Dmitri Voronkov') == 'dmitri voronkov'


def test_crozier_maxwell_merges_to_max_and_keeps_jersey():
    rows = _rows([
        _q('Max Crozier', 'FanDuel', 1700, home='Carolina Hurricanes', away='Tampa Bay Lightning', team='TBL'),
        _q('Max Crozier (TB)', 'Bovada', 1600, home='Carolina Hurricanes', away='Tampa Bay Lightning'),
        _q('Maxwell Crozier', 'DraftKings', 1600, home='Carolina Hurricanes', away='Tampa Bay Lightning'),
        _q('Crozier, Maxwell', 'BetRivers', 950, home='Carolina Hurricanes', away='Tampa Bay Lightning'),
    ])
    assert len(rows) == 1
    row = rows[0]
    assert row['label'] == 'Max Crozier'
    assert row['jersey'] == 24
    assert row['team_code'] == 'TBL'
    assert row['prices'] == {'FanDuel': 1700, 'Bovada': 1600, 'DraftKings': 1600, 'BetRivers': 950}
    # Short nickname rule stays in place for other players.
    assert not oddsc.names_alias('Max Someone', 'Maxwell Someone')


def test_dastous_spaced_apostrophe_and_charles_merge_to_official():
    rows = _rows([
        _q("Charle-Edouard D'Astous", 'FanDuel', 1000, home='Carolina Hurricanes', away='Tampa Bay Lightning', team='TBL'),
        _q("Charle-Edouard D'Astous (TB)", 'Bovada', 900, home='Carolina Hurricanes', away='Tampa Bay Lightning'),
        _q('Charle-Edouard D\u2019Astous', 'DraftKings', 850, home='Carolina Hurricanes', away='Tampa Bay Lightning'),
        _q("Charles-Edouard D'Astous", 'BetRivers', 700, home='Carolina Hurricanes', away='Tampa Bay Lightning'),
        _q('Charle Edouard D Astous', 'Heritage Sports', 850, home='Carolina Hurricanes', away='Tampa Bay Lightning'),
        _q("D'Astous, Charles-Edouard", 'Unibet', 700, home='Carolina Hurricanes', away='Tampa Bay Lightning'),
    ])
    assert len(rows) == 1
    row = rows[0]
    assert row['label'] == "Charle-Edouard D'Astous"
    assert row['jersey'] == 51
    assert row['team_code'] == 'TBL'
    assert row['prices'] == {
        'FanDuel': 1000, 'Bovada': 900, 'DraftKings': 850,
        'BetRivers': 700, 'Heritage Sports': 850, 'Unibet': 700,
    }


def test_first_goal_variants_merge_and_stay_separate_from_anytime():
    quotes = [
        _q('Dmitry Kulikov', 'DraftKings', 1200, home='Florida Panthers', away='Nashville Predators',
           market='player_goal_scorer_first', team='FLA'),
        _q('Dmitri Kulikov', 'BetRivers', 1400, home='Florida Panthers', away='Nashville Predators',
           market='player_goal_scorer_first'),
        _q('Dmitry Kulikov', 'FanDuel', 2500, home='Florida Panthers', away='Nashville Predators', team='FLA'),
        _q('Maxwell Crozier', 'DraftKings', 1800, home='Carolina Hurricanes', away='Tampa Bay Lightning',
           market='player_goal_scorer_first'),
        _q('Max Crozier', 'FanDuel', 1900, home='Carolina Hurricanes', away='Tampa Bay Lightning',
           market='player_goal_scorer_first', team='TBL'),
    ]
    rows = _rows(quotes, market_filter='All player props')
    labels = sorted((r['market'], r['label'], tuple(sorted(r['prices']))) for r in rows)
    assert labels == [
        ('Anytime goal', 'Dmitry Kulikov', ('FanDuel',)),
        ('First goal', 'Dmitry Kulikov', ('BetRivers', 'DraftKings')),
        ('First goal', 'Max Crozier', ('DraftKings', 'FanDuel')),
    ]
    kulikov_first = next(r for r in rows if r['market'] == 'First goal' and r['label'] == 'Dmitry Kulikov')
    assert kulikov_first['prices'] == {'DraftKings': 1200, 'BetRivers': 1400}
    assert kulikov_first['jersey'] == 7


def test_same_variant_on_opposite_teams_is_not_merged():
    game = {'Game ID': 1, 'Away': 'TBL', 'Home': 'FLA',
            'Start (UTC)': '2026-12-29T00:00:00Z', 'Status': 'FUT'}
    quotes = pd.DataFrame([
        _q('Dmitry Kulikov', 'DraftKings', 400, home='Florida Panthers', away='Tampa Bay Lightning', team='FLA'),
        _q('Dmitri Kulikov', 'BetRivers', 500, home='Florida Panthers', away='Tampa Bay Lightning', team='TBL'),
    ])
    rows = ob.build_rows(ob.normalize(quotes, [game], DAY, now=NOW)[0])
    assert len(rows) == 2
    assert {r['team_code'] for r in rows} == {'FLA', 'TBL'}
