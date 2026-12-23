import copy
from datetime import timedelta
import tempfile
import unittest

import adaptive_features_v91 as f
import elite_three_v94 as e
import null_adaptive_v90 as a
from test_adaptive_features_v91 import fixture, Injured


class EliteTests(unittest.TestCase):
    def setup_fixture(self):
        r,s,c=fixture()
        settled=copy.deepcopy(r);settled['final']=True
        r['results']=None
        for row in s['rankings']:row['Shots/G L10']=2
        c['skaters'][2].update(recent_gp=5,recent_ev_toi_pg=900)
        now=f.time(r['frozen_at'])+timedelta(seconds=1)
        with tempfile.TemporaryDirectory() as d:
            p=f.capture(s,r,c,Injured(),d,now=now)
        return r,p,settled,now

    def test_frozen_elite_and_missing_evidence(self):
        r,p,settled,now=self.setup_fixture()
        result=e.forecast(r,p,[],now)
        self.assertEqual([x[0] for x in result['elite']],[2,3,4])
        self.assertEqual(result['variants']['spike']['covered'],1)
        self.assertEqual(result['variants']['spike_pp']['covered'],0)
        self.assertEqual(result['variants']['spike']['candidate'],[])
        self.assertEqual(e.grade(result,settled)['elite'],dict(hits=0,slots=3))
        self.assertIsNone(e.forecast(r,p,[],f.time(r['first_start'])))
        self.assertIsNone(e.forecast(r,p,[],now-timedelta(seconds=1)))

    def test_tamper_rejected(self):
        r,p,settled,now=self.setup_fixture()
        result=e.forecast(r,p,[],now)
        result['elite'][0][0]=12
        self.assertIsNone(e.grade(result,settled))
        result['hash']=e.digest(result)
        result['elite'][0][1]='fake'
        result['hash']=e.digest(result)
        self.assertIsNone(e.grade(result,settled))

    def test_fitting_and_comparison(self):
        rows=[dict(pid=i,name=str(i),team='ABC',rank=i,p=.2,
                   spike=(1.,a.logit(.2),float(i%2),0.,0.,0.)) for i in range(1,51)]
        weights=e.fit([(r,r['pid']%2) for r in rows]*14,'spike')
        self.assertEqual(len(e.picks(rows,weights,'spike')),3)
        self.assertTrue(all(r[0]%2 for r in e.picks(rows,weights,'spike')))
        self.assertEqual([r[0] for r in e.picks(rows)],[1,2,3])

if __name__=='__main__':unittest.main()
