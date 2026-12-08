import scoring_drought_watch as sdw


def test_watch_requires_drought_and_sustained_shots_instead_of_drought_alone():
    games = [{'Away': 'NJ', 'Home': 'VAN'}]
    rows = [{'Player': n, 'Player ID': i, 'Team': 'VAN'} for i, n in enumerate(
        ('High Volume', 'Low Volume', 'Just Scored', 'Missed Games', 'All Season'), 1)]

    def log(events):
        return [{'date': f'2026-11-{i:02d}', 'goals': g, 'shots': s} for i, (g, s) in enumerate(events, 1)]

    data = {1: log([(1, 2)] + [(0, 3)] * 5), 2: log([(0, 1)] * 10),
            3: log([(0, 6)] * 5 + [(1, 6)]), 4: log([(0, 7)] * 4), 5: log([(0, 3)] * 5)}
    groups = sdw.build(rows, data, games)
    assert [p['player'] for p in groups[0][2]] == ['All Season', 'High Volume']
    html = sdw.section_html(groups, 5, 5)
    assert '5+ games without a goal' in html and 'Last goal 2026-11-01' in html
    assert 'does not increase the scoring probability' in html
    assert 'Low Volume' not in html and 'Missed Games' not in html


def test_due_watch_no_missing_data_guesses_and_no_unscheduled_players():
    rows = [{'Player': 'No logs', 'Player ID': 1, 'Team': 'VAN'}]
    games = [{'Away': 'CBJ', 'Home': 'TBL'}]
    assert sdw.build(rows, {}, games) == []
    assert 'Pregame game logs unavailable' in sdw.section_html([], 0, 1)
