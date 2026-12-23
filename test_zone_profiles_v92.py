from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
import zone_profiles_v92 as z
import adaptive_features_v91 as f
from test_adaptive_features_v91 import fixture, Injured


def shot(i,gid=20001,x=79,y=0):
    return dict(shotID=i,game_id=gid,isPlayoffGame=0,shotOnEmptyNet=0,
                homeTeamCode="T.B",awayTeamCode="N.J",teamCode="T.B",isHomeTeam=1,
                shooterPlayerId=100,goalieIdForShot=200,arenaAdjustedXCord=x,
                arenaAdjustedYCord=y,xGoal=.2,goal=0)


class ZoneTests(unittest.TestCase):
    def test_uses_prior_days_and_excludes_bad_attempts(self):
        rows=[shot(i) for i in range(1,41)]
        rows += [shot(41,20002),shot(42,20003),dict(shot(43),shotOnEmptyNet=1),
                 dict(shot(44),teamCode="BOS"),shot(45),shot(45),shot(46,x=101)]
        profile=z.aggregate(rows,{2026020001:"2026-12-01",2026020002:"2026-12-02"},
                            "2026-12-02",2026)
        self.assertEqual(profile["players"]["TBL:100"],[40,0,0])
        result=z.lookup(profile,100,"TBL","NJD",200)
        self.assertEqual(result["slot_attempt_share"],1)
        self.assertLess(result["confirmed_goalie_zone_ga_minus_xg"],0)
        self.assertNotIn("confirmed_goalie_zone_ga_minus_xg",z.lookup(profile,100,"TBL","NJD"))
        self.assertNotIn("zone_team_allowance_ratio",result)

    def test_zone_coverage_and_sample_thresholds(self):
        self.assertIsNone(z.zone(shot(1,x=101)))
        self.assertEqual(z.zone(shot(1,80,79,5)),"slot")
        self.assertEqual(z.zone(shot(1,x=60,y=20)),"inner_flank")
        self.assertEqual(z.zone(shot(1,x=35,y=20)),"perimeter")
        p=dict(players={"TBL:100":[20,20,0]},teams={"NJD":[6,4,3]},
               league=[4,4,4],goalies={"200":[[35,6,8],[10,2,1],[0,0,0]]})
        result=z.lookup(p,100,"TBL","NJD",200)
        self.assertAlmostEqual(result["zone_team_allowance_ratio"],1.25)
        self.assertNotIn("confirmed_goalie_zone_ga_minus_xg",result)
        self.assertEqual(z.lookup(p,101,"TBL","NJD",200),{})

    def test_no_late_download_and_cached_failure(self):
        now=datetime(2026,12,2,18,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(z.prepare("2026-12-02",20262027,d,now,clock=lambda:now))
            self.assertFalse(list(Path(d).rglob("*.json")))
            path=Path(d)/"adaptive_zones"/"latest.json";path.parent.mkdir()
            import json
            p=dict(day="2026-12-02",source=z.SOURCE,captured_at=now.isoformat(),profiles=None)
            p["hash"]=z.digest(p);path.write_text(json.dumps(p))
            self.assertIsNone(z.prepare("2026-12-02",20262027,d,now+timedelta(hours=1),
                                       clock=lambda:now,getter=lambda *a,**k:self.fail("do not refetch")))

    def test_negative_residual_retained_and_legacy_compatible(self):
        e,s,c=fixture()
        now=f.time(e["frozen_at"])+timedelta(seconds=1)
        with tempfile.TemporaryDirectory() as d:
            p=f.capture(s,e,c,Injured(),d,now=now,goalie_lookup=lambda _:dict(goalie_id=200,status="confirmed",sv=.9,sa=100,gp=10,source="fixture",fetched_at=e["frozen_at"]),zone_lookup=lambda *_:{
                "slot_attempt_share":.7,"confirmed_goalie_zone_ga_minus_xg":-.05},
                zone_source={"source":z.SOURCE,"captured_at":now.isoformat(),"cutoff":e["day"],"profile_hash":"fixture"})
            self.assertAlmostEqual(f.validated(p,e)[2][f.FEATURES.index("confirmed_goalie_zone_ga_minus_xg")],-.05)
            p["schema"]=1;p["columns"]=list(f.LEGACY_FEATURES);p["rows"]=[r[:len(f.LEGACY_FEATURES)+1] for r in p["rows"]];p["hash"]=f.digest(p)
            self.assertIsNone(f.validated(p,e)[2][f.FEATURES.index("slot_attempt_share")])

if __name__=="__main__": unittest.main()
