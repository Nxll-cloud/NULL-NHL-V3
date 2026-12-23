"""Research-only NHL market comparison. No requests, no production mutation.
Per-book quote timestamps are mandatory; use a conservative known-book set,
not exchanges, duplicate affiliated feeds or a best-price proxy for consensus.
"""
from collections import defaultdict
from datetime import timedelta, datetime, timezone
from pathlib import Path
from statistics import median
import base64
import json
import zlib
import math
import unicodedata
import re
import null_adaptive_v90 as a
import adaptive_features_v91 as f
import elite_three_v94 as e

ROOT=a.ROOT
VERSION="v95.0"
BOOKS={"DraftKings","FanDuel","BetMGM","BetRivers","Fanatics","Hard Rock Bet","Pinnacle","Bally Bet","betPARX"}
AGE=60
MIN_BOOKS=3

def norm(x):
    return re.sub(r"[^a-z0-9]+"," ",unicodedata.normalize("NFKD",x.lower()).encode("ascii","ignore").decode()).strip()

def implied(x):
    if type(x) not in (int,float) or not math.isfinite(x) or abs(x)<100 or abs(x)>100000:return None
    return 100/(x+100) if x>0 else -x/(100-x)

def quotes(p):
    try:
        d=p.get("ev_prices")
        if d is None:
            d=json.loads(zlib.decompressobj().decompress(base64.b64decode(p["ev_prices_z1"],validate=True),2_000_000))
        return d if isinstance(d,dict) else {}
    except (KeyError,TypeError,ValueError,zlib.error):return {}

def quality(p,pid,scan,start,ev):
    vals={}
    for code,q in (ev.get(str(pid)) or {}).items():
        book=p.get("books",{}).get(code,code)
        if book not in BOOKS or book in vals or not isinstance(q,list) or len(q)!=3:continue
        y=implied(q[0]);n=implied(q[1]);t=f.time(q[2])
        # Scan stamp is minute precision. Permit only its own minute, still strictly pre-puck.
        if y is None or not t or not scan-timedelta(minutes=AGE)<=t<min(start,scan+timedelta(minutes=1)):continue
        vals[book]=(y,n)
    if len(vals)<MIN_BOOKS:return None
    # Reject extreme outliers by absolute implied-probability deviation; do not treat
    # a best-price outlier as a signal. This is a fixed research guard, not calibrated.
    mid=median(y for y,n in vals.values())
    filtered={k:(y,n) for k,(y,n) in vals.items() if abs(y-mid)<=.10}
    if len(filtered)<MIN_BOOKS:return None
    raw=[y for y,n in filtered.values()]
    two=[y/(y+n) for y,n in filtered.values() if n is not None and 1<=y+n<=1.4]
    return dict(n=len(filtered),market=median(raw)*.86,raw=median(raw),
                spread=max(raw)-min(raw),twoside=median(two) if len(two)>=MIN_BOOKS else None,
                quoted=sorted(filtered),excluded=len(vals)-len(filtered))

def rows(p,r,now=None):
    """Historical: compare verified participation only, per-game closing time.
    Prospective: only genuine pre-slate freeze, verified recent injury evidence.
    """
    if not p or p.get("day")!=r.get("day") or p.get("injury_filter")!="ok" or not p.get("injury_check"):return []
    try:
        if a.digest(r)!=r.get("content_hash") or r.get("source")!="workflow" or r.get("demo") or r.get("compacted"):return []
        freeze,start=f.time(r["frozen_at"]),f.time(r["first_start"])
        if not freeze or not start or freeze>=start:return []
        settled=a.verified(r) if now is None else None
        if now is None and not settled and r.get("results") is not None:return []
        if now is None and not settled and not r.get("final"):return []
        inj=p["injury_check"]; stamp=f.time(inj["at"])
        if now is not None and (r.get("final") or r.get("results") or not stamp or not freeze<=now<start or not now-timedelta(minutes=120)<=stamp<=now):return []
        excluded={(norm(n),t) for n,t in inj["excluded"]}
        ev=quotes(p);out=[]
        for pid,name,team,prob,rank,*_ in r["players"]:
            if (norm(name),team) in excluded:continue
            v=p.get("players",{}).get(str(pid))
            if not v or len(v)!=8 or v[1]!=team or norm(v[0])!=norm(name) or not v[6]:continue
            gs=[(gid,g) for gid,g in p["games"].items() if team in (g["home"],g["away"])]
            if len(gs)!=1:continue
            gid,g=gs[0]; st=f.time(g["start"]);c=v[6]
            if not st or gid not in r["games"] or type(c[0]) is not int or not 0<=c[0]<len(p["scans"]):continue
            scan,source=p["scans"][c[0]]; scan=f.time(scan)
            if not scan or scan>=st or source!="propline":continue
            if now is None:
                if not g.get("final") or g.get("participation_verified") is not True or v[7] not in (0,1):continue
                if settled and int(pid in r["results"]["strict_games"][gid]["scorers"])!=v[7]:continue
            elif g.get("closed") or v[7] is not None or scan>now or now-scan>timedelta(minutes=AGE):continue
            q=quality(p,pid,scan,min(st,now) if now is not None else st,ev)
            if q is None:continue
            out.append(dict(pid=pid,name=name,team=team,gid=gid,p=prob,rank=rank,day=r["day"],**q,
                            label_source="model+paper" if settled else "paper only", y=v[7] if now is None else None))
        return out
    except (KeyError,TypeError,ValueError,IndexError,AttributeError):return []

