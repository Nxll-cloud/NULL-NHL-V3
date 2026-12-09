from datetime import datetime, timedelta

import numbers_longshot as n


def test_selection_spreads_games_and_never_reuses_team():
    pool = [dict(pid=i, team=t, game=g, p=p) for i, t, g, p in
            [(1,'A','1',.35),(2,'B','1',.34),(3,'A','1',.33),(4,'C','2',.32),(5,'D','3',.13),(6,'E','4',.12)]]
    assert [x['pid'] for x in n.select(pool)] == [1,4,5,6]
    assert [x['pid'] for x in n.select(pool[:-1])] == [1,2,4,5]
    assert not n.select(pool[:4])


def test_consensus_needs_three_quotes_and_one_outlier_does_not_qualify_a_short_price():
    assert n.market_summary({'A': 333}) is None
    m = n.market_summary({'A': 500, 'B': 240, 'C': 230})
    assert m['consensus_price'] == 240 and m['raw'] > n.odds.implied(300)
    assert m['longest'] == 'A' and m['spread'] > .10
    assert n.market_summary({'A': 300, 'B': 300, 'C': 300})['wide'] is False


def test_frozen_consensus_card_and_pregame_guard(monkeypatch):
    day = '2026-12-09'
    offer = f'{day}T14:00:00+00:00'
    start = n.ac._time(f'{day}T22:00:00+00:00')
    slate = dict(day=day, updated_at=offer, games=[
        {'Game ID': 1, 'Away': 'AAA', 'Home': 'BBB'},
        {'Game ID': 2, 'Away': 'CCC', 'Home': 'DDD'}])
    model = dict(day=day, first_start=start.isoformat(), frozen_at=offer, snapshot_at=offer, players=[
        [1, 'Name A', 'AAA', .28, 1], [2, 'Name B', 'BBB', .28, 2],
        [3, 'Name C', 'CCC', .2, 3], [4, 'Name D', 'DDD', .19, 4]])
    model['content_hash'] = n.acc.content_hash(model)
    prices = {str(k): {'A': 300,'B': 300,'C': 300} for k in range(1, 5)}
    prices['1'] = {'A': 900,'B': 300,'C': 200}
    monkeypatch.setattr(n.ac, 'weight_for', lambda *args: (.5,20))
    monkeypatch.setattr(n.numbers, 'matches', lambda *args: {str(k): {'gem': ['D 4']} for k in range(1,5)})
    now = start - timedelta(seconds=1)
    data = n.build(day, slate, model, prices, (), (), now)
    assert data['mode'] == 'consensus-v1' and len(data['picks']) == len(data['baseline']) == 4
    assert [x['pid'] for x in data['picks']] == [1,2,3,4]
    assert data['picks'][0]['p'] == round(.75 * .28 + .25 * .215,5)
    assert data['picks'][1]['p'] == round(.5 * .28 + .5 * .215,5)
    assert all(x['tags'] and len(x['market']['books']) == 3 for x in data['picks'])
    assert n.build(day, slate, model, prices, (), (), now, preview=True)['frozen_at'] is None
    assert not n.build(day, slate, model, prices, (), (), start)
    html = n.section_html(data, slate['games'])
    assert html.count('<article class="npp-leg npt-leg') == 4
    assert 'npp-grid' in html and 'AAA @ BBB' in html and 'BBB vs AAA' in html
    assert 'Consensus +300' in html and 'Chance to score' in html and 'D 4' in html
    assert 'Wide disagreement' not in html and '3 books' not in html
    preview = n.section_html(dict(data, frozen_at=None))
    assert 'Live preview · not saved' in preview
    settled = n.section_html(dict(data, results={'1': 1, '2': 0, '3': 'void', '4': 1}))
    assert '2 of 4 legs hit' in settled and 'Did not play' in settled
    assert 'No qualifying four-leg card' in n.section_html(None)
    prices['2'] = {'A':-3233,'B':400,'C':410}
    assert not n.build(day, slate, model, prices, (), (), now)
    prices['2'] = {'A':400}
    assert not n.build(day, slate, model, prices, (), (), now)


def test_live_quotes_use_latest_fresh_price_of_each_book(monkeypatch):
    now = n.ac._time('2026-12-09T20:00:00+00:00')
    snap = dict(day='2026-12-09', games=[{'Away':'AAA', 'Home':'BBB'}])
    prices = [
        ('A', 300, '2026-12-09T19:25Z'), ('A', 390, '2026-12-09T18:30Z'),
        ('B', 450, '2026-12-09T17:30Z'), ('C', 420, '2026-12-09T19:30Z'),
        ('D', 425, '2026-12-09T20:30Z')]
    monkeypatch.setattr(n.odds, 'quotes_from_odds_api', lambda *_: [
        dict(pid='1', team='AAA', game='AAA @ BBB', book=book, american=a, updated=ts)
        for book,a,ts in prices])
    assert n.live_quotes('2026-12-09', snap, None, now) == {'1':{'A':300,'C':420}}


def test_settlement_does_not_change_picks_or_grade_unverified_game():
    legs = [{'pid': 1, 'game': 'a'}, {'pid': 2, 'game': 'a'}]
    rec = {'results': None, 'picks': legs, 'baseline': legs}
    model = {'final': True, 'results': {'strict_games': {'a': {'final': True, 'verified': False, 'scorers':[1]}}}}
    p = {'players': {'1':[None]*7+[1], '2':[None]*7+['void']}}
    assert n.settle(rec, p, model) == rec
    model['results']['strict_games']['a']['verified'] = True
    result = n.settle(rec, p, model)
    assert result['picks'] == legs and result['results'] == {'1':1, '2':'void'}
    p['players']['1'][-1] = None
    assert n.settle(rec, p, model) == rec
