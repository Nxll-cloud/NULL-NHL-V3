from datetime import datetime, timedelta

import numbers_longshot as n


def test_selection_spreads_games_and_never_reuses_team():
    pool = [dict(pid=i, team=t, game=g, p=p) for i, t, g, p in
            [(1,'A','1',.35),(2,'B','1',.34),(3,'A','1',.33),(4,'C','2',.32),(5,'D','3',.13),(6,'E','4',.12)]]
    assert [x['pid'] for x in n.select(pool)] == [1,4,5,6]
    assert [x['pid'] for x in n.select(pool[:-1])] == [1,2,4,5]
    assert not n.select(pool[:4])


def test_frozen_card_positive_match_without_probability_boost_and_same_book(monkeypatch):
    day = '2026-12-09'
    offer = f'{day}T14:00:00+00:00'
    start = n.ac._time(f'{day}T22:00:00+00:00')
    teams = ['AAA', 'BBB', 'CCC', 'DDD']
    slate = dict(day=day, updated_at=offer, games=[
        {'Game ID': 1, 'Away': 'AAA', 'Home': 'BBB'},
        {'Game ID': 2, 'Away': 'CCC', 'Home': 'DDD'}])
    model = dict(day=day, first_start=start.isoformat(), frozen_at=offer)
    book = dict(day=day, frozen_at=offer, odds_updated=offer)
    scans = [[offer, 'feed']]
    paper = dict(day=day, scans=scans, books={'A':'One book','B':'Other book'},
                 players={str(k): ['Name', team, '', .2, .2, None, [0], None]
                          for k, team in enumerate(teams, 1)},
                 book_prices={str(k): {'A': 300 + k, 'B': 275} for k in range(1,5)})
    monkeypatch.setattr(n.ac, 'forecast', lambda *args: dict(source='Feed', rows=[
        (k, f'Name {k}', team, .3 - k / 100) for k,team in enumerate(teams,1)]))
    monkeypatch.setattr(n.numbers, 'matches', lambda *args: {str(k): {'gem': ['D 4']} for k in range(1,5)})
    data = n.build(day, slate, model, book, paper, (), (), start - timedelta(seconds=1))
    assert data['book'] == 'One book' and len(data['picks']) == len(data['baseline']) == 4
    assert [x['p'] for x in data['picks']] == [.29,.28,.27,.26]
    assert all(x['tags'] and x['odds'] >= n.MIN_PRICE for x in data['picks'])
    assert len({x['team'] for x in data['picks']}) == 4
    assert not n.build(day, slate, model, book, paper, (), (), start)
    assert 'paper only' in n.home_html(data) and 'do not confirm' in n.home_html(data)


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
