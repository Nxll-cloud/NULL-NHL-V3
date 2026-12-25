"""Bounded process-shared ranking fallback for upcoming slates without snapshots.

No Streamlit calls in the worker, no odds requests, no probabilities invented,
no snapshot or paper-log writes. Use the existing precompute ranking code.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Lock
from time import monotonic


def eligible(day, today, games, snapshot):
    """Never rebuild historical slates from today's rosters; no jobs on off days."""
    try:
        horizon=(date.fromisoformat(day)-date.fromisoformat(today)).days
    except (ValueError, TypeError):
        return False
    return snapshot is None and bool(games) and 0<=horizon<=7


def build(day,games):
    from precompute_slate import build_slate
    return build_slate(day, include_history=False, games=games, max_workers=3)


class RankJobs:
    """One worker across sessions, no unbounded queue, short failure cooldown."""
    def __init__(self, builder=build, executor=None, clock=monotonic, ttl=1800, failure_ttl=300, max_entries=3):
        self.builder=builder
        self.executor=executor or ThreadPoolExecutor(max_workers=1,thread_name_prefix="playbook-slate")
        self.clock=clock
        self.ttl=ttl
        self.failure_ttl=failure_ttl
        self.max_entries=max_entries
        self.lock=Lock()
        self.jobs={}

    def request(self,day,games):
        with self.lock:
            now=self.clock()
            # Record completion once, with the date validated before reuse.
            for key,job in list(self.jobs.items()):
                if job["finished"] is None and job["future"].done():
                    job["finished"]=now
                    try:
                        result=job["future"].result()
                        if result.get("day")!=key or not result.get("rankings"):
                            raise ValueError("No verified rankings for selected date")
                        job["data"]=result
                    except Exception as exc:
                        job["error"]=type(exc).__name__
                if job["finished"] is not None:
                    limit=self.failure_ttl if job.get("error") else self.ttl
                    if now-job["finished"]>=limit:
                        del self.jobs[key]
            job=self.jobs.get(day)
            if job:
                if job["finished"] is None:
                    return "loading",None
                if job.get("error"):
                    return "failed",job["error"]
                return "ready",job["data"]
            if any(j["finished"] is None for j in self.jobs.values()):
                return "busy",None
            # Keep only a few completed dates. Never queue multiple full slates.
            while len(self.jobs)>=self.max_entries:
                oldest=min(self.jobs,key=lambda k:self.jobs[k]["finished"])
                del self.jobs[oldest]
            future=self.executor.submit(self.builder,day,[dict(g) for g in games])
            self.jobs[day]={"future":future,"finished":None}
            return "loading",None
