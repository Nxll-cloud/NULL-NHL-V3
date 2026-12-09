from mgm_333_history import summarize


def _record(day, entries, *, final=True, scan='23:00:00+00:00'):
    return {
        'day': day,
        'games': {'1': {'away': 'BOS', 'home': 'NYR', 'final': final, 'start': f'{day}T23:30:00+00:00'}},
        'books': {'MGM': 'BetMGM', 'DK': 'DraftKings'},
        'scans': [[f'{day}T{scan}', 'propline']],
        'players': {str(pid): [f'Player {pid}', 'BOS', 'C', None, None, None,
                               [0, .21, 333, 'MGM', 2, 20, 0, ''], result]
                    for pid, result, _ in entries},
        'book_prices': {str(pid): quotes for pid, _, quotes in entries if quotes is not None},
    }


def test_uses_specific_book_and_strict_pregame_final_played():
    regular = _record('2026-12-05', [
        (1, 1, {'MGM': 333, 'DK': 210}),
        (2, 0, {'MGM': 333, 'DK': 210}),
        (3, 1, {'MGM': 300, 'DK': 333}),
        (4, 0, {'MGM': 365}),
        (5, 1, {'MGM': 366}),
        (6, 'void', {'MGM': 333}),
        (7, None, {'MGM': 333}),
        (8, 1, {'DK': 333}),
        (9, 1, None),
        (10, True, {'MGM': 333}),
        (11, 1, {'MGM': 333, 'Bet MGM': 345}),
    ])
    post = _record('2026-12-06', [(1, 1, {'MGM': 333})], scan='23:30:00+00:00')
    missing_zone = _record('2026-12-07', [(1, 1, {'MGM': 333})], scan='23:00:00')
    not_final = _record('2026-12-08', [(1, 1, {'MGM': 333})], final=False)
    old = _record('2026-11-08', [(1, 1, {'MGM': 333})])
    selected = _record('2026-12-09', [(1, 1, {'MGM': 333}), (2, 0, {'MGM': 333})])
    future = _record('2026-12-10', [(1, 1, {'MGM': 333})])
    summary = summarize('2026-12-09', [regular, regular, post, missing_zone, not_final, old, selected, future])
    assert summary == {'counts': {'exact': [1, 2], 'nearby': [1, 2]}, 'days': 1,
                       'selected_players': ['Player 1', 'Player 2'], 'positions': {'C': 2},
                       'matchups': {'BOS @ NYR': 2}}


def test_draftkings_only_coverage_is_zero_even_if_best_quote_claims_mgm():
    summary = summarize('2026-12-09', [_record('2026-12-08', [(1, 1, {'DK': 333})])])
    assert summary['days'] == 0
    assert summary['counts'] == {'exact': [0, 0], 'nearby': [0, 0]}


def test_current_slate_profile_shows_sourced_context_without_guessing():
    from datetime import datetime
    from mgm_333_history import slate_profile

    now = datetime.fromisoformat('2026-12-09T20:00:00+00:00')
    games = [{'Away': 'BOS', 'Home': 'NYR', 'Start (UTC)': '2026-12-09T23:30:00+00:00'},
             {'Away': 'BUF', 'Home': 'DET', 'Start (UTC)': '2026-12-09T19:30:00+00:00'}]
    base = {'game': 'BOS @ NYR', 'books': {'BetMGM': 333}, 'updated': '2026-12-09T19:00:00+00:00'}
    first = {**base, 'player': 'A', 'pid': '111.0', 'position': 'RD'}
    second = {**base, 'player': 'B', 'pid': 222, 'position': 'D'}
    unknown = {**base, 'player': 'Unknown'}
    wrong_book = {**base, 'player': 'DraftKings match', 'books': {'DraftKings': 333}}
    started = {**base, 'player': 'Started', 'game': 'BUF @ DET'}
    future = {**base, 'player': 'Future quote', 'updated': '2026-12-09T21:00:00+00:00'}
    rows = [first, second, unknown, first, wrong_book, started, future]
    stories = [
        {'pid': 111, 'tag': 'MILESTONE', 'story': 'One goal from a milestone', 'source': 'NHL'},
        {'pid': 222, 'tag': 'MILESTONE', 'story': 'One point from a milestone', 'source': 'NHL'},
        {'pid': 222, 'tag': 'NEWS', 'story': 'Example news', 'source': 'ESPN'},
        {'pid': 222, 'tag': 'OTHER', 'story': 'Unverified'},
        {'player': 'Unknown', 'tag': 'NEWS', 'story': 'Team news', 'source': 'ESPN'},
    ]
    numbers = {111: {'jersey': '#3', 'life_path': '21/3', 'matches': ['D 3'], 'known': True},
               222: {'jersey': '#17', 'life_path': '33', 'matches': ['D 3', '#17'], 'known': True}}
    profile = slate_profile({'rows': rows}, games, now, {111: 'SWE'}, stories, numbers)
    assert profile['symbolic_matches'] == {'D 3': 2, '#17': 1}
    assert profile['rows'][0]['Life Path'] == '21/3'
    assert profile['rows'][2]['Jersey'] == '—'
    assert profile['positions'] == {'D': 2}
    assert profile['birth_countries'] == {'SWE': 1}
    assert profile['storyline_tags'] == {'MILESTONE': 2, 'NEWS': 1}
    assert profile['rows'][0]['Birth country'] == 'SWE'
    assert profile['rows'][2]['Sourced storylines'] == '—'
    assert 'ESPN' in profile['rows'][1]['Sourced storylines']
    assert len(profile['rows']) == 3