RULES={"model":lambda r:r["p"],"market":lambda r:r["market"],
       "blend":lambda r:(r["p"]+r["market"])/2,
       "market_tight":lambda r:r["market"]-.5*r["spread"],
       "blend_tight":lambda r:(r["p"]+r["market"])/2-.25*r["spread"]}

def rank(rows,key,n):
    return sorted(rows,key=lambda r:(-RULES[key](r),r["pid"]))[:n]

def measure(groups,n):
    result={}
    for k in RULES:
        ps=[r for group in groups if len(group)>=n for r in rank(group,k,n)]
        result[k]=dict(hits=sum(r["y"] for r in ps),slots=len(ps))
    return result

def backtest(pairs):
    data=[rs for p,r in pairs if (rs:=rows(p,r))]
    games=defaultdict(list)
    for rs in data:
        for r in rs:games[(r["day"],r["gid"])].append(r)
    def tally(rs):return dict(n=len(rs),hits=sum(r["y"] for r in rs))
    both=[];model=[];market=[]
    for rs in data:
        m={r["pid"] for r in rank(rs,"model",10)};b={r["pid"] for r in rank(rs,"market",10)}
        both.extend(r for r in rs if r["pid"] in m&b)
        model.extend(r for r in rs if r["pid"] in m-b)
        market.extend(r for r in rs if r["pid"] in b-m)
    return dict(slates=len(data),games=len(games),population=tally([r for rs in data for r in rs]),
                slate_top10=measure(data,10),slate_top3=measure(data,3),game_top3=measure(list(games.values()),3),
                game_top1=measure(list(games.values()),1),agreement={k:tally(v) for k,v in (("both",both),("model_only",model),("market_only",market))},
                per_day={rs[0]["day"]:dict(population=tally(rs),top10=measure([rs],10),top3=measure([rs],3)) for rs in data},
                note="Retrospective game-close quotes; different game cutoff times, participation-conditioned. Paper-only labels allowed for finalized participation-verified games when full model results absent. Do not treat as pre-slate forecasts.")

def forecast(p,r,now,features=None):
    covered=rows(p,r,now)
    if len(covered)<10:return None
    # Supplement only from genuinely saved, validated data; no imputation.
    evidence=f.validated(features,r) if features else {}
    feature_time=f.time(features.get("captured_at")) if features else None
    if not feature_time or feature_time>now:evidence={}
    for row in covered:
        x=dict(zip(f.FEATURES,evidence.get(row["pid"],[])))
        row["signals"]={k:x.get(k) for k in ("shots_l5","shots_l10","ixg_pg","recent_ev_toi_min","ev_toi_min","projected_pp_unit")}
    top={k:[[x["pid"],x["name"],x["team"],round(RULES[k](x),6)] for x in rank(covered,k,10)] for k in RULES}
    payload=dict(version=VERSION,day=r["day"],model_hash=r["content_hash"],captured_at=now.isoformat(),first_start=r["first_start"],
                 population=len(covered),top=top,evidence=[[x["pid"], round(x["market"],5), x["n"], round(x["spread"],5), x["signals"]] for x in covered],note="Research ranking scores, not calibrated probabilities; no automatic promotion.")
    payload["hash"]=e.digest(payload)
    return payload

def update(root=ROOT,now=None):
    from zoneinfo import ZoneInfo
    now=now or datetime.now(timezone.utc);root=Path(root)
    day=now.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    path=root/"market_convergence"/(day+".json")
    current=e.load(root/"accuracy"/(day+".json"))
    paper=e.load(root/"paper"/(day+".json"))
    features=e.load(root/"adaptive_inputs"/(day+".json"))
    old=e.load(path)
    if current and (not old or old.get("model_hash")!=current.get("content_hash")):
        result=forecast(paper,current,now,features)
        if result and len(json.dumps(result,separators=(",",":")).encode())<99000:e.write(path,result)
    # Keep prospective scores exclusively tied to the frozen original model.
    reports={k:dict(hits=0,slots=0) for k in RULES}
    n=0
    for q in sorted((root/"market_convergence").glob("????-??-??.json"))[-60:]:
        v=e.load(q);r=e.load(root/"accuracy"/q.name)
        try:
            s=a.verified(r)
            if not s or v["hash"]!=e.digest(v) or v["version"]!=VERSION or v["model_hash"]!=r["content_hash"] or not f.time(v["captured_at"])<f.time(r["first_start"]):continue
            ids={x[0] for x in r["players"]}
            if set(v["top"])!=set(RULES) or any(len(ls)!=10 or len({x[0] for x in ls})!=10 or any(x[0] not in ids for x in ls) for ls in v["top"].values()):continue
            for k in RULES:
                reports[k]["hits"]+=sum(x[0] in s["scorers"] for x in v["top"][k]);reports[k]["slots"]+=10
            n+=1
        except (KeyError,TypeError,ValueError,AttributeError):continue
    summary=dict(version=VERSION,settled=n,top10=reports)
    e.write(root/"market_convergence"/"summary.json",summary)
    return summary

if __name__=="__main__":
    import sys
    if len(sys.argv)>1:
        pairs=[]
        for path in sorted(Path(sys.argv[1]).glob("*.json")):
            x=e.load(path);pairs.append((x["paper"],x["acc"]))
        print(json.dumps(backtest(pairs),indent=2))
    else:print(update())
