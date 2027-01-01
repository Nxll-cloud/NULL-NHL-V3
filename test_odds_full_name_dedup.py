"""Regression tests for full Odds-tab player-name deduplication across all variant classes."""
from datetime import datetime, timezone

import pandas as pd

import odds_board_v61 as ob
import odds_scorers_v59 as oddsc
import player_names as pn
from playbook_odds import compare_odds

DAY = '2026-12-29'
NOW = datetime(2026, 12, 29, 20, 0, tzinfo=timezone.utc)
GAMES = [
    {'Game ID': 2026020626, 'Away': 'CBJ', 'Home': 'MTL', 'Start (UTC)': '2026-12-30T00:00:00Z', 'Status': 'FUT'},
    {'Game ID': 2026020627, 'Away': 'DAL', 'Home': 'OTT', 'Start (UTC)': '2026-12-30T00:00:00Z', 'Status': 'FUT'},
    {'Game ID': 2026020629, 'Away': 'DET', 'Home': 'NYR', 'Start (UTC)': '2026-12-30T00:00:00Z', 'Status': 'FUT'},
    {'Game ID': 2026020630, 'Away': 'CAR', 'Home': 'PIT', 'Start (UTC)': '2026-12-30T00:00:00Z', 'Status': 'FUT'},
    {'Game ID': 2026020634, 'Away': 'NJD', 'Home': 'UTA', 'Start (UTC)': '2026-12-30T02:00:00Z', 'Status': 'FUT'},
    {'Game ID': 2026020635, 'Away': 'PHI', 'Home': 'SEA', 'Start (UTC)': '2026-12-30T02:40:00Z', 'Status': 'FUT'},
    {'Game ID': 2026020636, 'Away': 'TOR', 'Home': 'ANA', 'Start (UTC)': '2026-12-30T03:00:00Z', 'Status': 'FUT'},
]
RANKINGS = [
    {'Player': 'Mike Matheson', 'Player ID': 8476875, 'Team': 'MTL', 'Jersey': 8},
    {'Player': 'Nick Suzuki', 'Player ID': 8480018, 'Team': 'MTL', 'Jersey': 14},
    {'Player': 'Zachary Bolduc', 'Player ID': 8482737, 'Team': 'MTL', 'Jersey': 76},
    {'Player': 'Arber Xhekaj', 'Player ID': 8482964, 'Team': 'MTL', 'Jersey': 72},
    {'Player': 'Florian Xhekaj', 'Player ID': 8484213, 'Team': 'MTL', 'Jersey': 63},
    {'Player': 'Artem Zub', 'Player ID': 8482245, 'Team': 'OTT', 'Jersey': 2},
    {'Player': 'Albert Johansson', 'Player ID': 8481607, 'Team': 'DET', 'Jersey': 20},
    {'Player': 'Anton Johansson', 'Player ID': 8483692, 'Team': 'DET', 'Jersey': 42},
    {'Player': 'Justin Faulk', 'Player ID': 8475753, 'Team': 'DET', 'Jersey': 72},
    {'Player': 'Sidney Crosby', 'Player ID': 8471675, 'Team': 'PIT', 'Jersey': 87},
    {'Player': 'Tommy Novak', 'Player ID': 8478438, 'Team': 'PIT', 'Jersey': 18},
    {'Player': 'Kaedan Korczak', 'Player ID': 8481527, 'Team': 'PIT', 'Jersey': 6},
    {'Player': 'Arseny Gritsyuk', 'Player ID': 8481721, 'Team': 'NJD', 'Jersey': 81},
    {'Player': 'Dmitri Simashev', 'Player ID': 8484386, 'Team': 'UTA', 'Jersey': 26},
    {'Player': 'Jack Hughes', 'Player ID': 8481559, 'Team': 'NJD', 'Jersey': 86},
    {'Player': 'Luke Hughes', 'Player ID': 8482684, 'Team': 'NJD', 'Jersey': 43},
    {'Player': 'Cam York', 'Player ID': 8481546, 'Team': 'PHI', 'Jersey': 8},
    {'Player': 'Frederick Gaudreau', 'Player ID': 8477919, 'Team': 'SEA', 'Jersey': 89},
    {'Player': 'Mackie Samoskevich', 'Player ID': 8482713, 'Team': 'SEA', 'Jersey': 11},
    {'Player': 'Matty Beniers', 'Player ID': 8482665, 'Team': 'SEA', 'Jersey': 10},
    {'Player': 'A.J. Greer', 'Player ID': 8478421, 'Team': 'ANA', 'Jersey': 18},
]
JERSEYS = ob.jersey_index(RANKINGS)


