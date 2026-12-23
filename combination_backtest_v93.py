"""One-off MoneyPuck.com retrospective. No production predictions are written.
Outcome labels follow verified original accuracy logs; no post-date shots.
"""
from pathlib import Path
from collections import defaultdict, Counter
import hashlib, json, math
import null_adaptive_v90 as a
import xg_v59 as xg
import zone_profiles_v92 as z
from zone_backtest_v92 import load, strict_candidates, ROOT
from team_names import canonical_abbr

BOOK_HASHED=('schema','day','kind','source','method','books','odds_updated','frozen_at','first_start','top','rows')


def date_map(records):
    dates={}; conflicts=set()
    for r in records:
        if not a.verified(r): continue
        for g in r["games"]:
            gid=int(g)
            if gid in dates and dates[gid]!=r["day"]: conflicts.add(gid)
            dates[gid]=r["day"]
    return {k:v for k,v in dates.items() if k not in conflicts}


def shot_index(rows,dates):
    """Prior team game window, not individual GP/TOI. No inferred participation."""
    games=defaultdict(set); stats=defaultdict(lambda:[0,0.,0.])
    dup=Counter((z.idnum(r.get("game_id")),z.idnum(r.get("shotID"))) for r in rows)
    for r in rows:
        gid,shotid=z.idnum(r.get("game_id")),z.idnum(r.get("shotID"))
        if not gid or not shotid or dup[(gid,shotid)]!=1: continue
        gid=int(f"2026{gid:06d}") if gid<1000000 else gid
        day=dates.get(gid)
        if not day or z.num(r.get("isPlayoffGame"))!=0 or z.num(r.get("shotOnEmptyNet"))!=0: continue
        home,away,team=(canonical_abbr(r.get(k)) for k in ("homeTeamCode","awayTeamCode","teamCode"))
        ih=z.num(r.get("isHomeTeam")); pid=z.idnum(r.get("shooterPlayerId"))
        if not home or not away or home==away or ih not in (0,1) or team!=(home if ih else away) or not pid: continue
        q=z.num(r.get("xGoal")); on=z.num(r.get("shotWasOnGoal")); goal=z.num(r.get("goal"))
        hs,aws=z.num(r.get("homeSkatersOnIce")),z.num(r.get("awaySkatersOnIce"))
        if q is None or not 0<=q<=1 or on not in (0,1) or goal not in (0,1) or hs not in (3,4,5,6) or aws not in (3,4,5,6): continue
        games[home].add((day,gid));games[away].add((day,gid))
        v=stats[(team,pid,gid)];v[0]+=int(bool(on or goal));v[1]+=q
        us,them=(hs,aws) if ih else (aws,hs)
        if (us,them) in ((5,4),(5,3),(4,3)):v[2]+=q
    return games,stats


def recent(index,team,pid,day):
    games,stats=index
    previous=sorted((g for g in games[team] if g[0]<day),reverse=True)[:5]
    if len(previous)!=5: return None
    # At least three covered shot-producing games. Rates are per team game,
    # not per individual appearance, and don't assume availability on zero-shot dates.
    vals=[stats[(team,pid,g)] for _,g in previous if (team,pid,g) in stats]
    if len(vals)<3: return None
    return tuple(sum(r[i] for r in vals)/5 for i in range(3))


