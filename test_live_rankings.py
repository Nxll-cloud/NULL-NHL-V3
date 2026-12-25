import unittest
from concurrent.futures import Future
from live_rankings import RankJobs, eligible


class FakeExecutor:
    def __init__(self):
        self.calls=[]
    def submit(self, fn, day, games):
        future=Future()
        self.calls.append((fn,day,games,future))
        return future


class LiveRankingTests(unittest.TestCase):
    def setUp(self):
        self.clock=[0]
        self.executor=FakeExecutor()
        self.pool=RankJobs(executor=self.executor,clock=lambda:self.clock[0],ttl=30,failure_ttl=5)
        self.games=[{"Away":"A","Home":"B"}]
        self.day="2026-12-26"

    def test_only_upcoming_slates_with_games_without_snapshot(self):
        self.assertTrue(eligible(self.day,"2026-12-25",self.games,None))
        self.assertFalse(eligible(self.day,"2026-12-27",self.games,None))
        self.assertFalse(eligible(self.day,"2026-12-25",[],None))
        self.assertFalse(eligible(self.day,"2026-12-25",self.games,{"rankings":[1]}))
        self.assertFalse(eligible("2027-01-05","2026-12-25",self.games,None))

    def test_deduplicates_sessions_and_prevents_unbounded_jobs(self):
        self.assertEqual(self.pool.request(self.day,self.games),("loading",None))
        self.assertEqual(self.pool.request(self.day,self.games),("loading",None))
        self.assertEqual(self.pool.request("2026-12-27",self.games),("busy",None))
        self.assertEqual(len(self.executor.calls),1)
        data={"day":self.day,"rankings":[{"Player":"A","Player ID":1}]}
        self.executor.calls[0][-1].set_result(data)
        self.assertEqual(self.pool.request(self.day,self.games),("ready",data))
        self.assertEqual(self.pool.request(self.day,self.games),("ready",data))
        self.clock[0]=31
        self.assertEqual(self.pool.request(self.day,self.games),("loading",None))
        self.assertEqual(len(self.executor.calls),2)

    def test_invalid_payload_not_published_and_failures_cool_down(self):
        self.pool.request(self.day,self.games)
        self.executor.calls[0][-1].set_result({"day":"2026-12-27","rankings":[{"Player":"B"}]})
        self.assertEqual(self.pool.request(self.day,self.games),("failed","ValueError"))
        self.assertEqual(self.pool.request(self.day,self.games),("failed","ValueError"))
        self.clock[0]=6
        self.assertEqual(self.pool.request(self.day,self.games),("loading",None))
        self.executor.calls[1][-1].set_result({"day":self.day,"rankings":[]})
        self.assertEqual(self.pool.request(self.day,self.games),("failed","ValueError"))


if __name__=="__main__":
    unittest.main()