def _q(player, book, price, *, home, away, market='player_goal_scorer_anytime', selection='Yes',
       line='', team='', start='2026-12-30T00:00:00Z', updated='2026-12-29T18:00:00Z'):
    return {'event_id': f'{away}-{home}', 'player': player, 'team': team, 'market': market,
            'selection': selection, 'line': line, 'sportsbook': book, 'american_odds': price,
            'updated_at': updated, 'home_team': home, 'away_team': away,
            'commence_time': start, 'source': 'PropLine'}


def _rows(quotes, market_filter=ob.ANYTIME_GOAL, jerseys=JERSEYS):
    canon = ob.normalize(pd.DataFrame(quotes), GAMES, DAY, now=NOW, market_filter=market_filter)[0]
    return ob.build_rows(canon, jerseys=jerseys)


def test_nicknames_merge_to_official_nhl_names_and_keep_jerseys():
    quotes = [
        _q('Mike Matheson (MTL)', 'Bovada', 650, home='Montreal Canadiens', away='Columbus Blue Jackets'),
        _q('Michael Matheson', 'BET99', 625, home='Montreal Canadiens', away='Columbus Blue Jackets'),
        _q('Matheson, Mike', 'BetRivers', 640, home='Montreal Canadiens', away='Columbus Blue Jackets'),
        _q('Nick Suzuki', 'FanDuel', 175, home='Montreal Canadiens', away='Columbus Blue Jackets', team='MTL'),
        _q('Nicholas Suzuki', 'Sportzino', 180, home='Montreal Canadiens', away='Columbus Blue Jackets'),
        _q('Zachary Bolduc (MTL)', 'Bovada', 350, home='Montreal Canadiens', away='Columbus Blue Jackets'),
        _q('Zack Bolduc', 'BetMGM', 360, home='Montreal Canadiens', away='Columbus Blue Jackets'),
    ]
    rows = _rows(quotes)
    by = {r['label']: r for r in rows}
    assert set(by) == {'Mike Matheson', 'Nick Suzuki', 'Zachary Bolduc'}
    assert by['Mike Matheson']['jersey'] == 8 and by['Mike Matheson']['prices'] == {'Bovada': 650, 'BET99': 625, 'BetRivers': 640}
    assert by['Nick Suzuki']['jersey'] == 14 and by['Nick Suzuki']['prices'] == {'FanDuel': 175, 'Sportzino': 180}
    assert by['Zachary Bolduc']['jersey'] == 76 and by['Zachary Bolduc']['prices'] == {'Bovada': 350, 'BetMGM': 360}


def test_middle_names_and_two_letter_initials_merge_safely():
    quotes = [
        _q('Sidney Crosby', 'FanDuel', 165, home='Pittsburgh Penguins', away='Carolina Hurricanes', team='PIT'),
        _q('Sidney Patrick Crosby', 'Heritage Sports', 170, home='Pittsburgh Penguins', away='Carolina Hurricanes'),
        _q('Justin Faulk', 'DraftKings', 500, home='New York Rangers', away='Detroit Red Wings', team='DET'),
        _q('Justin Michael Faulk', 'Jazz Sports', 525, home='New York Rangers', away='Detroit Red Wings'),
        _q('A.J. Greer', 'FanDuel', 450, home='Anaheim Ducks', away='Toronto Maple Leafs', team='ANA', start='2026-12-30T03:00:00Z'),
        _q('Anthony John Greer', 'Heritage Sports', 475, home='Anaheim Ducks', away='Toronto Maple Leafs', start='2026-12-30T03:00:00Z'),
    ]
    rows = _rows(quotes)
    by = {r['label']: r for r in rows}
    assert set(by) == {'Sidney Crosby', 'Justin Faulk', 'A.J. Greer'}
    assert by['Sidney Crosby']['jersey'] == 87 and by['Sidney Crosby']['n'] == 2
    assert by['Justin Faulk']['jersey'] == 72 and by['Justin Faulk']['n'] == 2
    assert by['A.J. Greer']['jersey'] == 18 and by['A.J. Greer']['n'] == 2
    # Vancouver Elias Petterssons remain excluded from the middle-name rule.
    assert not oddsc.names_alias('Elias Pettersson', 'Elias Nils Pettersson')


