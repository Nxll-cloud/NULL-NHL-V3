"""One-off historical research using prior-day MoneyPuck shots and archived verified freezes.
No new score or forecast writes. The shot file is a retrospective reconstruction.
"""
from collections import defaultdict, Counter
import math
import json
import null_adaptive_v90 as a
import combination_backtest_v93 as c
import xg_v59 as xg
import zone_profiles_v92 as z
from team_names import canonical_abbr
from zone_backtest_v92 import ROOT, load, strict_candidates

KINDS=("allocation","pp_matchup","danger_momentum","finishing","drought","combined")

def index(rows,dates):
    games=defaultdict(set); team=defaultdict(lambda:[0.,0.,0.]); player=defaultdict(lambda:[0.,0.,0.,0.,0.])
    duplicates=Counter((z.idnum(r.get("game_id")),z.idnum(r.get("shotID"))) for r in rows)
    for r in rows:
        gid,sid=z.idnum(r.get("game_id")),z.idnum(r.get("shotID"))
        if not gid or not sid or duplicates[(gid,sid)]!=1:continue
        gid=int(f"2026{gid:06d}") if gid<1000000 else gid
        day=dates.get(gid)
        if not day or z.num(r.get("isPlayoffGame"))!=0 or z.num(r.get("shotOnEmptyNet"))!=0:continue
        h,v,t=(canonical_abbr(r.get(k)) for k in ("homeTeamCode","awayTeamCode","teamCode"))
        ih=z.num(r.get("isHomeTeam"));pid=z.idnum(r.get("shooterPlayerId"))
        q,g=z.num(r.get("xGoal")),z.num(r.get("goal"))
        hs,vs=z.num(r.get("homeSkatersOnIce")),z.num(r.get("awaySkatersOnIce"))
        if not h or not v or h==v or ih not in (0,1) or t!=(h if ih else v) or not pid or q is None or not 0<=q<=1 or g not in (0,1) or hs not in (3,4,5,6) or vs not in (3,4,5,6):continue
        opp=v if ih else h;us,them=(hs,vs) if ih else (vs,hs)
        pp=(us,them) in ((5,4),(5,3),(4,3))
        games[h].add((day,gid));games[v].add((day,gid))
        team[(t,gid)][0]+=q;team[(opp,gid)][1]+=q;team[(opp,gid)][2]+=q*pp
        p=player[(t,pid,gid)];p[0]+=q;p[1]+=g;p[2]+=q*(q>=.15);p[3]+=q*pp;p[4]+=1
    return games,team,player

def features(ix,t,opp,pid,day):
    games,team,player=ix
    def prev(name):return [g for d,g in sorted(games[name],reverse=True) if d<day]
    tg,og=prev(t),prev(opp)
    if len(tg)<5 or len(og)<5:return {}
    recent=[player[(t,pid,g)] for g in tg[:5] if (t,pid,g) in player]
    if len(recent)<3:return {}
    q=sum(r[0] for r in recent);pp=sum(r[3] for r in recent)
    attack=sum(team[(t,g)][0] for g in tg[:5]);defend=sum(team[(opp,g)][1] for g in og[:5])
    pp_allow=sum(team[(opp,g)][2] for g in og[:5])/5
    out={}
    if attack>0:
        share=q/attack
        out["allocation"]=(math.log1p((attack+defend)/10*share),share)
    out["pp_matchup"]=(math.log1p(pp/5),math.log1p(pp/5*pp_allow))
    old=[player[(t,pid,g)] for g in tg[5:10] if (t,pid,g) in player]
    if len(tg)>=10 and len(old)>=3:
        danger=sum(r[2] for r in recent)/5
        out["danger_momentum"]=(math.log1p(danger),danger-sum(r[2] for r in old)/5)
    season=[player[(t,pid,g)] for g in tg if (t,pid,g) in player]
    sx=sum(r[0] for r in season);sg=sum(r[1] for r in season)
    if len(season)>=8 and sx>=3:out["finishing"]=((sg-sx)/(sx+10),)
    out["drought"]=(q/5,float(sum(r[1] for r in recent)==0)*q/5)
    # Drought only means zero goals in covered team-game shot record, not five verified appearances.
    if all(k in out for k in KINDS[:-1]):
        out["combined"]=tuple(v for k in KINDS[:-1] for v in out[k])
    return out

def evaluate(slates,data):
    result={}
    for k in KINDS:
        ds={s["day"]:[(*r[:4],(1.,a.logit(r[1]),*r[4][k])) for r in data.get(s["day"],[]) if k in r[4]] for s in slates}
        nights=[]
        for s in slates[-21:]:
            tr=[ds[t["day"]] for t in a.history_for(slates,s)]
            train=[r for n in tr for r in n];test=ds[s["day"]]
            if sum(bool(n) for n in tr)<14 or len(train)<500 or len(test)<10:continue
            w=c.fit(train,"top_pool")
            scores=[a.sigmoid(sum(x*y for x,y in zip(w,r[4]))) for r in test]
            base=sorted(test,key=lambda r:(r[2],r[0]))
            cand=[r for r,p in sorted(zip(test,scores),key=lambda z:(-z[1],z[0][0]))]
            nights.append(dict(day=s["day"].isoformat(),n=len(test),base10=sum(r[3] for r in base[:10]),candidate10=sum(r[3] for r in cand[:10]),base3=sum(r[3] for r in base[:3]),candidate3=sum(r[3] for r in cand[:3]),base_loss=a.metrics(test,[r[1] for r in test])["log_loss"],candidate_loss=a.metrics(test,scores)["log_loss"]))
        def agg(ns):
            return dict(slates=len(ns),rows=sum(r["n"] for r in ns),**{key:sum(r[key] for r in ns) for key in ("base10","candidate10","base3","candidate3")})
        result[k]=dict(**agg(nights),recent7=agg(nights[-7:]),available_rows=sum(map(len,ds.values())))
    return result

def main():
    records=a.load_records(ROOT);by={r["day"]:r for r in records}
    slates=sorted([s for r in records if (s:=a.verified(r)) and s["day"].year==2026],key=lambda s:s["day"])[-49:]
    dates=xg.fetch_game_dates("20262027") or c.date_map(records)
    shots=xg.read_shots(xg._default_get(xg.SHOTS_URL.format(yr=2026)).content,xg.SHOT_COLUMNS)
    if not shots or not dates:raise SystemExit("No date/shot data")
    ix=index(shots,dates);data={}
    for s in slates:
        day=s["day"].isoformat();r=by[day]
        if any(dates.get(int(g))!=day for g in r["games"]):continue
        cs=strict_candidates(r,load(ROOT/"strict_card_inputs"/(day+".json")))
        out=[]
        for pid,name,team,p,rank,_ in s["rows"]:
            t=cs.get(pid,{})
            if t.get("team")!=team or t.get("p")!=p or t.get("phase")!="pregame" or str(t.get("game_id")) not in r["games"] or not t.get("opp"):continue
            v=features(ix,team,t["opp"],pid,day)
            if v:out.append((pid,p,rank,int(pid in s["scorers"]),v))
        data[s["day"]]=out
    result=dict(verified_slates=len(slates),shot_rows=len(shots),dated_games=len(dates),source="MoneyPuck.com",variants=evaluate(slates,data),note="Reconstructed prior covered team games; incomplete dates, no shift time, penalty count, true market team totals or line chemistry. No automatic promotion.")
    print("V96_RESULT "+json.dumps(result,sort_keys=True),flush=True)
if __name__=="__main__":main()
