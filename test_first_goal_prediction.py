from datetime import datetime, timezone
import json
import math

import pytest

import accuracy_v58 as accuracy
import first_goal_prediction as fg
import snapshot_store

DAY = '2026-12-09'
START = '2026-12-10T00:00:00+00:00'
BEFORE = datetime(2026, 12, 9, 23, tzinfo=timezone.utc)
AFTER = datetime(2026, 12, 10, 3, tzinfo=timezone.utc)
GAME = {'Game ID': 2026020496, 'Away': 'DET', 'Home': 'NJD', 'Start (UTC)': START, 'Status': 'FUT'}
GID = str(GAME['Game ID'])


def entry(**changes):
    e = {'schema': accuracy.SCHEMA, 'source': 'workflow', 'day': DAY,
         'frozen_at': '2026-12-09T22:00:00+00:00', 'snapshot_at': '2026-12-09T21:00:00+00:00',
         'first_start': START, 'games': [GID],
         'players': [[1, 'First & Favorite', 'DET', .30], [2, 'Later Favorite', 'NJD', .20],
                     [3, 'First Alternative', 'NJD', .10], [4, 'Lowest Pick', 'DET', .07]]} | changes
    e['content_hash'] = accuracy.content_hash(e)
    return e


def goal(pid, team_id, period, time, event_id, period_type='REG'):
    return {'eventId': event_id, 'sortOrder': event_id, 'typeDescKey': 'goal',
            'periodDescriptor': {'number': period, 'periodType': period_type}, 'timeInPeriod': time,
            'details': {'scoringPlayerId': pid, 'eventOwnerTeamId': team_id}}


def pbp(**changes):
    return {'id': int(GID), 'gameState': 'OFF', 'periodDescriptor': {'number': 3, 'periodType': 'REG'},
            'awayTeam': {'id': 11, 'abbrev': 'DET', 'score': 1},
            'homeTeam': {'id': 22, 'abbrev': 'NJD', 'score': 1},
            'rosterSpots': [{'playerId': 99, 'teamId': 22, 'firstName': {'default': 'Unknown'},
                             'lastName': {'default': '<Pick>'}}],
            'plays': [goal(1, 11, 2, '05:20', 90), goal(99, 22, 1, '18:21', 3)]} | changes


def test_freeze_uses_poisson_rates_separate_from_anytime_probabilities():
    data = fg.freeze(DAY, entry(), [GAME], BEFORE)
    picks = data['forecast']['games'][GID]['picks']
    assert [p[0] for p in picks] == [1, 2, 3, 4]
    total = sum(-math.log1p(-p[-1]) for p in entry()['players'])
    assert sum(p[-1] for p in picks) == pytest.approx(1 - math.exp(-total), abs=2e-7)
    assert picks[0][-1] == pytest.approx(-math.log1p(-.30) / total * (1 - math.exp(-total)), abs=1e-7)


@pytest.mark.parametrize('key,value', [
    ('source', 'workflow catch-up'), ('final', True), ('frozen_at', START), ('snapshot_at', START),
    ('first_start', '2026-12-10T01:00:00+00:00'), ('games', ['99']),
])
def test_cannot_freeze_unverified_or_not_pregame(key, value):
    assert fg.freeze(DAY, entry(**{key: value}), [GAME], BEFORE) is None
    assert fg.freeze(DAY, entry(), [GAME], AFTER) is None
    assert fg.freeze(DAY, entry(), [dict(GAME, Status='LIVE')], BEFORE) is None


def test_no_forecast_for_one_team_or_tampered_input():
    assert fg.freeze(DAY, entry(players=[[1, 'A', 'DET', .25]]), [GAME], BEFORE) is None
    changed = entry()
    changed['players'][0][3] = .33
    assert fg.freeze(DAY, changed, [GAME], BEFORE) is None


def test_official_result_requires_final_correct_game_and_complete_goal_scores():
    actual = fg.official_result(pbp(), GID, {'away': 'DET', 'home': 'NJD'})
    assert actual == {'status': 'first_goal', 'pid': 99, 'name': 'Unknown <Pick>', 'team': 'NJD',
                      'period': 1, 'time': '18:21'}
    for payload in (pbp(gameState='LIVE'), pbp(partial=True), pbp(id=22), pbp(plays=[]),
                    pbp(plays=[goal(1, 11, 2, '05:20', 90), goal(99, 22, 1, None, 3)])):
        assert fg.official_result(payload, GID, {'away': 'DET', 'home': 'NJD'}) is None


def test_shootout_winner_is_not_counted_as_a_first_goal():
    data = pbp(awayTeam={'id': 11, 'abbrev': 'DET', 'score': 0},
               homeTeam={'id': 22, 'abbrev': 'NJD', 'score': 1},
               periodDescriptor={'number': 5, 'periodType': 'SO'}, plays=[goal(99, 22, 5, '00:00', 90, 'SO')])
    assert fg.official_result(data, GID, {'away': 'DET', 'home': 'NJD'}) == {'status': 'no_goal'}


def test_workflow_freezes_once_and_settles_official_first_goal(tmp_path):
    snap_root, acc_root, root = (tmp_path / v for v in ('snap', 'acc', 'own'))
    snap_root.mkdir()
    (snap_root / f'{DAY}.json').write_text(json.dumps({'schema': snapshot_store.SCHEMA, 'day': DAY,
        'updated_at': '2026-12-09T21:00:00+00:00', 'games': [GAME], 'rankings': [{}]}))
    accuracy.save_entry(entry(), acc_root)
    calls = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return pbp()

    def fake_get(url, **kwargs):
        calls.append(url)
        return Response()

    fg.update(BEFORE, fake_get, root, acc_root, snap_root)
    saved = fg.load(DAY, root)
    assert saved['results'] == {} and not calls
    accuracy.save_entry(entry(players=[[1, 'Changed', 'DET', .8], [2, 'Changed', 'NJD', .1]]), acc_root)
    fg.update(BEFORE, fake_get, root, acc_root, snap_root)
    assert fg.load(DAY, root) == saved
    fg.update(AFTER, fake_get, root, acc_root, snap_root)
    actual = fg.load(DAY, root)
    assert len(calls) == 1 and calls[0].endswith(f'gamecenter/{GID}/play-by-play')
    assert actual['forecast'] == saved['forecast'] and actual['forecast_hash'] == saved['forecast_hash']
    assert actual['results'][GID]['pid'] == 99
    assert fg.track_record(fg.load_all(root)) == {'scored_games': 1, 'top1': 0, 'top3': 0, 'outside': 1, 'no_goal': 0}
    h = fg.section_html(DAY, actual, [actual], games=[GAME])
    assert 'DET @ NJD' in h and 'First &amp; Favorite' in h and 'More modeled skaters' in h
    assert 'Official first scorer: Unknown &lt;Pick&gt;' in h and 'Top pick hit 0/1' in h
    assert 'No verified pregame forecast was recorded' in fg.section_html(DAY, games=[GAME])
