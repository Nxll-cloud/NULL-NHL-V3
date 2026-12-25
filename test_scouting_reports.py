"""Regression tests for pre-slate scouting calculations and safe missing states."""
import unittest
from unittest.mock import patch
from datetime import datetime,timezone
import types
import scouting_reports as sr
import startup_v78 as startup


class ScoutingTests(unittest.TestCase):
    def test_log_cutoff_and_true_zero(self):
        raw=[dict(gameId=i,gameDate=f"2026-12-{i:02d}",shots=i-1,toi="20:30",homeRoadFlag="H") for i in range(1,9)]
        raw += [raw[0],dict(gameId=99,gameDate="2026-12-03",shots=None)]
        result=sr.log_rows(raw,"2026-12-08")
        self.assertEqual(len(result),7)
        self.assertEqual(result[-1]["shots"],0)
        self.assertEqual(result[0]["date"],"2026-12-07")
        m=sr.metrics(result,2.5)
        self.assertEqual(m["hits"],4)
        self.assertEqual(m["sample"],7)
        self.assertEqual(m["toi3"],20.5)
        self.assertAlmostEqual(m["projection"],3)
        self.assertTrue(0<m["chance"]<1)
        self.assertIsNone(sr.metrics(result[:2],2.5)["chance"])

    def test_zones_and_no_fake_values(self):
        self.assertEqual(sr.zone(80,0),"Net front")
        self.assertEqual(sr.zone(64,25),"Left circle")
        self.assertEqual(sr.zone(64,-25),"Right circle")
        self.assertEqual(sr.zone(45,0),"Middle point")
        self.assertEqual(sr.zone(-30,0),"Other")
        self.assertIsNone(sr.zone(200,0))
        self.assertIsNone(sr.player_zone({},"A",1,"B"))
        self.assertIsNone(sr.pp_share({},"A",1))

    def test_shot_aggregation_stops_at_cutoff_and_deduplicates(self):
        dates={2026020001:"2026-12-01",2026020002:"2026-12-02"}
        base=dict(game_id=20001,shotID=1,shooterPlayerId=42,goal=0,shotWasOnGoal=1,
                  period=1,isPlayoffGame=0,shotOnEmptyNet=0,homeTeamCode="A",
                  awayTeamCode="B",teamCode="A",isHomeTeam=1,homeSkatersOnIce=5,
                  awaySkatersOnIce=4,xCordAdjusted=80,yCordAdjusted=0)
        rows=[base,dict(base),dict(base,shotID=2,shotWasOnGoal=0),dict(base,game_id=20002),
              dict(base,shotID=3,period=5),dict(base,shotID=4,shotOnEmptyNet=1)]
        agg=sr.aggregate(rows,dates,"2026-12-02","2026",lambda t:t)
        self.assertEqual(agg["players"][("A",42)]["Net front"],1)
        self.assertEqual(agg["covered"],{2026020001:("2026-12-01","B","A")})
        self.assertEqual(sr.shot_totals(agg,"2026-12-02")[("A",42)],2)

    def test_tiers_use_prior_shots_not_outcome(self):
        data={"covered":{1:("2026-12-01","B","A"),2:("2026-12-02","B","A")},
              "shotgames":{1:{("B",11):10,("B",12):5,("B",13):1},2:{("B",11):1,("B",12):7,("B",13):9}}}
        box={"awayTeam":{"abbrev":"B"},"playerByGameStats":{"awayTeam":{"forwards":[
            {"playerId":11,"sog":1,"toi":"20:00","name":{"default":"First"}},
            {"playerId":12,"sog":7,"toi":"20:00","name":{"default":"Second"}},
            {"playerId":13,"sog":9,"toi":"20:00","name":{"default":"Third"}}]}}}
        groups,bad=sr.comparable(data,"A","F",[(2,box)])
        self.assertEqual(bad,0)
        self.assertEqual([g[0]["shots"] for g in groups],[1,7,9])

    def test_exact_price_only(self):
        now=datetime(2026,12,26,20,tzinfo=timezone.utc)
        q=dict(market="Shots On Goal",selection="Over",state="pre",away="B",home="A",
               team_code="A",player="Player",line="2.5",price=130,updated="2026-12-26T19:30:00Z",
               start="2026-12-26T21:00:00Z",book="Book")
        with patch.dict("sys.modules",{"odds_scorers_v59":types.SimpleNamespace(norm_name=lambda n:n.casefold())}):
            result=sr.best_prices([q,dict(q,selection="Under",price=250),dict(q,updated="2026-12-26T13:00:00Z",book="Old"),
                dict(q,market="Anytime goal",price=400),dict(q,away="C",price=500)],"Player","A","B","A",True,now)
            self.assertEqual(result,{2.5:{"Book":130}})
            self.assertEqual(sr.best_prices([q],"Player","A","B","A",False,now),{})
        self.assertAlmostEqual(sr.implied(130),100/230)

    def test_official_fallback_rotates_attack_and_excludes_shootout(self):
        e=dict(eventId=1,typeDescKey="shot-on-goal",periodDescriptor={"periodType":"REG"},
               situationCode="1451",homeTeamDefendingSide="right",
               details={"shootingPlayerId":42,"eventOwnerTeamId":1,"xCoord":-80,"yCoord":0})
        p=dict(id=10,gameDate="2026-12-23",gameType=2,gameState="OFF",
               homeTeam={"id":1,"abbrev":"A"},awayTeam={"id":2,"abbrev":"B"},
               plays=[e,e,dict(e,eventId=2,periodDescriptor={"periodType":"SO"})])
        g=sr.official_game(p,lambda t:t)
        self.assertEqual(g["players"][("A",42)]["Net front"],1)
        self.assertEqual(g["allowed"]["B"]["Net front"],1)
        self.assertEqual(g["pp"][("A",42)]["pp"],1)
        data=sr.official_summary([g],{("A",42):[10]},{"B":[10]},[10],"2026-12-24")
        self.assertEqual(data["players"][("A",42)]["Net front"],1)
        self.assertFalse(data["league"])  # never call one game the league baseline
        leaked=sr.official_summary([g],{("A",42):[10]},{"B":[10]},[10],"2026-12-23")
        self.assertFalse(leaked["covered"])

    def test_official_same_position_sample(self):
        box=dict(gameDate="2026-12-22",gameState="OFF",awayTeam={"abbrev":"B"},homeTeam={"abbrev":"A"},
                 playerByGameStats={"awayTeam":{"defense":[{"sog":2,"toi":"20:00"},{"sog":0,"toi":"15:00"}]}})
        sample=sr.position_peers("A","D",[(1,box)],"2026-12-26")
        self.assertEqual(sample["samples"],[2,0])
        self.assertEqual(sample["averages"][0]["shots"],1)
        self.assertFalse(sr.position_peers("A","D",[(1,box)],"2026-12-22")["samples"])

    def test_archived_shooter_tiers_require_complete_dressed_group(self):
        box=dict(gameDate="2026-12-22",gameState="OFF",awayTeam={"abbrev":"B"},homeTeam={"abbrev":"A"},
                 playerByGameStats={"awayTeam":{"defense":[{"playerId":i,"sog":i,"toi":"20:00"} for i in range(1,7)]}})
        rows=[{"Player ID":i,"Team":"B","Season SOG":100-i,"Data status":"Historical log available"} for i in range(1,7)]
        snap={"games":[{"Game ID":1}],"rankings":rows}
        tiers,n=sr.snapshot_tiers("A","D",[(1,box)],"2026-12-26",lambda d:snap)
        self.assertEqual(n,1)
        self.assertEqual(tiers[0][0]["shots"],1)
        self.assertEqual(tiers[1][0]["shots"],2)
        self.assertEqual(len(tiers[2]),4)
        snap["rankings"]=rows[:-1]
        self.assertEqual(sr.snapshot_tiers("A","D",[(1,box)],"2026-12-26",lambda d:snap)[1],0)

    def test_safe_empty_render_and_lazy_tab(self):
        p=dict(name="<Player>",team="A",position="D",opp="B",away="B",home="A")
        html=sr.report_html(p,[],2.5,{},None,None,None,"D",None,None,None,"7 PM ET")
        self.assertIn("&lt;Player&gt;",html)
        self.assertNotIn("N/A%",html)
        self.assertIn("unavailable",html)
        labs=list(startup.TAB_NAMES)
        self.assertEqual(startup.tab_plan(labs,[l=="🔬 Scouting Reports" for l in labs]),("scouting",{"home","scouting"}))

if __name__=="__main__":
    unittest.main()
