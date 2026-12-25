import unittest
from datetime import datetime, timezone
import strong_signals as s

NOW=datetime(2026,12,26,12,tzinfo=timezone.utc)
START="2026-12-26T20:00:00Z"

class StrongSignalTests(unittest.TestCase):
    def slate(self,**updates):
        return dict({"Player":"A","Game":"A @ B","State":"pre","Start (UTC)":START,
            "Player ID":"1","Identity":"Unique roster name (unverified provider ID)","Model %":40,
            "L5 SOG/game":3.2,"Books":3,"Model EV %":15,"Best odds":190,"Break-even %":34.48,"Book: One":190,"Book: Two":189,"Book: Three":100},**updates)
    def zero(self,**updates):
        return dict({"Skater":"A","Game":"A @ B","GP":20,"SOG/G":1.1,"L5 SOG/G":1.8,"L10 SOG/G":1.5,
            "Goal prob %":15,"Goals before slate":0,"Scored on slate":False,"Game status":"FUT",
            "Start (UTC)":START},**updates)

    def test_slate_prefers_probability_not_largest_ev(self):
        a=self.slate()
        b=self.slate(Player="B",**{"Model %":35,"Model EV %":40})
        c=self.slate(Player="C",**{"Model %":65,"Books":1})
        self.assertEqual(s.slate_signal([a,b,c],NOW)["name"],"A")
        self.assertEqual(s.slate_signal([a,b,c],NOW)["count"],2)

    def test_slate_rejects_ambiguous_started_missing_no_edge(self):
        for bad in [{"Identity":"Unmatched / ambiguous"},{"State":"live"},{"Start (UTC)":"2026-12-25T20:00:00Z"},
                    {"Model %":float("nan")},{"L5 SOG/game":None},{"Model EV %":0},{"Book: Two":100}]:
            self.assertIsNone(s.slate_signal([self.slate(**bad)],NOW))

    def test_zero_excludes_drought_only_or_already_scored(self):
        a=self.zero()
        self.assertEqual(s.zero_signal([a],NOW)["name"],"A")
        for bad in [{"Goals before slate":1},{"GP":9},{"L5 SOG/G":1.1},{"Scored on slate":True},
                    {"Game status":"LIVE"},{"Goal prob %":None},{"SOG/G":3.0}]:
            self.assertIsNone(s.zero_signal([self.zero(**bad)],NOW))

    def test_live_requires_verified_slot_and_volume(self):
        a={"Skater":"A","Game":"A @ B","SOG":4,"HD (slot)":1,"Next goal %":12.5}
        self.assertEqual(s.live_signal([a])["name"],"A")
        self.assertIsNone(s.live_signal([dict(a,**{"HD (slot)":None})]))
        self.assertIsNone(s.live_signal([dict(a,SOG=2)]))

    def test_zone_fit_coverage_and_no_fabrication(self):
        z=dict(mapped=25,games=7,league_n=28,shares={"Slot":.6,"Right circle":.3,"Other":.1},
            rates={"Slot":5.5,"Right circle":3.3},league={"Slot":5,"Right circle":3})
        self.assertAlmostEqual(s.zone_fit(z),1.1)
        self.assertIsNone(s.zone_fit(dict(z,mapped=19)))
        self.assertIsNone(s.zone_fit(dict(z,rates={"Slot":5.5})))
        self.assertIsNone(s.zone_fit(dict(z,league_n=8)))

    def test_scouting_does_not_rank_by_line_and_watch_needs_coverage(self):
        z=dict(mapped=25,games=7,league_n=28,shares={"Slot":.9,"Other":.1},rates={"Slot":6},league={"Slot":5})
        a=dict(name="A",game="A @ B",start=START,metrics=dict(gp=20,projection=3.5,last5=3,last10=3),zones=z)
        b=dict(name="B",game="A @ B",start=START,metrics=dict(gp=20,projection=4,last5=4,last10=4),zones=None)
        self.assertEqual(s.scouting_signal([a,b],NOW)["name"],"A")
        self.assertFalse(s.scouting_signal([a,b],NOW)["watch"])
        self.assertTrue(s.scouting_signal([b],NOW)["watch"])
        self.assertIsNone(s.scouting_signal([dict(a,start="2026-12-25T20:00:00Z")],NOW))

    def test_slate_watch_identifies_missing_and_failed_gates(self):
        a=self.slate(**{"Model %":None,"L5 SOG/game":1.5,"Model EV %":None})
        r=s.slate_screen([a],NOW)
        self.assertTrue(r["watch"])
        self.assertIn("Data pending",r["status"])
        self.assertIn(("Last 5 SOG/game","1.5","2.0","Below"),r["checks"])
        self.assertIn("Goal model",s.card_html("Strongest",r,s.SLATE_RULE,"all"))
        self.assertIsNone(s.slate_screen([dict(a,Identity="Unmatched / ambiguous")],NOW))
        self.assertFalse(s.slate_screen([self.slate()],NOW).get("watch",False))

    def test_zero_watch_prioritizes_checks_and_rejects_scorers(self):
        a=self.zero(**{"Goal prob %":8})
        b=self.zero(Skater="B",**{"Goal prob %":25,"GP":3,"L5 SOG/G":.5})
        r=s.zero_screen([a,b],NOW)
        self.assertEqual(r["name"],"A")
        self.assertIn("4/5 checks met",r["status"])
        self.assertIsNone(s.zero_screen([dict(a,**{"Scored on slate":True})],NOW))
        self.assertFalse(s.zero_screen([self.zero()],NOW).get("watch",False))

    def test_live_watch_and_scouting_coverage(self):
        r=s.live_screen([{"Skater":"A","Game":"A @ B","SOG":2,"HD (slot)":None,"Next goal %":12.5}])
        self.assertTrue(r["watch"])
        self.assertIn("Data pending",r["status"])
        a=dict(name="A",game="A @ B",start=START,metrics=dict(gp=20,projection=2.2,last5=2.1,last10=2.5),zones=None)
        r=s.scouting_screen([a],NOW)
        self.assertTrue(r["watch"])
        self.assertIn("Data pending",r["status"])
        self.assertIn("Projected SOG",s.card_html("Strongest",r,s.SCOUT_RULE,"all"))
        h=s.card_html("Strongest",r,s.SCOUT_RULE,"all",False)
        self.assertIn("unverified",h)
        self.assertNotIn("Projected SOG</small>",h)

    def test_empty_reasons(self):
        self.assertIsNone(s.slate_screen([],NOW))
        self.assertIn("No scheduled games",s.card_html("Strongest",None,s.SLATE_RULE,"all",False,"No scheduled games."))

    def test_card_escapes_names_and_injury_gate(self):
        signal=s.slate_signal([self.slate(Player="<script>")],NOW)
        html=s.card_html("Strongest",signal,s.SLATE_RULE,"all")
        self.assertIn("&lt;script&gt;",html)
        self.assertNotIn("<script>",html)
        self.assertIn("unverified",s.card_html("Strongest",signal,s.SLATE_RULE,"all",False))
        self.assertIn("No qualifying signal",s.card_html("Strongest",None,s.SLATE_RULE,"all"))

if __name__=="__main__":
    unittest.main()
