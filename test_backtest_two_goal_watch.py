from copy import deepcopy

from backtest_two_goal_watch import poisson_two_from_anytime, read_slate, summarize


def _entry():
    return {
        'day': '2026-12-01', 'final': True, 'n_players': 2, 'games': ['g'],
        'frozen_at': '2026-12-01T17:00:00Z', 'snapshot_at': '2026-12-01T16:00:00Z',
        'first_start': '2026-12-01T18:00:00Z',
        'players': [[1, 'A', 'X', 0.4, 1, 2], [2, 'B', 'Y', 0.25, 2, 1]],
        'results': {'n_games': 1, 'scorers': [[1, 'A', 'X', 2], [2, 'B', 'Y', 1]]},
    }


def test_pregame_and_completion_guards():
    valid = _entry()
    assert read_slate(valid)
    for field, value in [
        ('frozen_at', valid['first_start']), ('snapshot_at', '2026-12-01T19:00:00Z'),
        ('first_start', '2026-12-01T18:00:00'), ('final', False), ('compacted', True),
        ('games', ['g', 'h']), ('n_players', 3),
    ]:
        invalid = deepcopy(valid)
        invalid[field] = value
        assert read_slate(invalid) is None


def test_two_goals_not_one_are_hits():
    slate = read_slate(_entry())
    result = summarize([slate], top=1)
    assert result['top_slots'] == 1 and result['multi_goal_rows'] == 1
    assert result['model_top_hits'] == 1 and result['np_top_hits'] == 0
    assert result['observed_2plus_rate'] == 0.5
    assert 0 < poisson_two_from_anytime(0.25) < poisson_two_from_anytime(0.4) < 0.4