def test_initial_surname_merges_only_when_unique_on_team_and_game():
    # Unique on team/game: S. Crosby merges into Sidney Crosby; Crosby, S. also merges.
    rows = _rows([
        _q('Sidney Crosby', 'FanDuel', 165, home='Pittsburgh Penguins', away='Carolina Hurricanes', team='PIT'),
        _q('S. Crosby', 'BetRivers', 170, home='Pittsburgh Penguins', away='Carolina Hurricanes', team='PIT'),
        _q('Crosby, S.', 'Unibet', 168, home='Pittsburgh Penguins', away='Carolina Hurricanes'),
    ])
    assert len(rows) == 1
    assert rows[0]['label'] == 'Sidney Crosby' and rows[0]['jersey'] == 87
    assert rows[0]['prices'] == {'FanDuel': 165, 'BetRivers': 170, 'Unibet': 168}

    # Ambiguous on team: A. Johansson must NOT merge when Albert & Anton Johansson are both on DET.
    ambig_rows = _rows([
        _q('Albert Johansson', 'FanDuel', 900, home='New York Rangers', away='Detroit Red Wings', team='DET'),
        _q('Anton Johansson', 'DraftKings', 1100, home='New York Rangers', away='Detroit Red Wings', team='DET'),
        _q('A. Johansson', 'BetRivers', 950, home='New York Rangers', away='Detroit Red Wings', team='DET'),
    ])
    assert len(ambig_rows) == 3

    # Even if only Albert Johansson is quoted, roster index shows two A. Johanssons on DET -> do NOT merge.
    roster_ambig = _rows([
        _q('Albert Johansson', 'FanDuel', 900, home='New York Rangers', away='Detroit Red Wings', team='DET'),
        _q('A. Johansson', 'BetRivers', 950, home='New York Rangers', away='Detroit Red Wings', team='DET'),
    ])
    assert len(roster_ambig) == 2

    # Opposite teams: S. Crosby on CAR must NOT merge with Sidney Crosby on PIT.
    opp_rows = _rows([
        _q('Sidney Crosby', 'FanDuel', 165, home='Pittsburgh Penguins', away='Carolina Hurricanes', team='PIT'),
        _q('S. Crosby', 'BetRivers', 500, home='Pittsburgh Penguins', away='Carolina Hurricanes', team='CAR'),
    ])
    assert len(opp_rows) == 2


def test_generational_suffixes_and_spaced_apostrophe_particles():
    assert pn.match_key('John Smith Jr.') == pn.match_key('John Smith, Jr.') == pn.match_key('John Smith II') == 'john smith'
    assert pn.match_key('Smith Jr., John') == 'john smith'
    assert pn.canonical_display('Smith, Jr.') == 'Smith, Jr.'
    assert oddsc.names_alias("Ryan O'Reilly", 'Ryan O Reilly')
    assert oddsc.names_alias("Zachary L'Heureux", 'Zach L Heureux')

    rows = _rows([
        _q('John Smith', 'FanDuel', 300, home='Pittsburgh Penguins', away='Carolina Hurricanes', team='PIT'),
        _q('John Smith Jr.', 'DraftKings', 310, home='Pittsburgh Penguins', away='Carolina Hurricanes', team='PIT'),
        _q('John Smith, Jr.', 'BetRivers', 305, home='Pittsburgh Penguins', away='Carolina Hurricanes'),
    ], jerseys=None)
    assert len(rows) == 1 and rows[0]['n'] == 3


def test_player_specific_transliterations_and_typos_preserve_voronkov_and_crozier_guards():
    # Guards stay intact
    assert not oddsc.names_alias('Dmitri Otherplayer', 'Dmitry Otherplayer')
    assert not oddsc.names_alias('Max Someone', 'Maxwell Someone')

    quotes = [
        _q('Artem Zub', 'FanDuel', 750, home='Ottawa Senators', away='Dallas Stars', team='OTT'),
        _q('Artyom Zub (OTT)', 'Bovada', 800, home='Ottawa Senators', away='Dallas Stars'),
        _q('Dmitri Simashev', 'FanDuel', 900, home='Utah Mammoth', away='New Jersey Devils', team='UTA', start='2026-12-30T02:00:00Z'),
        _q('Dimitri Simashev', 'BetRivers', 920, home='Utah Mammoth', away='New Jersey Devils', start='2026-12-30T02:00:00Z'),
        _q('Dmitriy Simashev (UTA)', 'Bovada', 950, home='Utah Mammoth', away='New Jersey Devils', start='2026-12-30T02:00:00Z'),
        _q('Kaedan Korczak', 'FanDuel', 1200, home='Pittsburgh Penguins', away='Carolina Hurricanes', team='PIT'),
        _q('Kaedan Korcak (PIT)', 'Bovada', 1250, home='Pittsburgh Penguins', away='Carolina Hurricanes'),
        _q('Mackie Samoskevich (SEA)', 'Bovada', 340, home='Seattle Kraken', away='Philadelphia Flyers', start='2026-12-30T02:40:00Z'),
        _q('Matthew Samoskevich', 'BET99', 350, home='Seattle Kraken', away='Philadelphia Flyers', start='2026-12-30T02:40:00Z'),
    ]
    rows = _rows(quotes)
    by = {r['label']: r for r in rows}
    assert set(by) == {'Artem Zub', 'Dmitri Simashev', 'Kaedan Korczak', 'Mackie Samoskevich'}
    assert by['Artem Zub']['jersey'] == 2 and by['Artem Zub']['n'] == 2
    assert by['Dmitri Simashev']['jersey'] == 26 and by['Dmitri Simashev']['n'] == 3
    assert by['Kaedan Korczak']['jersey'] == 6 and by['Kaedan Korczak']['n'] == 2
    assert by['Mackie Samoskevich']['jersey'] == 11 and by['Mackie Samoskevich']['n'] == 2


