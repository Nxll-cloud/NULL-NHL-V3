"""Research-only selective confidence on the verified injury-filtered model pool.
No API calls, no production writes, no wagers, no automatic promotion.
Thresholds are fixed exploratory scores, not calibrated guarantees.
"""
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import math
import null_adaptive_v90 as a
import adaptive_features_v91 as f
import elite_three_v94 as e

ROOT=a.ROOT
VERSION="v97.0"
THRESHOLDS={"strong":.35,"elite":.40}
RULES=("elite3","strong","elite","market_covered_base","market_blend","market_confirmed")


def selection(rows,market=None):
    pool=sorted(rows,key=lambda r:(r[4],r[0]))
    base=pool[:3]
    picks={"elite3":base,**{key:[r for r in base if r[3]>=cut] for key,cut in THRESHOLDS.items()}}
    market=market or {}
    covered=[r for r in pool if r[0] in market]
    # Covered-only reference for the separate market-confirmation comparison.
    picks["market_covered_base"]=covered[:3] if len(covered)>=3 else []
    picks["market_blend"]=sorted(covered,key=lambda r:(-(r[3]+market[r[0]])/2,r[0]))[:3] if len(covered)>=3 else []
    # No substitutes outside the covered baseline Top 3. Market tolerance fixed, unvalidated.
    picks["market_confirmed"]=[r for r in picks["market_covered_base"] if r[3]>=.35 and market[r[0]]>=r[3]-.05]
    return {k:[list(r[:5]) for r in v] for k,v in picks.items()}


def market_evidence(current,record,now):
    try:
        t=f.time(current["captured_at"]);start=f.time(record["first_start"])
        if (current["version"]!="v95.0" or current["hash"]!=e.digest(current)
            or current["model_hash"]!=record["content_hash"] or current["day"]!=record["day"]
            or current["first_start"]!=record["first_start"] or not t or not t<=now<start):return {}
        from datetime import timedelta
        if now-t>timedelta(minutes=60):return {}
        known={r[0] for r in record["players"]}
        rows=current["evidence"]
        if len({r[0] for r in rows})!=len(rows):return {}
        return {r[0]:r[1] for r in rows if r[0] in known and type(r[1]) in (int,float) and 0<r[1]<1 and type(r[2]) is int and r[2]>=3}
    except (KeyError,TypeError,ValueError,IndexError,AttributeError):return {}


def forecast(record,features,market,now):
    try:
        start=f.time(record["first_start"]);fr=f.time(record["frozen_at"]);observed=f.time(features["captured_at"])
        if (not start or not fr or not observed or not fr<=observed<=now<start or record.get("source")!="workflow"
            or record.get("demo") or record.get("compacted") or record.get("final") or record.get("results")
            or record["content_hash"]!=a.digest(record)):return None
        vals=f.validated(features,record)
        rows=[r for r in record["players"] if r[0] in vals and type(r[3]) in (float,int) and 0<r[3]<1]
        if len(rows)<3:return None
        known=market_evidence(market,record,now)
        p=dict(version=VERSION,day=record["day"],model_hash=record["content_hash"],feature_hash=features["hash"],
               market_hash=market["hash"] if known else None,captured_at=now.isoformat(),first_start=record["first_start"],
               population=len(rows),market_covered=sum(r[0] in known for r in rows),picks=selection(rows,known))
        p["hash"]=e.digest(p)
        return p
    except (KeyError,TypeError,ValueError,IndexError,AttributeError):return None


def grade(saved,record):
    try:
        s=a.verified(record)
        if not s or saved["version"]!=VERSION or saved["hash"]!=e.digest(saved) or saved["day"]!=record["day"] or saved["first_start"]!=record["first_start"] or saved["model_hash"]!=record["content_hash"]:return None
        if not f.time(record["frozen_at"])<=f.time(saved["captured_at"])<f.time(record["first_start"]):return None
        known={r[0]:list(r[:5]) for r in record["players"]}
        picks=saved["picks"]
        if set(picks)!=set(RULES) or len(picks["elite3"])!=3:return None
        for group in picks.values():
            if len(group)>3 or len({r[0] for r in group})!=len(group) or any(known.get(r[0])!=r for r in group):return None
        baseline={r[0] for r in picks["elite3"]}
        for key,cut in THRESHOLDS.items():
            if {r[0] for r in picks[key]}!={r[0] for r in picks["elite3"] if r[3]>=cut}:return None
        mc={r[0] for r in picks["market_covered_base"]}
        if (not {r[0] for r in picks["market_confirmed"]}<=mc or any(r[3]<.35 for r in picks["market_confirmed"])
            or len(picks["market_covered_base"]) not in (0,3) or len(picks["market_blend"])!=len(picks["market_covered_base"])):return None
        return dict(day=saved["day"],market_available=len(mc)==3,
                    rules={k:dict(hits=sum(r[0] in s["scorers"] for r in v),slots=len(v)) for k,v in picks.items()})
    except (TypeError,ValueError,KeyError,IndexError,AttributeError):return None


def summarize(days):
    out={}
    for key in RULES:
        valid=[r for r in days if not key.startswith("market_") or r["market_available"]]
        items=[r["rules"][key] for r in valid]
        out[key]=dict(slates=len(items),hits=sum(r["hits"] for r in items),slots=sum(r["slots"] for r in items),
                      no_selection=sum(not r["slots"] for r in items))
    return dict(version=VERSION,settled_slates=len(days),rules=out,
                note="Hits per selected player; fewer selections can reduce total scorers. Actual participation not separately verified.")


def update(root=ROOT,now=None):
    root=Path(root);now=now or datetime.now(timezone.utc)
    day=now.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    path=root/"selective_confidence"/(day+".json")
    model=e.load(root/"accuracy"/(day+".json"))
    feat=e.load(root/"adaptive_inputs"/(day+".json"))
    market=e.load(root/"market_convergence"/(day+".json"))
    prior=e.load(path)
    if model and feat:
        current=forecast(model,feat,market,now)
        # Refresh before puck drop only if a bound source actually changed.
        if current and (not prior or any(prior.get(k)!=current.get(k) for k in ("model_hash","feature_hash","market_hash"))):
            e.write(path,current)
    settled=[]
    for p in sorted((root/"selective_confidence").glob("????-??-??.json"))[-60:]:
        saved=e.load(p);r=e.load(root/"accuracy"/p.name)
        if saved and r:
            result=grade(saved,r)
            if result:settled.append(result)
    s=summarize(settled)
    e.write(root/"selective_confidence"/"summary.json",s)
    return s

if __name__=="__main__":print(update())
