"""Research-only Elite 3 and Opportunity Spike, frozen before puck drop.

Uses only the verified injury-filtered, hash-bound Adaptive feature records.
No new network calls or writes to production predictions. Complete-case
comparisons, no imputation, no automatic model promotion.
"""
from datetime import datetime, timezone
from pathlib import Path
import json
import math
import os
import hashlib

import adaptive_features_v91 as f
import null_adaptive_v90 as a

ROOT = a.ROOT
VERSION = "v94.0"
MIN_TRAIN = 14
MIN_ROWS = 500
WINDOW = 28
TOP = 3
KINDS = ("spike", "spike_pp")


def digest(r):
    return hashlib.sha256(json.dumps({k:v for k,v in r.items() if k!="hash"},
                         sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def load(path):
    try: return json.loads(path.read_text())
    except (OSError,ValueError): return None


def write(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,separators=(",",":"),allow_nan=False))
    os.replace(tmp,path)


def rows_for(record, payload, earlier):
    """Use exact saved IDs, not guessed player matches. PP promotion is only a
    change in archived projected unit, not evidence of confirmed assignment.
    """
    if not payload: return []
    vals=f.validated(payload,record)
    if not vals: return []
    old={}
    for history, data in reversed(earlier):
        if history.get("day","")>=record["day"]: continue
        # Only records genuinely frozen before the target freeze may supply context.
        prev=f.time(data.get("captured_at")) if data else None
        target=f.time(payload.get("captured_at"))
        if not prev or not target or prev>=target: continue
        prior=f.validated(data,history)
        for pid, _, team, *_ in history.get("players",[]):
            if pid in prior and (pid,team) not in old:
                unit=prior[pid][f.FEATURES.index("projected_pp_unit")]
                if unit in (1,2):old[(pid,team)]=(unit,prev)
    out=[]
    for pid,name,team,p,rank,*_ in record.get("players",[]):
        if pid not in vals or not (type(p) in (int,float) and 0<p<1): continue
        d=dict(zip(f.FEATURES,vals[pid]))
        shot,shot10,ev,recent_ev,ixg=(d[k] for k in
            ("shots_l5","shots_l10","ev_toi_min","recent_ev_toi_min","ixg_pg"))
        # Require all core signals, don't convert absence to zero.
        core=None
        if all(v is not None for v in (shot,shot10,ev,recent_ev,ixg)):
            core=(1.,a.logit(p),math.log1p(shot),shot-shot10,
                  (recent_ev-ev)/5,math.log1p(ixg))
        pp=None
        unit=d.get("projected_pp_unit");pp_toi=d.get("pp_toi_pg_min");prev=old.get((pid,team))
        target=f.time(payload.get("captured_at"))
        if core and unit in (1,2) and pp_toi is not None and prev and target and (target-prev[1]).days<=14:
            pp=(*core,pp_toi/3,float(unit==1),float(prev[0]==2 and unit==1))
        out.append(dict(pid=pid,name=name,team=team,p=p,rank=rank,spike=core,spike_pp=pp))
    return out


def fit(samples,kind):
    anchor=[0.,1.]+[0.]*(len(samples[0][0][kind])-2);w=anchor.copy()
    weights=[3. if r["rank"]<=30 else 1. for r,_ in samples];total=sum(weights)
    for _ in range(60):
        grad=[0.]*len(w)
        for (r,y),wt in zip(samples,weights):
            x=r[kind]; err=(a.sigmoid(sum(p*q for p,q in zip(w,x)))-y)*wt
            for j in range(len(w)):grad[j]+=err*x[j]
        w=[u-.25*(g/total+.025*(u-v)) for u,g,v in zip(w,grad,anchor)]
    return w


def picks(rows,weights=None,kind=None):
    if weights is None:
        ordered=sorted(rows,key=lambda r:(r["rank"],r["pid"]))
        return [[r["pid"],r["name"],r["team"],r["p"]] for r in ordered[:TOP]]
    scores=[(a.sigmoid(sum(w*x for w,x in zip(weights,r[kind]))),r) for r in rows]
    return [[r["pid"],r["name"],r["team"],round(p,6)]
            for p,r in sorted(scores,key=lambda q:(-q[0],q[1]["pid"]))[:TOP]]


def forecast(record,payload,history,now):
    start=f.time(record.get("first_start")); observed=f.time(payload.get("captured_at")) if payload else None
    if (not start or not observed or not observed<=now<start or record.get("final")
        or record.get("demo") or record.get("compacted")
        or record.get("source")!="workflow" or record.get("results") or a.digest(record)!=record.get("content_hash")):return None
    previous=[(r,p) for r,p in history if r.get("day","")<record["day"] and p]
    previous.sort(key=lambda q:q[0]["day"])
    rows=rows_for(record,payload,previous)
    if len(rows)<TOP:return None
    # Only already settled prior labels available at current actual capture.
    valid=[]
    for i,(r,p) in enumerate(previous):
        s=a.verified(r)
        if s and s["settled"]<now:
            valid.append((s,rows_for(r,p,previous[:i])))
    valid=valid[-WINDOW:]
    variants={}
    for kind in KINDS:
        train=[[(r,int(r["pid"] in s["scorers"])) for r in rs if r[kind] is not None] for s,rs in valid]
        sample=[r for d in train for r in d]
        covered=[r for r in rows if r[kind] is not None]
        n=sum(bool(d) for d in train)
        base=picks(covered) if len(covered)>=TOP else []
        item=dict(covered=len(covered),train_slates=n,train_rows=len(sample),baseline=base,candidate=[],
                  status="collecting evidence")
        if n>=MIN_TRAIN and len(sample)>=MIN_ROWS and len(covered)>=TOP:
            weights=fit(sample,kind)
            item.update(candidate=picks(covered,weights,kind),weights=weights,status="shadow forecast")
        variants[kind]=item
    p=dict(version=VERSION,day=record["day"],model_hash=record["content_hash"],
           feature_hash=payload["hash"],first_start=record["first_start"],captured_at=now.isoformat(),
           population=len(rows),elite=picks(rows),variants=variants)
    p["hash"]=digest(p)
    return p


def grade(forecast,record):
    s=a.verified(record)
    if (not s or forecast.get("version")!=VERSION or forecast.get("hash")!=digest(forecast)
        or forecast.get("model_hash")!=record.get("content_hash") or forecast.get("day")!=record.get("day")):return None
    observed=f.time(forecast.get("captured_at")); start=f.time(record.get("first_start"))
    if not observed or not start or observed>=start or forecast.get("first_start")!=record.get("first_start"):return None
    available={r[0]:(r[1],r[2]) for r in record["players"]}
    def valid_picks(rows):
        return len(rows)==TOP and len({r[0] for r in rows})==TOP and all(available.get(r[0])==tuple(r[1:3]) for r in rows)
    if not valid_picks(forecast["elite"]):return None
    def score(rows):
        return dict(hits=sum(r[0] in s["scorers"] for r in rows),slots=len(rows))
    variants={}
    for k,v in forecast["variants"].items():
        if valid_picks(v["candidate"]) and valid_picks(v["baseline"]):
            variants[k]=dict(baseline=score(v["baseline"]),candidate=score(v["candidate"]))
    return dict(day=forecast["day"],elite=score(forecast["elite"]),variants=variants)


def summary(days):
    elite=dict(hits=sum(d["elite"]["hits"] for d in days),slots=sum(d["elite"]["slots"] for d in days))
    variants={}
    for k in KINDS:
        arr=[d["variants"][k] for d in days if k in d["variants"]]
        variants[k]=dict(slates=len(arr),**{arm:dict(hits=sum(t[arm]["hits"] for t in arr),
                    slots=sum(t[arm]["slots"] for t in arr)) for arm in ("baseline","candidate")})
    return dict(version=VERSION,settled_slates=len(days),elite=elite,variants=variants,
                note="Research only; prospective comparisons use the same covered injury-filtered candidates. Actual participation not independently verified.")


def update(root=ROOT,now=None):
    now=now or datetime.now(timezone.utc)
    root=Path(root);records=a.load_records(root);payloads=f.load_inputs(root)
    from zoneinfo import ZoneInfo
    day=now.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    current=next((r for r in records if r.get("day")==day),None)
    hist=[(r,payloads.get(r.get("day"))) for r in records]
    if current and payloads.get(day):
        path=root/"elite_three"/(day+".json")
        previous=load(path)
        # Keep an unchanged pregame forecast. If the underlying official freeze
        # refreshes, re-freeze only before the first puck drop.
        if not previous or previous.get("model_hash")!=current.get("content_hash") or previous.get("feature_hash")!=payloads[day].get("hash"):
            out=forecast(current,payloads[day],hist,now)
            if out:write(path,out)
    by={r.get("day"):r for r in records};settled=[]
    for p in sorted((root/"elite_three").glob("????-??-??.json")):
        rr=load(p)
        if rr and p.stem in by:
            try:
                g=grade(rr,by[p.stem])
                if g:settled.append(g)
            except (KeyError,TypeError,ValueError):pass
    report=summary(settled[-60:])
    write(root/"elite_three"/"summary.json",report)
    return report


def read(day,root=ROOT):
    p=load(Path(root)/"elite_three"/(day+".json"))
    try: return p if p and p.get("version")==VERSION and p.get("hash")==digest(p) else None
    except (TypeError,ValueError,AttributeError):return None


if __name__=="__main__":
    r=update();print("Elite 3 shadow research settled slates:",r["settled_slates"])