def test_brothers_and_same_book_tie_breaking_and_all_three_odds_pipelines():
    # Brothers stay separate
    bro = _rows([
        _q('Arber Xhekaj', 'FanDuel', 900, home='Montreal Canadiens', away='Columbus Blue Jackets', team='MTL'),
        _q('Florian Xhekaj', 'FanDuel', 850, home='Montreal Canadiens', away='Columbus Blue Jackets', team='MTL'),
        _q('Jack Hughes', 'FanDuel', 135, home='Utah Mammoth', away='New Jersey Devils', team='NJD', start='2026-12-30T02:00:00Z'),
        _q('Luke Hughes', 'FanDuel', 650, home='Utah Mammoth', away='New Jersey Devils', team='NJD', start='2026-12-30T02:00:00Z'),
    ])
    assert {r['label'] for r in bro} == {'Arber Xhekaj', 'Florian Xhekaj', 'Jack Hughes', 'Luke Hughes'}

    # Same book in both halves: newest updated_at wins deterministically on the board
    dup_book = _rows([
        _q('Nick Suzuki', 'FanDuel', 175, home='Montreal Canadiens', away='Columbus Blue Jackets',
           team='MTL', updated='2026-12-29T18:00:00Z'),
        _q('Nicholas Suzuki', 'FanDuel', 185, home='Montreal Canadiens', away='Columbus Blue Jackets',
           updated='2026-12-29T18:30:00Z'),
        _q('N. Suzuki', 'DraftKings', 180, home='Montreal Canadiens', away='Columbus Blue Jackets', team='MTL'),
    ])
    assert len(dup_book) == 1
    assert dup_book[0]['prices'] == {'FanDuel': 185, 'DraftKings': 180}

    # Market scanner (playbook_odds.compare_odds) merges initial + nickname too
    df = pd.DataFrame([
        _q('Nick Suzuki', 'FanDuel', 175, home='Montreal Canadiens', away='Columbus Blue Jackets', team='MTL'),
        _q('Nicholas Suzuki', 'BET99', 185, home='Montreal Canadiens', away='Columbus Blue Jackets'),
        _q('N. Suzuki', 'DraftKings', 180, home='Montreal Canadiens', away='Columbus Blue Jackets', team='MTL'),
    ])
    _, summary = compare_odds(df, join_player_names=True)
    assert len(summary) == 1 and summary.iloc[0]['sportsbooks_compared'] == 3

    # Projected scorers (odds_scorers_v59.aggregate) merges nickname + initial without pid
    agg = oddsc.aggregate([
        {'player': 'Mike Matheson', 'team': 'MTL', 'game': 'CBJ @ MTL', 'book': 'FanDuel', 'american': 650, 'updated': ''},
        {'player': 'Michael Matheson', 'team': '', 'game': 'CBJ @ MTL', 'book': 'BET99', 'american': 625, 'updated': ''},
        {'player': 'M. Matheson', 'team': 'MTL', 'game': 'CBJ @ MTL', 'book': 'DraftKings', 'american': 640, 'updated': ''},
    ])
    assert len(agg) == 1 and agg[0]['n_books'] == 3
    assert agg[0]['books'] == {'FanDuel': 650, 'DraftKings': 640, 'BET99': 625}


def test_multi_prop_lines_and_bounded_caches():
    quotes = [
        _q('Arseny Gritsyuk', 'FanDuel', -110, home='Utah Mammoth', away='New Jersey Devils',
           market='player_shots_on_goal', selection='Over', line='1.5', team='NJD', start='2026-12-30T02:00:00Z'),
        _q('Arseniy Gritsyuk (NJD)', 'Bovada', -105, home='Utah Mammoth', away='New Jersey Devils',
           market='player_shots_on_goal', selection='Over', line='1.5', start='2026-12-30T02:00:00Z'),
        _q('Arseny Gritsyuk', 'DraftKings', 150, home='Utah Mammoth', away='New Jersey Devils',
           market='player_points', selection='Over', line='0.5', team='NJD', start='2026-12-30T02:00:00Z'),
    ]
    rows = _rows(quotes, market_filter='All player props')
    assert len(rows) == 2
    sog = next(r for r in rows if r['market'] == 'Shots On Goal')
    assert sog['label'] == 'Arseny Gritsyuk · Over 1.5' and sog['jersey'] == 81
    assert sog['prices'] == {'FanDuel': -110, 'Bovada': -105}
    for info in pn.cache_info().values():
        assert info.maxsize is not None and info.maxsize <= 16384


