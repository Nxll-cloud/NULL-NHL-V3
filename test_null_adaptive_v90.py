import copy
from datetime import date, timedelta
import unittest
import null_adaptive_v90 as a


def record(i=0):
    d = date(2026, 10, 1) + timedelta(days=i)
    day = d.isoformat()
    r = dict(schema=1, day=day, source="workflow", final=True,
             first_start=day+"T20:00:00+00:00",
             frozen_at=day+"T18:00:00+00:00",
             snapshot_at=day+"T18:00:00.123+00:00", games=["1"],
             n_players=12, players=[[p,"P","ABC",.1+p*.01,p,p]
                                    for p in range(1,13)],
             results=dict(fetched_at=(d+timedelta(days=1)).isoformat()+"T04:00:00+00:00",
                          n_games=1, scorers=[[12,"P","ABC",1]],
                          strict_games={"1":dict(final=True, verified=True, scorers=[12])}))
    r["content_hash"] = a.digest(r)
    return r


class AdaptiveTests(unittest.TestCase):
    def test_integrity_and_freeze(self):
        r = record()
        self.assertIsNotNone(a.verified(r))
        r["players"][0][3] = .9
        self.assertIsNone(a.verified(r))

    def test_late_and_incomplete(self):
        r = record()
        r["snapshot_at"] = r["first_start"]
        r["content_hash"] = a.digest(r)
        self.assertIsNone(a.verified(r))
        r = record()
        r["results"]["strict_games"]["1"]["verified"] = False
        self.assertIsNone(a.verified(r))
        r = record()
        r["results"] = None
        self.assertIsNone(a.verified(r))

    def test_no_time_travel(self):
        prev, current = record(), record(1)
        prev["results"]["fetched_at"] = current["freeze"] if "freeze" in current else current["frozen_at"]
        prior = a.verified(prev)
        self.assertEqual(a.history_for([prior], a.verified(current)), [])
        self.assertEqual(a.examples(a.verified(current), [])[0][4][-1], 0)

    def test_report_and_immutability(self):
        records = [record(i) for i in range(42)]
        before = copy.deepcopy(records)
        report = a.evaluate(records)
        self.assertEqual(records, before)
        self.assertEqual(report["evaluated_slates"], 21)
        self.assertEqual(report["base"]["n"], 252)
        self.assertEqual(report["adaptive"]["slots"], 210)
        self.assertEqual(report["mode"], "research only")
        self.assertTrue(all(w["through"] < w["as_of"] for w in report["weekly"]))
        self.assertEqual(a.evaluate(records[:5])["status"], "insufficient evidence")

    def test_duplicate_date(self):
        r = a.evaluate([record(), record()])
        self.assertEqual(r["verified_slates"], 0)


if __name__ == "__main__":
    unittest.main()