def test_profiles_books_hockey_and_numbers_in_one_responsive_card():
    from datetime import datetime
    from mgm_333_history import section_html, slate_profile
    from pp_lineups import Projections
    g = {'Away': 'BOS', 'Home': 'NYR', 'Game ID': 22, 'Start (UTC)': '2026-12-10T02:00:00+00:00'}
    now = datetime.fromisoformat('2026-12-09T20:00:00+00:00')
    top = {'game': 'BOS @ NYR', 'team': 'BOS', 'books': {'BetMGM': 333, 'DK': 333, 'FD': 275}}
    odds = {'rows': [{**top, 'pid': 1, 'player': '<Test Player>'},
                     {**top, 'pid': 2, 'player': 'Second Player'},
                     {**top, 'pid': 3, 'player': 'Opposing Player', 'team': 'NYR'}]}
    ctx = {'starters': {('BOS', 'NYR'): {'NYR': {'status': 'probable', 'goalie': 'Goalie A'}}}}
    pp = Projections([g], [{'game_id': 22, 'team': 'BOS', 'player_id': 1, 'unit': 1,
                            'updated_at': '2026-12-09T19:00:00+00:00', 'source': 'Test'}], now)
    logs = {1: [{'date': '2026-12-08', 'shots': 3, 'toi_seconds': 900}, {'date': '2026-12-09', 'shots': 8}]}
    numbers = {1: {'jersey': '#27', 'life_path': '11/2', 'matches': ['Day 2']},
               2: {'matches': ['Day 2']}}
    profile = slate_profile(odds, [g], now, numbers=numbers, logs=logs, pp=pp, ctx=ctx)
    assert profile['goalies'] == {'Goalie A (Probable) · BOS @ NYR': 2}
    assert profile['units'] == {'Projected PP1': 1}
    html = section_html(profile)
    for expected in ('3 SOG in last 1', '15.0 min/game', '1 exact ties', '2 other book(s)',
                     'Jersey #27', 'Life Path 11/2', 'Day 2 (2)', 'Same opposing goalie',
                     '&lt;Test Player&gt;', 'do not change projections'):
        assert expected in html
    assert '<Test Player>' not in html


def test_profile_uses_same_board_market_and_keeps_started_quotes_labeled():
    from datetime import datetime
    import pandas as pd
    from mgm_333_history import board_market, section_html, slate_profile
    day = '2026-12-09'
    start = day + 'T18:00:00Z'
    now = datetime.fromisoformat(day+'T20:00:00+00:00')
    g = {'Away': 'BOS', 'Home': 'NYR', 'Game ID': 1, 'Start (UTC)': start}
    base = {'commence_time': start, 'home_team': 'New York Rangers', 'away_team': 'Boston Bruins',
            'event_id': 'game', 'player': 'A Player', 'team': 'BOS', 'market': 'player_goal_scorer_anytime',
            'american_odds': '+333', 'sportsbook': 'BetMGM', 'selection': 'yes', 'line': '',
            'updated_at': day+'T17:30:00Z'}
    one = pd.DataFrame([base, dict(base, player='Not a match', sportsbook='DraftKings')])
    first = pd.DataFrame([dict(base, market='player_goal_scorer_first')])
    odds, schedule = board_market(one, [g], day, now=now, first_quotes=first)
    assert len(odds['rows']) == 2
    profile = slate_profile(odds, schedule, now, include_started=True)
    assert len(profile['rows']) == 1 and profile['rows'][0]['Started']
    assert profile['rows'][0]['Markets'] == ['Anytime goal', 'First goal']
    assert 'Started; board quote may be stale' in section_html(profile)
