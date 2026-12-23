import unittest
from datetime import timedelta
from tempfile import TemporaryDirectory
import adaptive_features_v91 as f
import elite_three_v94 as e
import null_adaptive_v90 as a
import target_precision_v98 as v
from test_adaptive_features_v91 import fixture,Injured

class PrecisionTests(unittest.TestCase):
    def test_decide(self):
        base=[[2,"P","ABC",.42,1],[3,"Q","ABC",.41,2],[4,"R","ABC",.39,3]]
        z=dict(zip(v.FIELDS,[4,3,15,14,.90]))
        values={r[0]:[z.get(k) for k in f.FEATURES] for r in base}
        self.assertEqual(v.decide(base,values,{2:.39,3:.30,4:.4}),base[:1])
        values[2][f.FEATURES.index("shots_l5")]=None
        self.assertEqual(v.decide(base,values,{2:.39}),[])
        self.assertEqual(v.decide(base,values,{}),[])
    def test_abstention_and_sample_guard(self):
        self.assertIsNone(v.lower_bound(0,0))
        self.assertFalse(v.summarize([])["target_evidence"])
        d=dict(slots=1,hits=1,matched_hits=1,baseline_hits=1,baseline_slots=3)
        self.assertFalse(v.summarize([d]*10)["target_evidence"])
        self.assertTrue(v.summarize([d]*100)["target_evidence"])
        self.assertFalse(v.summarize([dict(d,hits=0)]*100)["target_evidence"])
    def test_frozen_grade(self):
        r,s,c=fixture();r["results"]=None
        r["players"][1][3]=.42;r["content_hash"]=a.digest(r)
        now=f.time(r["frozen_at"])+timedelta(seconds=1)
        s["rankings"][1]["Season SOG/G"]=2
        c["skaters"][2].update(recent_gp=5,recent_ev_toi_pg=660)
        with TemporaryDirectory() as d:
            p=f.capture(s,r,c,Injured(),d,now=now,goalie_lookup=lambda _:dict(status="confirmed",fetched_at=now.isoformat(),source="fixture",sv=.9,sa=100,gp=10))
        m=dict(version="v95.0",day=r["day"],model_hash=r["content_hash"],first_start=r["first_start"],
               captured_at=now.isoformat(),evidence=[[2,.4,3,.01,{}]])
        m["hash"]=e.digest(m)
        out=v.forecast(r,p,m,now)
        self.assertEqual([x[0] for x in out["selected"]],[2])
        self.assertIsNone(v.forecast(r,p,m,f.time(r["first_start"])))
        r["final"]=True;r["results"]=fixture()[0]["results"]
        self.assertIsNotNone(v.grade(out,r,p,m))
        out["selected"]=[];out["hash"]=e.digest(out)
        self.assertIsNone(v.grade(out,r,p,m))

if __name__=="__main__":unittest.main()
