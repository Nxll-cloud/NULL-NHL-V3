from datetime import timedelta
from pathlib import Path
import tempfile
import unittest

import adaptive_features_v91 as f
import null_adaptive_v90 as a
from test_null_adaptive_v90 import record


class Injured:
    verified = True
    def is_injured(self, name, team):
        return name == "INJURED"


def fixture():
    entry = record()
    entry["final"] = False
    entry["players"][0][1] = "INJURED"
    entry["content_hash"] = a.digest(entry)
    snapshot = dict(day=entry["day"], updated_at=entry["snapshot_at"],
                    games=[{"Game ID":1,"Home":"ABC","Away":"XYZ"}],
                    rankings=[{"Player ID":p,"Player":"P","Team":"ABC","Shots/G L5":3,
                               "Opp defense verified GP":10,"Adjustment status":"Applied",
                               "Opp SA/G L10":31} for p in range(1,13)])
    ctx = {"skaters":{2:{"gp":10,"ev_toi_pg":600,"pp_toi_min":30,"pp_gp":10,"pp_shots":4}},
           "xg":{"as_of":entry["day"]+"T12:00:00+00:00","source":"fixture","players":{2:{"all":[4,20,3]}}}}
    return entry,snapshot,ctx


class FeatureTests(unittest.TestCase):
    def test_capture_exclusion_and_absent_features(self):
        e,s,c = fixture()
        now = f.time(e["frozen_at"]) + timedelta(seconds=1)
        with tempfile.TemporaryDirectory() as d:
            p=f.capture(s,e,c,Injured(),d,now=now)
            self.assertEqual(p["excluded_injured"],[1])
            self.assertEqual(len(p["rows"]),11)
            values=f.validated(p,e)
            self.assertEqual(values[2][f.FEATURES.index("ixg_pg")],.4)
            self.assertEqual(values[2][f.FEATURES.index("pp_toi_pg_min")],3)
            self.assertIsNone(values[3][f.FEATURES.index("ixg_pg")])
            self.assertIsNone(values[2][f.FEATURES.index("projected_pp_unit")])
            self.assertTrue((Path(d)/"adaptive_inputs"/(e["day"]+".json")).is_file())
            p["rows"][0][1]=99
            self.assertEqual(f.validated(p,e),{})

    def test_reject_late_and_unverified_injuries(self):
        e,s,c=fixture()
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(f.capture(s,e,c,Injured(),d,now=f.time(e["first_start"])))
            self.assertIsNone(f.capture(s,e,c,None,d,now=f.time(e["frozen_at"])+timedelta(seconds=1)))
            self.assertFalse(list(Path(d).rglob("*.json")))

    def test_reject_after_cutoff_xg_and_probable_goalie(self):
        e,s,c=fixture()
        c["xg"]["as_of"]=e["first_start"]
        with tempfile.TemporaryDirectory() as d:
            p=f.capture(s,e,c,Injured(),d,now=f.time(e["frozen_at"])+timedelta(seconds=1),
                        goalie_lookup=lambda _: {"status":"probable","sv":.9,"sa":100,"gp":10,
                                                "source":"fixture","fetched_at":e["frozen_at"]})
            row=f.validated(p,e)[2]
            self.assertIsNone(row[f.FEATURES.index("ixg_pg")])
            self.assertIsNone(row[f.FEATURES.index("opp_confirmed_goalie_sv")])

    def test_band_calibration_shrink_and_bounds(self):
        rows=[(i,.08,i,0,()) for i in range(100)]
        offsets=f.fit_bands(rows)
        self.assertAlmostEqual(f.calibrate(.08,offsets),.04)
        self.assertEqual(f.calibrate(.00001,offsets),.0001)
        self.assertEqual(f.calibrate(.25,offsets),.25)

    def test_no_features_no_claim(self):
        recs=[record(i) for i in range(42)]
        report=a.evaluate(recs)
        self.assertIsNotNone(report["band_calibrated"])
        self.assertTrue(all(v["candidate"] is None for v in report["feature_study"].values()))


if __name__ == "__main__":
    unittest.main()
