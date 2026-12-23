import copy
from datetime import timedelta
from tempfile import TemporaryDirectory
from pathlib import Path
from contextlib import nullcontext
import unittest
import selective_confidence_v97 as v
import selective_confidence_view_v97 as view
import null_adaptive_v90 as a
import adaptive_features_v91 as f
import elite_three_v94 as e
from test_adaptive_features_v91 import fixture, Injured

class SelectTests(unittest.TestCase):
    def fixture(self):
        r,s,c=fixture();r["results"]=None
        r["players"][1][3]=.42;r["players"][2][3]=.36;r["players"][3][3]=.31
        r["content_hash"]=a.digest(r)
        now=f.time(r["frozen_at"])+timedelta(seconds=1)
        with TemporaryDirectory() as d:p=f.capture(s,r,c,Injured(),d,now=now)
        return r,p,now
    def test_frozen_thresholds(self):
        r,p,t=self.fixture();out=v.forecast(r,p,None,t)
        self.assertEqual([x[0] for x in out["picks"]["elite3"]],[2,3,4])
        self.assertEqual([x[0] for x in out["picks"]["strong"]],[2,3])
        self.assertEqual([x[0] for x in out["picks"]["elite"]],[2])
        self.assertEqual(out["picks"]["market_confirmed"],[])
        self.assertIsNone(v.forecast(r,p,None,f.time(r["first_start"])))
    def test_market_coverage_and_tampering(self):
        r,p,t=self.fixture();m=dict(version="v95.0",day=r["day"],model_hash=r["content_hash"],first_start=r["first_start"],
                                    captured_at=t.isoformat(),evidence=[[2,.40,3,.03,{}],[3,.25,3,.03,{}],[4,.33,3,.02,{}]])
        m["hash"]=e.digest(m)
        out=v.forecast(r,p,m,t)
        self.assertEqual([x[0] for x in out["picks"]["market_confirmed"]],[2])
        self.assertEqual(len(out["picks"]["market_blend"]),3)
        m["hash"]="bad"
        self.assertEqual(v.forecast(r,p,m,t)["picks"]["market_confirmed"],[])
    def test_empty_threshold_and_grade(self):
        r,p,t=self.fixture();out=v.forecast(r,p,None,t)
        final=copy.deepcopy(r);final["final"]=True
        final["results"]=fixture()[0]["results"]
        g=v.grade(out,final)
        self.assertIsNotNone(g)
        self.assertEqual(g["rules"]["elite"]["slots"],1)
        out["picks"]["strong"]=[];out["hash"]=e.digest(out)
        self.assertIsNone(v.grade(out,final))
    def test_no_forced_selection(self):
        rows=[[i,"P","ABC",.3,i] for i in range(1,6)]
        p=v.selection(rows)
        self.assertEqual(len(p["elite3"]),3)
        self.assertEqual(p["strong"],[])
        self.assertEqual(p["elite"],[])
    def test_history_view(self):
        class UI:
            def __init__(self):self.tables=[];self.notes=[]
            def caption(self,t):self.notes.append(t)
            def markdown(self,t):self.notes.append(t)
            def dataframe(self,rows,**kw):self.tables.append(rows)
            def expander(self,t):return nullcontext()
        with TemporaryDirectory() as d:
            st=UI();view.render(st,"2026-12-23",Injured(),root=Path(d))
            self.assertEqual(st.tables[0][2]["Hit rate"],"57.1%")
            self.assertEqual(st.tables[0][2]["No-selection slates"],10)
if __name__=="__main__":unittest.main()