def test_kovacevic_and_podkolzin_merge_across_all_three_odds_tab_paths():
    """Johnathan/Jonathan Kovacevic (NJD #8) and Vasily/Vasili Podkolzin (EDM #92) merge in board, scanner, and scorers."""
    import edgelab_prices_v60 as elp

    # Full Unicode NFKD + extended Latin folding across every Odds-page name key path
    for variant in ('Jonathan Kovačević', 'Johnathan Kovacevic', 'Kovačević, Jonathan'):
        assert pn.match_key(variant).endswith('kovacevic')
        assert oddsc.norm_name(variant).endswith('kovacevic')
    assert pn.fold_key('Đorđe Kovačević') == 'dorde kovacevic'
    assert elp.name_key('Đorđe Kovačević') == 'dorde kovacevic'
    assert elp.name_key('Jonas Røndbjerg') == 'jonas rondbjerg'

    extra_games = GAMES + [
        {'Game ID': 2026020640, 'Away': 'EDM', 'Home': 'BOS', 'Start (UTC)': '2026-12-30T00:30:00Z', 'Status': 'FUT'},
    ]
    extra_rankings = RANKINGS + [
        {'Player': 'Johnathan Kovacevic', 'Player ID': 8480192, 'Team': 'NJD', 'Jersey': 8, 'Position': 'D'},
        {'Player': 'Vasily Podkolzin', 'Player ID': 8481529, 'Team': 'EDM', 'Jersey': 92, 'Position': 'RW'},
    ]
    j_idx = ob.jersey_index(extra_rankings)

    kov_quotes = [
        _q('Johnathan Kovacevic', 'DraftKings', 2800, home='Utah Mammoth', away='New Jersey Devils', start='2026-12-30T02:00:00Z'),
        _q('Johnathan Kovacevic', 'Fanatics', 2800, home='Utah Mammoth', away='New Jersey Devils', start='2026-12-30T02:00:00Z'),
        _q('Jonathan Kovacevic', 'BetRivers', 800, home='Utah Mammoth', away='New Jersey Devils', start='2026-12-30T02:00:00Z'),
        _q('Jonathan Kovačević', 'Unibet', 800, home='Utah Mammoth', away='New Jersey Devils', start='2026-12-30T02:00:00Z'),
        _q('Kovacevic, Jonathan', 'Bally Bet', 800, home='Utah Mammoth', away='New Jersey Devils', start='2026-12-30T02:00:00Z'),
        _q('J. Kovacevic', 'betPARX', 820, home='Utah Mammoth', away='New Jersey Devils', start='2026-12-30T02:00:00Z'),
    ]
    pod_quotes = [
        _q('Vasily Podkolzin (EDM)', 'Bovada', 450, home='Boston Bruins', away='Edmonton Oilers', start='2026-12-30T00:30:00Z'),
        _q('Vasili Podkolzin', 'BetRivers', 460, home='Boston Bruins', away='Edmonton Oilers', start='2026-12-30T00:30:00Z'),
    ]

    # 1. Multi-book Odds Board (also verifies blank team_code is filled from roster -> NJD #8, EDM #92)
    canon = ob.normalize(pd.DataFrame(kov_quotes + pod_quotes), extra_games, DAY, now=NOW, market_filter=ob.ANYTIME_GOAL)[0]
    rows = ob.build_rows(canon, jerseys=j_idx)
    by = {r['label']: r for r in rows}
    assert set(by) == {'Johnathan Kovacevic', 'Vasily Podkolzin'}
    assert by['Johnathan Kovacevic']['team_code'] == 'NJD' and by['Johnathan Kovacevic']['jersey'] == 8
    assert by['Johnathan Kovacevic']['n'] == 6
    assert by['Vasily Podkolzin']['team_code'] == 'EDM' and by['Vasily Podkolzin']['jersey'] == 92
    assert by['Vasily Podkolzin']['n'] == 2
    assert ob.audit_duplicates(rows, jerseys=j_idx) == []

    # 2. Market Scanner (playbook_odds.compare_odds with roster)
    _, summary = compare_odds(pd.DataFrame(kov_quotes + pod_quotes), join_player_names=True, roster=extra_rankings)
    sby = {r['player']: r for _, r in summary.iterrows()}
    assert set(sby) == {'Johnathan Kovacevic', 'Vasily Podkolzin'}
    assert sby['Johnathan Kovacevic']['sportsbooks_compared'] == 6 and sby['Johnathan Kovacevic']['team'] == 'NJD'
    assert sby['Vasily Podkolzin']['sportsbooks_compared'] == 2 and sby['Vasily Podkolzin']['team'] == 'EDM'

    # 3. Projected Scorers (odds_scorers_v59.aggregate with roster)
    agg_in = [{'player': q['player'], 'team': q['team'], 'game': 'NJD @ UTA',
               'book': q['sportsbook'], 'american': q['american_odds'], 'updated': q['updated_at']}
              for q in kov_quotes]
    agg = oddsc.aggregate(agg_in, roster=extra_rankings)
    assert len(agg) == 1
    assert agg[0]['player'] == 'Johnathan Kovacevic' and agg[0]['team'] == 'NJD' and agg[0]['n_books'] == 6