def market(record, book):
    try:
        body={k:book.get(k) for k in BOOK_HASHED}
        h=hashlib.sha256(json.dumps(body,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
        t,fr,st=map(a.time,(book["odds_updated"],book["frozen_at"],book["first_start"]))
        if (h!=book["content_hash"] or book["day"]!=record["day"] or book["first_start"]!=record["first_start"]
            or book["kind"]!="frozen" or book.get("demo") or not(t and fr and st and t<=fr<st)
            or not str(book.get("source","")).startswith("PropLine")):return {}
        counts=Counter(r[0] for r in book["rows"])
        return {r[0]:r[1] for r in book["rows"] if counts[r[0]]==1 and r[2]>=3 and 0<r[1]<1}
    except (TypeError,ValueError,KeyError,IndexError):return {}


def numbers(record, data):
    try:
        times=[a.time(data[k]) for k in ("snapshot_at","frozen_at","first_start")]
        if (data["day"]!=record["day"] or data["first_start"]!=record["first_start"] or data["source"]!="workflow"
            or data["frozen_late"] or data["reconstructed"] or not all(times) or not times[0]<=times[1]<times[2]):return {}
        cols=data["players_cols"]
        roster=[dict(zip(cols,r)) for r in data["players"]]; counts=Counter(r["pid"] for r in roster)
        matched={(r["pid"],r["team"]) for r in data["matched"]}
        return {(r["pid"],r["team"]):int((r["pid"],r["team"]) in matched) for r in roster if counts[r["pid"]]==1}
    except (TypeError,ValueError,KeyError,IndexError):return {}


def make_rows(s,rec,index,root,prior):
    day=rec["day"]; inputs=load(root/"strict_card_inputs"/(day+".json"))
    cands=strict_candidates(rec,inputs)
    paper=load(root/"paper"/(day+".json"))
    books=market(rec,load(root/"accuracy_books"/(day+".json")))
    nums=numbers(rec,load(root/"gematria"/(day+".json")))
    # Player roles are archived roster labels, not confirmed starting lines.
    positions={}
    if paper.get("day")==day:
        cols=paper.get("cols",{}).get("players",[])
        for pid,r in (paper.get("players") or {}).items():
            d=dict(zip(cols,r))
            if d.get("pos") in ("C","L","R","F","LW","RW","D"):positions[(int(pid),d.get("team"))]=int(d["pos"]=="D")
    examples={r[0]:r for r in a.examples(s,prior)}
    result=[]
    for pid,_,team,p,rank,_ in s["rows"]:
        c=cands.get(pid,{})
        if c.get("team")!=team or c.get("p")!=p or c.get("phase")!="pregame" or str(c.get("game_id")) not in rec["games"]:continue
        q=recent(index,team,pid,day)
        base=examples[pid][4]
        # Fixed transforms, no peek at evaluation-day outcomes.
        shot=tuple((math.log1p(q[0]),math.log1p(q[1]),math.log1p(q[2]))) if q else None
        pos=positions.get((pid,team)); m=books.get(pid); n=nums.get((pid,team))
        result.append((pid,p,rank,int(pid in s["scorers"]),base,shot,pos,m,n))
    return result


def transform(r,kind):
    base=r[4]
    if kind in ("combo","top_pool","role") and r[5] is not None:
        v=base+r[5]
        if kind=="role":
            if r[6] is None:return None
            v+= (float(r[6]),)+tuple(r[6]*x for x in r[5])
        return v
    if kind=="market" and r[7] is not None:return base+(a.logit(r[7]),)
    if kind=="numbers" and r[8] is not None:return base+(float(r[8]),)
    return None


def fit(rows,kind):
    dims=len(rows[0][4]); anchor=[0.,1.]+[0.]*(dims-2);w=anchor.copy()
    weighted=[(r,3. if kind=="top_pool" and r[2]<=50 else 1.) for r in rows]
    total=sum(v for r,v in weighted)
    for _ in range(65):
        grad=[0.]*dims
        for r,wt in weighted:
            x=r[4]; err=(a.sigmoid(sum(u*v for u,v in zip(w,x)))-r[3])*wt
            for j in range(dims):grad[j]+=err*x[j]
        w=[u-.25*(g/total+.025*(u-v)) for u,g,v in zip(w,grad,anchor)]
    return w


def evaluate(slates, datasets):
    out={}
    for kind in ("combo","top_pool","role","market","numbers"):
        data={}
        for s in slates:
            data[s["day"]]=[(*r[:4],v) for r in datasets.get(s["day"],[]) if (v:=transform(r,kind)) is not None]
        nights=[]
        for s in slates[-21:]:
            tr=[data[t["day"]] for t in a.history_for(slates,s)]
            train=[r for d in tr for r in d]; test=data[s["day"]]
            if sum(bool(d) for d in tr)<14 or len(train)<500 or len(test)<10:continue
            # Same complete-case population for baseline and candidate.
            w=fit(train,kind);b=fit([(*r[:4],r[4][:4]) for r in train],"base")
            pred=lambda weights:[a.sigmoid(sum(u*v for u,v in zip(weights,r[4]))) for r in test]
            nights.append(dict(day=s["day"].isoformat(),raw=a.metrics(test,[r[1] for r in test],True),
                               baseline=a.metrics(test,pred(b)),candidate=a.metrics(test,pred(w))))
        out[kind]=dict(covered_rows=sum(map(len,data.values())),test_slates=len(nights),
                       raw=a.summarize(nights,"raw"),baseline=a.summarize(nights,"baseline"),candidate=a.summarize(nights,"candidate"),
                       last7={k:a.summarize(nights[-7:],k) for k in ("raw","baseline","candidate")})
        print("VARIANT "+kind+" "+json.dumps(out[kind],sort_keys=True),flush=True)
    return out


def main():
    records=a.load_records(ROOT);by={r["day"]:r for r in records if r.get("day")}
    slates=sorted([s for r in records if (s:=a.verified(r)) and s["day"].year==2026],key=lambda s:s["day"])[-49:]
    dates=xg.fetch_game_dates("20262027")
    if not dates:
        dates=date_map(records);print("Using verified archived game dates; incomplete season coverage",flush=True)
    raw=xg._default_get(xg.SHOTS_URL.format(yr=2026)).content; rows=xg.read_shots(raw,xg.SHOT_COLUMNS)
    if not rows or not dates:raise SystemExit("No usable shot or game-date data")
    ix=shot_index(rows,dates);datasets={}
    for s in slates:
        day=s["day"].isoformat()
        if any(dates.get(int(g))!=day for g in by[day]["games"]):continue
        datasets[s["day"]]=make_rows(s,by[day],ix,ROOT,a.history_for(slates,s))
    print("INPUT "+json.dumps(dict(shot_rows=len(rows),verified_slates=len(slates),game_dates=len(dates),eligible_rows=sum(map(len,datasets.values())))),flush=True)
    result=evaluate(slates,datasets)
    print("COMBINATION_RESULT "+json.dumps(result,sort_keys=True),flush=True)

if __name__=="__main__":main()
