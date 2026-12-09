from copy import deepcopy

import odds_range_history as history
import paper_log_v63 as paper


def test_bands_use_american_odds_and_boundary_prices():
    assert [history._band(x) for x in (-110, 149, 150, 249, 250, 399, 400, 599, 600, 1700)] == [0,0,1,1,2,2,3,3,4,4]
    assert all(history._band(x) is None for x in (None, 0, 90, -90, '+150'))


def test_pre_game_settled_played_unique_and_before_selected_date():
    p = paper.empty('2026-12-08')
    p['games'] = {'1': {'away':'CAR', 'home':'NYR', 'start':'2026-12-09T00:00Z','final':True}}
    p['books'] = {'DK':'DraftKings'}
    p['scans'] = [['2026-12-08T22:00Z', 'espn'], ['2026-12-09T00:00Z', 'espn']]
    player = lambda price,res,scan=0: ['Name','CAR','C',None,None,None,[scan,None,price,'DK',1,None,None,''],res]
    p['players'] = {'1':player(150,1),'2':player(249,0),'3':player(390,'void'),
                    '4':player(200,None),'5':player(200,1,1)}
    future = deepcopy(p)
    future['day'] = '2026-12-09'
    got = history.summarize('2026-12-09', [p,p,future])
    assert got['rows'][1]['Scored / played'] == '1 / 2'
    assert got['rows'][1]['Scored %'] == '50%'
    assert got['n'] == 2 and got['games'] == 1
    assert got['books'] == ['DraftKings'] and got['dates'] == ['2026-12-08']


def test_outlook_ranks_consensus_not_ties_filters_started_and_future_quotes():
    from datetime import datetime

    games = [{'Away':'CAR','Home':'NYR','Start (UTC)':'2026-12-09T02:00Z'},
             {'Away':'DAL','Home':'COL','Start (UTC)':'2026-12-09T00:00Z'}]
    now = datetime.fromisoformat('2026-12-09T01:00Z')
    a = {'game':'CAR @ NYR','pid':1,'player':'Solid','consensus':.34,'books':{'DK':150}}
    b = dict(a, pid=2,player='Tied',consensus=.25,books={'DK':250,'FD':250})
    c = dict(a, pid=3,player='Started',game='DAL @ COL',consensus=.9)
    d = dict(a, pid=4,player='Future',consensus=.9,updated='2026-12-09T01:30Z')
    out = history.market_outlook({'rows':[b,c,a,d]}, games, now)
    assert [r['Player'] for r in out] == ['Solid','Tied']
    assert out[0]['Price agreement'] == 'One book'
    assert out[1]['Price agreement'] == '2/2 exact match'
