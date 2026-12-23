"""One-off reconstructed shot/PP opportunity research, separate from forward TOI model."""
import json, math
from collections import defaultdict
import combination_backtest_v93 as c
import null_adaptive_v90 as a
import xg_v59 as xg
from zone_backtest_v92 import ROOT,load,strict_candidates


def previous_window(index,team,pid,day):
    games,stats=index
    prev=sorted((g for g in games[team] if g[0]<day),reverse=True)[5:10]
    if len(prev)!=5:return None
    vals=[stats[(team,pid,g)] for _,g in prev if (team,pid,g) in stats]
    if len(vals)<3:return None
    return tuple(sum(r[i] for r in vals)/5 for i in range(3))


def score(rows,ps,baseline=False):
    ranked=sorted(zip(rows,ps),key=lambda z:(z[0][2],z[0][0]) if baseline else (-z[1],z[0][0]))[:3]
    return dict(hits=sum(r[3] for r,_ in ranked),slots=len(ranked))


def study(slates,datasets):
    nights=[]
    for s in slates[-21:]:
        prior=[datasets.get(t["day"],[]) for t in a.history_for(slates,s)]
        tr=[r for d in prior for r in d];test=datasets.get(s["day"],[])
        if sum(bool(d) for d in prior)<14 or len(tr)<500 or len(test)<3:continue
        w=c.fit(tr,"top_pool")
        ps=[a.sigmoid(sum(p*q for p,q in zip(w,r[4]))) for r in test]
        nights.append(dict(day=s["day"].isoformat(),n=len(test),base=score(test,[r[1] for r in test],True),spike=score(test,ps)))
    def sumup(ns,k):
        return dict(hits=sum(r[k]["hits"] for r in ns),slots=sum(r[k]["slots"] for r in ns))
    return dict(slates=len(nights),rows=sum(r["n"] for r in nights),
                baseline=sumup(nights,"base"),spike=sumup(nights,"spike"),
                last7={k:sumup(nights[-7:],k) for k in ("base","spike")},nights=nights)


def main():
    rs=a.load_records(ROOT);by={r["day"]:r for r in rs if r.get("day")}
    sl=sorted([s for r in rs if (s:=a.verified(r)) and s["day"].year==2026],key=lambda s:s["day"])[-49:]
    dates=xg.fetch_game_dates("20262027") or c.date_map(rs)
    rows=xg.read_shots(xg._default_get(xg.SHOTS_URL.format(yr=2026)).content,xg.SHOT_COLUMNS)
    if not dates or not rows:raise SystemExit("No verified date/shot input")
    ix=c.shot_index(rows,dates);data={}
    for s in sl:
        day=s["day"].isoformat();rec=by[day]
        if any(dates.get(int(g))!=day for g in rec["games"]):continue
        cand=strict_candidates(rec,load(ROOT/"strict_card_inputs"/(day+".json")))
        out=[]
        for pid,_,team,p,rank,_ in s["rows"]:
            t=cand.get(pid,{})
            if t.get("team")!=team or t.get("p")!=p or t.get("phase")!="pregame" or str(t.get("game_id")) not in rec["games"]:continue
            q=c.recent(ix,team,pid,day);old=previous_window(ix,team,pid,day)
            if q is None or old is None:continue
            v=(1.,a.logit(p),math.log1p(q[0]),math.log1p(q[1]),math.log1p(q[2]),
               q[0]-old[0],q[1]-old[1],q[2]-old[2])
            out.append((pid,p,rank,int(pid in s["scorers"]),v))
        data[s["day"]]=out
    full=[(sum(r[0] in s["scorers"] for r in sorted(s["rows"],key=lambda p:p[4])[:3]),3) for s in sl[-21:]]
    result=dict(source="MoneyPuck.com",note="Reconstructed shot changes, not true TOI or lineup promotion; partial season date coverage possible.",
                verified_slates=len(sl),shot_rows=len(rows),covered_rows=sum(map(len,data.values())),
                full_archive_elite=dict(hits=sum(x for x,y in full),slots=sum(y for x,y in full)),spike_study=study(sl,data))
    print("ELITE_BACKTEST_RESULT "+json.dumps(result,sort_keys=True),flush=True)

if __name__=="__main__":main()