def test_roster_identity_catches_unseen_one_char_typo_across_all_paths_and_audit_detects_unmerged():
    """A 1-char first-name typo on a unique-surname defenseman resolves to the same NHL roster ID in all 3 paths."""
    rankings = RANKINGS + [
        {'Player': 'Johnathan Kovacevic', 'Player ID': 8480192, 'Team': 'NJD', 'Jersey': 8, 'Position': 'D'},
        {'Player': 'Brenden Dillon', 'Player ID': 8475455, 'Team': 'NJD', 'Jersey': 5, 'Position': 'D'},
    ]
    j_idx = ob.jersey_index(rankings)
    # 'Brendan Dillon' vs 'Brenden Dillon' is not in _FIRST_NAME_EQUIV -> caught by RosterIndex 1-edit-distance!
    quotes = [
        _q('Brenden Dillon', 'DraftKings', 1400, home='Utah Mammoth', away='New Jersey Devils', start='2026-12-30T02:00:00Z'),
        _q('Brendan Dillon', 'BetRivers', 1350, home='Utah Mammoth', away='New Jersey Devils', start='2026-12-30T02:00:00Z'),
        # Brothers stay separate
        _q('Jack Hughes', 'FanDuel', 135, home='Utah Mammoth', away='New Jersey Devils', team='NJD', start='2026-12-30T02:00:00Z'),
        _q('Luke Hughes', 'FanDuel', 650, home='Utah Mammoth', away='New Jersey Devils', team='NJD', start='2026-12-30T02:00:00Z'),
        # Guarded Dmitri/Dmitry stays separate for non-listed players
        _q('Dmitri Otherplayer', 'FanDuel', 500, home='Utah Mammoth', away='New Jersey Devils', team='NJD', start='2026-12-30T02:00:00Z'),
        _q('Dmitry Otherplayer', 'DraftKings', 520, home='Utah Mammoth', away='New Jersey Devils', team='NJD', start='2026-12-30T02:00:00Z'),
    ]
    rows = _rows(quotes, jerseys=j_idx)
    by = {r['label']: r for r in rows}
    assert 'Brenden Dillon' in by and 'Brendan Dillon' not in by
    assert by['Brenden Dillon']['team_code'] == 'NJD' and by['Brenden Dillon']['jersey'] == 5 and by['Brenden Dillon']['n'] == 2
    assert 'Jack Hughes' in by and 'Luke Hughes' in by
    assert 'Dmitri Otherplayer' in by and 'Dmitry Otherplayer' in by
    assert ob.audit_duplicates(rows, jerseys=j_idx) == []

    # Same merge in compare_odds and aggregate when roster is passed
    _, summary = compare_odds(pd.DataFrame(quotes[:2]), join_player_names=True, roster=rankings)
    assert len(summary) == 1 and summary.iloc[0]['player'] == 'Brenden Dillon' and summary.iloc[0]['sportsbooks_compared'] == 2
    agg = oddsc.aggregate([
        {'player': 'Brenden Dillon', 'team': '', 'game': 'NJD @ UTA', 'book': 'DraftKings', 'american': 1400, 'updated': ''},
        {'player': 'Brendan Dillon', 'team': '', 'game': 'NJD @ UTA', 'book': 'BetRivers', 'american': 1350, 'updated': ''},
    ], roster=rankings)
    assert len(agg) == 1 and agg[0]['player'] == 'Brenden Dillon' and agg[0]['team'] == 'NJD' and agg[0]['n_books'] == 2

    # Verify audit_duplicates flags an intentionally unmerged duplicate row pair
    fake_dups = [
        {'kind': 'prop', 'game_key': '2026020634', 'away': 'NJD', 'home': 'UTA', 'market': 'Anytime goal',
         'label': 'Johnathan Kovacevic', 'team_code': 'NJD', 'jersey': 8},
        {'kind': 'prop', 'game_key': '2026020634', 'away': 'NJD', 'home': 'UTA', 'market': 'Anytime goal',
         'label': 'Jonathan Kovacevic', 'team_code': '', 'jersey': None},
    ]
    findings = ob.audit_duplicates(fake_dups, jerseys=j_idx)
    assert len(findings) == 1 and findings[0]['reason'] == 'same_roster_id'


