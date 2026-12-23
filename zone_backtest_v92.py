"""One-off retrospective analysis. Never writes frozen inputs or predictions.
MoneyPuck.com current downloadable shot data reconstructed by historical game
date. Not a prospective validation: historical file revisions may exist.
"""
import json
import sys
from pathlib import Path
from collections import defaultdict, Counter
import null_adaptive_v90 as a
import adaptive_features_v91 as f
import zone_profiles_v92 as z
import xg_v59 as xg

ROOT=Path(__file__).resolve().parent/"snapshots"


def load(path):
    try: return json.loads(path.read_text())
    except (OSError,ValueError): return {}


def strict_candidates(record, inputs):
    if (inputs.get("day")!=record["day"] or inputs.get("frozen_at")!=record["frozen_at"]
        or inputs.get("first_start")!=record["first_start"] or
        "ESPN out list at freeze time" not in str((record.get("parlay") or {}).get("note"))):
        return {}
    columns=inputs.get("columns",[])
    cands=[dict(zip(columns,c)) for c in inputs.get("candidates",[]) if isinstance(c,list)]
    counts=Counter(c.get("pid") for c in cands)
    return {c["pid"]:c for c in cands if counts[c.get("pid")]==1}


def data_for(s, record, inputs, profile):
    cands=strict_candidates(record,inputs)
    out=[]
    for pid,_,team,p,rank,_ in s["rows"]:
        c=cands.get(pid,{})
        if c.get("team")!=team or c.get("p")!=p or c.get("phase")!="pregame" or str(c.get("game_id")) not in record["games"]:
            continue
        opp=c.get("opp")
        g=(inputs.get("goalies") or {}).get(str(c["game_id"])+":"+str(opp)) or {}
        stamp=a.time(g.get("fetched_at"))
        goalie=g.get("goalie_id") if stamp and stamp<=s["freeze"] and g.get("status")=="confirmed" and g.get("source") else None
        v=z.lookup(profile,pid,team,opp,goalie)
        out.append((pid,p,rank,int(pid in s["scorers"]),[v.get(k) for k in z.FEATURES]))
    return out


def study(slates, datasets):
    results={}
    for i,name in enumerate(z.FEATURES):
        nights=[]
        for s in slates[-21:]:
            train_slates=[[r for r in datasets.get(t["day"],[]) if r[4][i] is not None] for t in a.history_for(slates,s)]
            tr=[r for ts in train_slates for r in ts]
            te=[r for r in datasets.get(s["day"],[]) if r[4][i] is not None]
            if sum(bool(t) for t in train_slates)<14 or len(tr)<500 or len(te)<10: continue
            vals=sorted(r[4][i] for r in tr); lo,hi=vals[len(vals)//3],vals[2*len(vals)//3]
            group=lambda v:int(v>lo)+int(v>hi)
            offsets=f.fit_bands(tr); residual=defaultdict(lambda:[0.,0])
            for _,p,_,y,x in tr:
                t=residual[(f.band(p),group(x[i]))]; t[0]+=y-f.calibrate(p,offsets);t[1]+=1
            ps=[f.calibrate(r[1],offsets) for r in te]
            qs=[]
            for p,r in zip(ps,te):
                v,n=residual[(f.band(r[1]),group(r[4][i]))]
                qs.append(min(.9999,max(.0001,p+v/(100+n))))
            nights.append(dict(day=s["day"].isoformat(),raw=a.metrics(te,[r[1] for r in te],True),
                               baseline=a.metrics(te,ps),candidate=a.metrics(te,qs)))
        results[name]=dict(covered_rows=sum(r[4][i] is not None for day in datasets.values() for r in day),
                           test_slates=len(nights),raw=a.summarize(nights,"raw"),
                           baseline=a.summarize(nights,"baseline"),candidate=a.summarize(nights,"candidate"))
    return results


def main():
    records=a.load_records(ROOT)
    by_day={r["day"]:r for r in records if r.get("day")}
    slates=sorted([s for r in records if (s:=a.verified(r)) and s["day"].year==2026],key=lambda s:s["day"])[-49:]
    if not slates: raise SystemExit("No verified archival slates")
    season="20262027"
    # One official public shot ZIP; no secrets. Match dates to NHL records.
    dates=xg.fetch_game_dates(season)
    if not dates:
        # The original archived game-ID/day records are authoritative for these
        # slates, and unmatched games are excluded instead of inferred.
        dates={}
        conflicts=set()
        for r in records:
            if not a.verified(r): continue
            for g in r["games"]:
                gid=int(g)
                if gid in dates and dates[gid]!=r["day"]: conflicts.add(gid)
                dates[gid]=r["day"]
        for gid in conflicts: dates.pop(gid,None)
        if not dates: raise SystemExit("No verified game ID/date mapping")
        print("Official date feed unavailable; using archived verified game IDs, incomplete season coverage",flush=True)
    raw=xg._default_get(xg.SHOTS_URL.format(yr=xg.mp_year(season))).content
    rows=xg.read_shots(raw,xg.SHOT_COLUMNS)
    if not rows: raise SystemExit("MoneyPuck shot file unavailable")
    print("MoneyPuck.com input rows:",len(rows),"NHL date records:",len(dates),flush=True)
    datasets={}
    for s in slates:
        day=s["day"].isoformat();rec=by_day[day]
        # Refuse an inconsistent archive/date join.
        if any(dates.get(int(g))!=day for g in rec["games"]): continue
        profile=z.aggregate(rows,dates,day,2026)
        if not profile: continue
        inp=load(ROOT/"strict_card_inputs"/(day+".json"))
        datasets[s["day"]]=data_for(s,rec,inp,profile)
        print(day,"eligible rows",len(datasets[s["day"]]),flush=True)
    print("ZONE_BACKTEST_RESULT "+json.dumps(dict(source="MoneyPuck.com",mode="retrospective reconstructed prior-date shot features; archived pregame goalie and out-list evidence",verified_slates=len(slates),eligible_slates=sum(bool(d) for d in datasets.values()),feature_results=study(slates,datasets)),sort_keys=True),flush=True)


if __name__=="__main__": main()
