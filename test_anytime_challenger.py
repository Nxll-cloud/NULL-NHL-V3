from datetime import datetime, timedelta, timezone

import accuracy_v58 as acc
import anytime_challenger as ch
import books_picks_v59 as books
import prediction_models_v59 as pm


def logs(i, result=True):
    start = datetime(2026, 11, 1, 22, tzinfo=timezone.utc) + timedelta(days=i)
    day = start.date().isoformat()
    freeze = (start - timedelta(hours=2)).isoformat()
    a = dict(day=day, first_start=start.isoformat(), frozen_at=freeze, snapshot_at=freeze,
             players=[[1, 'A', 'AAA', .2, 1], [2, 'B', 'BBB', .1, 2], [3, 'No quote', 'CCC', .3, 3]],
             final=result, results=dict(scorers=[[2, 'B', 'BBB']], fetched_at=(start + timedelta(hours=4)).isoformat()))
    b = dict(day=day, first_start=start.isoformat(), frozen_at=freeze, odds_updated=freeze,
             kind='frozen', rows=[[1, .1, 1], [2, .5, 1], [99, .8, 1]], source='DraftKings')
    a['content_hash'] = acc.content_hash(a)
    b['content_hash'] = books.content_hash(b)
    return a, b


def test_challenger_learns_on_earlier_slates_only_and_ranks_by_probability():
    hist = [logs(i) for i in range(20)]
    m, q = logs(20, False)
    ahead = logs(21)
    aa, bb = zip(*(hist + [(m, q), ahead]))
    out = ch.forecast(m, q, aa, bb)
    assert out['market_weight'] == .75 and out['n_slates'] == 20
    assert [r[0] for r in out['rows']] == [2, 1]
    assert pm.challenger_column(out, [])['rows'][0]['stat'] == '40.0%'
    assert 'Not yet proven' in pm.challenger_column(out, [])['source']


def test_challenger_requires_frozen_matched_prestart_market_and_settled_history():
    a, b = logs(20, False)
    h, q = zip(*(logs(i) for i in range(10)))
    assert ch.forecast(a, b, h, q)
    h[0]['results']['fetched_at'] = a['frozen_at']
    assert ch.forecast(a, b, h, q) is None
    assert not ch.paired(a, dict(b, rows=[[1, .99, 1]]))  # tamper breaks the hash
    b['odds_updated'] = b['first_start']
    b['content_hash'] = books.content_hash(b)
    assert not ch.paired(a, b)