def test_reversed_last_first_without_comma_max_maxim_and_surname_typo_across_all_surfaces():
    """Live Jan 1 2027 variants:
    - Reversed 'Last First' without comma ('Michkov Matvei', 'Yurov Danila')
    - Max vs Maxim ('Max Shabanov' + 'Maxim V. Shabanov' + 'Maxim Shabanov (MIN)') while Max/Maxwell stays separate
    - 1-char surname typo with identical first name ('Rieger Lorentz' <-> 'Rieger Lorenz')
    - Clean display without Jr. ('Aleksander Barkov Jr.' -> 'Aleksander Barkov')
    - Mixed Bovada suffix + comma + '#jersey' tag with consensus, shortest-favorite, and jersey display verification.
    """
    import jersey_v61 as jy

    assert not oddsc.names_alias('Max Someone', 'Maxwell Someone')
    assert oddsc.names_alias('Max Shabanov', 'Maxim Shabanov')
    assert oddsc.names_alias('Michkov Matvei', 'Matvei Michkov')
    assert oddsc.surname_typo_match('Rieger Lorentz', 'Rieger Lorenz')
    assert not oddsc.surname_typo_match('Jack Hughes', 'Luke Hughes')

    games = [
        {'Game ID': 2026020701, 'Away': 'PHI', 'Home': 'SJS', 'Start (UTC)': '2026-12-30T03:00:00Z', 'Status': 'FUT'},
        {'Game ID': 2026020702, 'Away': 'MIN', 'Home': 'PIT', 'Start (UTC)': '2026-12-30T00:00:00Z', 'Status': 'FUT'},
        {'Game ID': 2026020703, 'Away': 'FLA', 'Home': 'NSH', 'Start (UTC)': '2026-12-30T01:00:00Z', 'Status': 'FUT'},
    ]
    # Simulate public NHL roster enrichment on top of empty snapshot rankings
    roster_by_team = {
        'PHI': [{'Player': 'Matvei Michkov', 'Player ID': 8484387, 'Team': 'PHI', 'Jersey': 39, 'Position': 'R'}],
        'MIN': [
            {'Player': 'Danila Yurov', 'Player ID': 8483525, 'Team': 'MIN', 'Jersey': 22, 'Position': 'C'},
            {'Player': 'Maxim Shabanov', 'Player ID': 8485704, 'Team': 'MIN', 'Jersey': 49, 'Position': 'R'},
            {'Player': 'Rieger Lorenz', 'Player ID': 8483496, 'Team': 'MIN', 'Jersey': 61, 'Position': 'L'},
            {'Player': 'Marcus Foligno', 'Player ID': 8475220, 'Team': 'MIN', 'Jersey': 17, 'Position': 'L'},
            {'Player': 'Nick Foligno', 'Player ID': 8473422, 'Team': 'MIN', 'Jersey': 71, 'Position': 'L'},
        ],
        'FLA': [{'Player': 'Aleksander Barkov', 'Player ID': 8477493, 'Team': 'FLA', 'Jersey': 16, 'Position': 'C'}],
    }
    enriched = jy.merge_roster_records([], roster_by_team)
    j_idx = ob.jersey_index(enriched)

    quotes = [
        # Reversed order without comma + Bovada suffix + comma + #39 jersey tag
        _q('Matvei Michkov', 'DraftKings', 180, home='San Jose Sharks', away='Philadelphia Flyers', start='2026-12-30T03:00:00Z'),
        _q('Matvei Michkov (PHI)', 'Bovada', 185, home='San Jose Sharks', away='Philadelphia Flyers', start='2026-12-30T03:00:00Z'),
        _q('Michkov Matvei', 'BET99', 182, home='San Jose Sharks', away='Philadelphia Flyers', start='2026-12-30T03:00:00Z'),
        _q('Michkov, Matvei #39', 'FanDuel', 184, home='San Jose Sharks', away='Philadelphia Flyers', start='2026-12-30T03:00:00Z'),
        # Yurov reversed
        _q('Danila Yurov', 'DraftKings', 260, home='Pittsburgh Penguins', away='Minnesota Wild', start='2026-12-30T00:00:00Z'),
        _q('Yurov Danila', 'BET99', 250, home='Pittsburgh Penguins', away='Minnesota Wild', start='2026-12-30T00:00:00Z'),
        # Max vs Maxim + middle initial + Bovada suffix
        _q('Maxim Shabanov', 'FanDuel', 300, home='Pittsburgh Penguins', away='Minnesota Wild', start='2026-12-30T00:00:00Z'),
        _q('Maxim V. Shabanov', 'BET99', 310, home='Pittsburgh Penguins', away='Minnesota Wild', start='2026-12-30T00:00:00Z'),
        _q('Maxim Shabanov (MIN)', 'Bovada', 305, home='Pittsburgh Penguins', away='Minnesota Wild', start='2026-12-30T00:00:00Z'),
        _q('Max Shabanov', 'ReBet', 320, home='Pittsburgh Penguins', away='Minnesota Wild', start='2026-12-30T00:00:00Z'),
        # 1-char surname typo
        _q('Rieger Lorenz', 'FanDuel', 500, home='Pittsburgh Penguins', away='Minnesota Wild', start='2026-12-30T00:00:00Z'),
        _q('Rieger Lorentz', 'BetRivers', 520, home='Pittsburgh Penguins', away='Minnesota Wild', start='2026-12-30T00:00:00Z'),
        # Generational suffix cleanup (even without roster)
        _q('Aleksander Barkov', 'FanDuel', 140, home='Nashville Predators', away='Florida Panthers', start='2026-12-30T01:00:00Z'),
        _q('Aleksander Barkov Jr.', 'Sportzino', 145, home='Nashville Predators', away='Florida Panthers', start='2026-12-30T01:00:00Z'),
        # Brothers stay separate
        _q('Marcus Foligno', 'FanDuel', 400, home='Pittsburgh Penguins', away='Minnesota Wild', start='2026-12-30T00:00:00Z'),
        _q('Nick Foligno', 'FanDuel', 420, home='Pittsburgh Penguins', away='Minnesota Wild', start='2026-12-30T00:00:00Z'),
    ]
    df = pd.DataFrame(quotes)

    # 1. Multi-book board (with enriched roster)
    canon = ob.normalize(df, games, DAY, now=NOW, market_filter=ob.ANYTIME_GOAL)[0]
    rows = ob.build_rows(canon, jerseys=j_idx)
    by = {r['label']: r for r in rows}
    assert set(by) == {
        'Matvei Michkov', 'Danila Yurov', 'Maxim Shabanov',
        'Rieger Lorenz', 'Aleksander Barkov', 'Marcus Foligno', 'Nick Foligno',
    }
    assert by['Matvei Michkov']['jersey'] == 39 and by['Matvei Michkov']['n'] == 4 and by['Matvei Michkov']['team_code'] == 'PHI'
    assert by['Danila Yurov']['jersey'] == 22 and by['Danila Yurov']['n'] == 2 and by['Danila Yurov']['team_code'] == 'MIN'
    assert by['Maxim Shabanov']['jersey'] == 49 and by['Maxim Shabanov']['n'] == 4 and by['Maxim Shabanov']['team_code'] == 'MIN'
    assert by['Rieger Lorenz']['jersey'] == 61 and by['Rieger Lorenz']['n'] == 2 and by['Rieger Lorenz']['team_code'] == 'MIN'
    assert by['Aleksander Barkov']['jersey'] == 16 and by['Aleksander Barkov']['n'] == 2 and by['Aleksander Barkov']['team_code'] == 'FLA'
    assert ob.audit_duplicates(rows, jerseys=j_idx) == []

    # Consensus & shortest-favorite boxes use the combined merged books, and HTML renders jerseys
    tc = ob.tightest_consensus(rows)
    sf = ob.shortest_favorite(rows)
    assert tc is not None and tc['label'] == 'Matvei Michkov' and tc['n'] == 4 and tc['spread'] == 5
    assert sf is not None and sf['label'] == 'Aleksander Barkov' and sf['n'] == 2
    html = ob.table_html(rows, ob.books(rows), market=ob.market_title(ob.ANYTIME_GOAL))
    for num in ('#39', '#22', '#49', '#61', '#16'):
        assert num in html

    # Without roster, Barkov still strips Jr. and all 4 pairs still merge cleanly
    rows_no_roster = ob.build_rows(canon, jerseys=None)
    assert {r['label'] for r in rows_no_roster} == {
        'Matvei Michkov', 'Danila Yurov', 'Maxim Shabanov',
        'Rieger Lorentz', 'Aleksander Barkov', 'Marcus Foligno', 'Nick Foligno',
    }

    # 2. Market scanner (compare_odds with enriched roster)
    _, summary = compare_odds(df, join_player_names=True, roster=enriched)
    sby = {r['player']: int(r['sportsbooks_compared']) for _, r in summary.iterrows()}
    assert sby['Matvei Michkov'] == 4
    assert sby['Danila Yurov'] == 2
    assert sby['Maxim Shabanov'] == 4
    assert sby['Rieger Lorenz'] == 2
    assert sby['Aleksander Barkov'] == 2

    # 3. Projected scorers (oddsc.load passes roster to aggregate)
    sc = oddsc.load(DAY, games, enriched, df, lambda *a, **kw: ([], []), now=NOW)
    pby = {r['player']: r['n_books'] for r in sc['rows']}
    assert pby['Matvei Michkov'] == 4
    assert pby['Danila Yurov'] == 2
    assert pby['Maxim Shabanov'] == 4
    assert pby['Rieger Lorenz'] == 2
    assert pby['Aleksander Barkov'] == 2
