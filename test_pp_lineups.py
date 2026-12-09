from datetime import datetime, timezone

from pp_lineups import Projections, load


GAME = {'Game ID': 2026020496, 'Away': 'DET', 'Home': 'NJD',
        'Start (UTC)': '2026-12-10T00:00:00Z'}
NOW = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
FIRST = {'game_id': 2026020496, 'team': 'DET', 'player_id': 8478042,
         'unit': 1, 'updated_at': '2026-12-08T17:18:08Z', 'source': 'Daily Faceoff'}


def test_projects_exact_game_team_and_id_and_escapes_source():
    p = Projections([GAME], [dict(FIRST, source='Provider <projection>')], NOW)
    assert 'Projected PP1' in p.badge(GAME, 'DET', FIRST['player_id'])
    assert '&lt;projection&gt;' in p.badge(GAME, 'DET', FIRST['player_id'])
    assert 'Projected PP1' in p.badge({'away': 'DET', 'home': 'NJD'}, 'DET', FIRST['player_id'])
    assert p.badge(GAME, 'NJD', FIRST['player_id']) == ''
    assert p.badge(GAME, 'DET', 8480000) == ''
    assert p.badge(dict(GAME, **{'Game ID': 1234}), 'DET', FIRST['player_id']) == ''
    assert p.badge({'away':'DET', 'home':'NJD', 'start':'2026-12-10T01:00:00Z'}, 'DET', FIRST['player_id']) == ''


def test_stale_future_and_conflicts_are_not_guessed():
    for rows in ([dict(FIRST, updated_at="2026-12-06T17:00:00Z")], [dict(FIRST, updated_at="2026-12-09T11:00:00Z")], [FIRST, dict(FIRST, unit=2)]):
        assert not Projections([GAME], rows, NOW).badge(GAME, "DET", FIRST["player_id"])


def test_dated_slate_does_not_reuse_yesterdays_badges():
    assert 'Projected PP1' in load('2026-12-09', [GAME], now=NOW).badge(GAME, 'DET', 8478042)
    assert not load('2026-12-10', [GAME], now=NOW).badge(GAME, 'DET', 8478042)
