import copy
from datetime import timedelta
import unittest
import market_convergence_v95 as m
import null_adaptive_v90 as a
import adaptive_features_v91 as f
from test_null_adaptive_v90 import record

class MarketTests(unittest.TestCase):
    def fixture(self):
        r=record(); r['final']=False;r['results']=None
        r['players']=[[i,'Player '+str(i),'ABC',.1+i*.01,i,i] for i in range(1,13)]
        r['content_hash']=a.digest(r)
        t=f.time(r['frozen_at'])+timedelta(minutes=10)
        stamp=t.isoformat()
        p=dict(day=r['day'],injury_filter='ok',injury_check=dict(at=stamp,excluded=[['player 1','ABC']]),
               scans=[[stamp,'propline']],books={},
               games={'1':dict(home='ABC',away='XYZ',start=r['first_start'],closed=False,final=False)},
               players={str(i):['Player '+str(i),'ABC','C',.2,.2,[0,.2,300],[0,.2,300,'DraftKings',3,0,0,''],None] for i in range(1,13)},
               ev_prices={str(i):{book:[300+i,None,stamp] for book in ('DraftKings','FanDuel','BetMGM','Pinnacle')} for i in range(1,13)})
        return p,r,t+timedelta(seconds=5)
    def test_fresh_freeze_and_exclusions(self):
        p,r,t=self.fixture()
        out=m.forecast(p,r,t)
        self.assertEqual(out['population'],11)
        self.assertTrue(all(x[0]!=1 for x in out['top']['blend']))
        self.assertIsNone(m.forecast(p,r,f.time(r['first_start'])))
        p['injury_filter']='unavailable'
        self.assertIsNone(m.forecast(p,r,t))
    def test_stale_and_unknown_exchanges_rejected(self):
        p,r,t=self.fixture()
        q=p['ev_prices']['2']
        q['FanDuel'][2]=(t-timedelta(hours=2)).isoformat()
        q['BetMGM'][2]=(t+timedelta(hours=2)).isoformat()
        q['Kalshi']=[300,None,t.isoformat()]
        self.assertNotIn(2,[x['pid'] for x in m.rows(p,r,t)])
    def test_no_inferred_opening_and_outlier(self):
        p,r,t=self.fixture()
        q=p['ev_prices']['2']
        q['Pinnacle'][0]=-200
        v=m.rows(p,r,t)
        self.assertEqual(next(x for x in v if x['pid']==2)['excluded'],1)
        self.assertEqual(next(x for x in v if x['pid']==2)['n'],3)
    def test_market_not_same_as_model(self):
        p,r,t=self.fixture()
        rows=m.rows(p,r,t)
        self.assertNotEqual(m.rank(rows,'market',3),m.rank(rows,'model',3))
    def test_paper_only_settled_game(self):
        p,r,t=self.fixture()
        r['final']=True
        p['games']['1'].update(final=True,participation_verified=True)
        for v in p['players'].values():v[7]=0
        p['players']['2'][7]=1
        result=m.backtest([(p,r)])
        self.assertEqual(result['population'],dict(n=11,hits=1))
        p['games']['1']['participation_verified']=False
        self.assertEqual(m.backtest([(p,r)])['population']['n'],0)

if __name__=='__main__':unittest.main()
