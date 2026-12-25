"""Read-only, pre-slate SOG scouting. No changes to goal models or paper logs."""
from collections import Counter, defaultdict
from datetime import date, datetime, timezone, timedelta
from html import escape
import csv
import io
import math
import zipfile

ZONES = ("Net front", "Slot", "Left circle", "Right circle", "Left point",
         "Middle point", "Right point", "Other")
MIN_LOG_GAMES = 5


def number(v):
    try:
        n = float(v)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def pid(v):
    n = number(v)
    return int(n) if n is not None and n > 0 and n.is_integer() else None


def toi(v):
    try:
        m, s = map(int, str(v).split(":"))
        return m + s/60 if m >= 0 and 0 <= s < 60 else None
    except (ValueError, TypeError):
        return None


def mean(values):
    return sum(values)/len(values) if values else None


def log_rows(raw, day):
    """Strict regular-season pre-slate games, no fabricated zero values."""
    out = []
    seen = set()
    for r in raw or []:
        try:
            d = date.fromisoformat(r["gameDate"]).isoformat()
            game = pid(r["gameId"])
            shots = number(r["shots"])
            if d >= day or not game or game in seen or shots is None or shots < 0 or not shots.is_integer():
                continue
            seen.add(game)
            out.append(dict(date=d, id=game, shots=int(shots), opp=str(r.get("opponentAbbrev") or "?"),
                            home=r.get("homeRoadFlag"), toi=toi(r.get("toi"))))
        except (TypeError, ValueError, KeyError):
            continue
    return sorted(out, key=lambda r:(r["date"],r["id"]), reverse=True)


def metrics(rows, line, opponent_rate=None, league_rate=None):
    """Transparent, uncalibrated Poisson baseline, not an official probability."""
    season = mean([r["shots"] for r in rows])
    last = mean([r["shots"] for r in rows[:10]])
    last5 = mean([r["shots"] for r in rows[:5]])
    earlier = mean([r["shots"] for r in rows[5:]])
    projected = None
    if len(rows) >= MIN_LOG_GAMES:
        projected = .65*season + .35*last
        if opponent_rate is not None and league_rate and league_rate > 0:
            projected *= max(.85,min(1.15,1+.5*(opponent_rate/league_rate-1)))
    chance = None
    if projected is not None:
        cutoff = math.floor(line)+1
        # Lines are capped by the UI. Recurrence avoids large factorials.
        term = math.exp(-projected)
        cdf = term
        for k in range(1,cutoff):
            term *= projected/k
            cdf += term
        chance = min(1,max(0,1-cdf))
    def avg_toi(sample):
        values = [r["toi"] for r in sample]
        return mean(values) if values and all(v is not None for v in values) else None
    home = [r for r in rows if r["home"]=="H"]
    road = [r for r in rows if r["home"]=="R"]
    return dict(gp=len(rows),season=season,last10=last,last5=last5,earlier=earlier,projection=projected,
                chance=chance, hits=sum(r["shots"]>line for r in rows[:10]), sample=len(rows[:10]),
                toi3=avg_toi(rows[:3]),toi_season=avg_toi(rows),shots3=mean([r["shots"] for r in rows[:3]]),
                home=mean([r["shots"] for r in home]),road=mean([r["shots"] for r in road]),
                home_n=len(home),road_n=len(road),trend=(last5/earlier-1)*100 if earlier and last5 is not None else None)


def zone(x,y):
    """Attacking-end coordinates: rink x=25 blue line, x=89 goal line; signed y divided left/right."""
    if x is None or y is None or abs(x)>100 or abs(y)>43:
        return None
    if x<25 or x>89:
        return "Other"
    if x>=76 and abs(y)<=9:
        return "Net front"
    if x>=54 and abs(y)<=15:
        return "Slot"
    if x>=54:
        return "Left circle" if y>0 else "Right circle"
    return "Left point" if y>12 else "Right point" if y<-12 else "Middle point"


def aggregate(rows, dates, day, year, canonical):
    """Compact SOG-only aggregate, never retain the full shot file. Strict pre-day cutoff."""
    players=defaultdict(Counter)
    pp=defaultdict(Counter)
    teamgames=defaultdict(dict)
    shotgames=defaultdict(Counter)
    covered={}
    seen=set()
    for r in rows:
        gid,sid,player=pid(r.get("game_id")),pid(r.get("shotID")),pid(r.get("shooterPlayerId"))
        if not gid or not sid or not player:
            continue
        game=int(f"{year}{gid:06d}") if gid<1000000 else gid
        gd=dates.get(game)
        if not gd or gd>=day or number(r.get("isPlayoffGame"))!=0:
            continue
        # Include goals even where shotWasOnGoal is not flagged. Exclude shootouts.
        if number(r.get("goal"))!=1 and number(r.get("shotWasOnGoal"))!=1:
            continue
        period=number(r.get("period"))
        if period is not None and period>4:
            continue
        key=(game,sid)
        if key in seen:
            continue
        home,away,team=(canonical(r.get(k)) for k in ("homeTeamCode","awayTeamCode","teamCode"))
        ish=number(r.get("isHomeTeam"))
        if not home or not away or home==away or ish not in (0,1) or team!=(home if ish==1 else away):
            continue
        seen.add(key)
        opponent=away if ish==1 else home
        covered[game]=(gd,away,home)
        for t in (home,away):
            teamgames[t].setdefault(game,Counter())
        shotgames[game][(team,player)]+=1
        pkey=(team,player)
        pp[pkey]["total"]+=1
        hs,as_=number(r.get("homeSkatersOnIce")),number(r.get("awaySkatersOnIce"))
        if hs is not None and as_ is not None and 3<=hs<=6 and 3<=as_<=6:
            pp[pkey]["known"]+=1
            if ((hs,as_) if ish==1 else (as_,hs)) in ((5,4),(5,3),(4,3)) and number(r.get("shotOnEmptyNet"))==0:
                pp[pkey]["pp"]+=1
        # Empty-net SOG is counted in total SOG, but not normal rink-zone profile.
        if number(r.get("shotOnEmptyNet"))!=0:
            continue
        p=players[pkey]
        d=teamgames[opponent][game]
        p["total"]+=1
        d["total"]+=1
        x,y=number(r.get("xCordAdjusted")),number(r.get("yCordAdjusted"))
        z=zone(x,y)
        if z:
            p[z]+=1
            d[z]+=1
    if not covered:
        return {}
    expected=sum(1 for gd in dates.values() if gd<day)
    if expected and len(covered)/expected<.8:
        return {} # likely incomplete provider or schedule
    rates={}
    rate_samples={}
    for team,games in teamgames.items():
        good=[c for c in games.values() if c["total"] and sum(c[z] for z in ZONES)/c["total"]>=.9]
        if len(good)>=6:
            rates[team]={z:mean([c[z] for c in good]) for z in ZONES}
            rate_samples[team]=len(good)
    league={z:mean([r[z] for r in rates.values()]) for z in ZONES} if len(rates)>=24 else {}
    return dict(players=dict(players),pp=dict(pp),rates=rates,league=league,rate_samples=rate_samples,
                covered=covered,shotgames=dict(shotgames))


def load_zones(day, season):
    """One bounded provider ZIP, one paginated league schedule; compact cache belongs to scouting tab."""
    import requests
    import xg_v59 as xg
    from team_names import canonical_abbr
    year=xg.mp_year(season)
    if not year:
        return {}
    dates={}
    try:
        for start in range(0,2000,100):
            response=requests.get(xg.GAMES_URL,params={"cayenneExp":f"season={season} and gameType=2",
                "start":start,"limit":100},timeout=(5,15),headers=xg.UA)
            response.raise_for_status()
            payload=response.json()
            batch=payload.get("data",[])
            for g in batch:
                if pid(g.get("id")) and g.get("gameDate"):
                    dates[pid(g["id"])]=str(g["gameDate"])[:10]
            if len(batch)<100 or (number(payload.get("total")) is not None and len(dates)>=number(payload["total"])):
                break
        if not dates:
            return {}
        with requests.get(xg.SHOTS_URL.format(yr=year),timeout=(5,25),headers=xg.UA,stream=True) as response:
            response.raise_for_status()
            buf=io.BytesIO()
            for chunk in response.iter_content(256*1024):
                buf.write(chunk)
                if buf.tell()>48*1024*1024:
                    return {}
        with zipfile.ZipFile(buf) as archive:
            member=next(f for f in archive.infolist() if f.filename.endswith(".csv"))
            if member.file_size>440*1024*1024:
                return {}
            with archive.open(member) as f:
                reader=csv.DictReader(io.TextIOWrapper(f,encoding="utf-8-sig"))
                required={"game_id","shotID","shooterPlayerId","xCordAdjusted","yCordAdjusted",
                          "shotWasOnGoal","goal","isPlayoffGame","shotOnEmptyNet","isHomeTeam",
                          "homeTeamCode","awayTeamCode","teamCode"}
                if not required.issubset(reader.fieldnames or ()):
                    return {}
                return aggregate(reader,dates,day,year,canonical_abbr)
    except Exception:
        return {}


def player_zone(data, team, player, opponent):
    counts=data.get("players",{}).get((team,player),{})
    mapped=sum(counts.get(z,0) for z in ZONES)
    if mapped<(10 if data.get("fallback") else 20) or mapped/max(1,counts.get("total",0))<.9:
        return None
    rates=data.get("rates",{}).get(opponent, {})
    league=data.get("league",{})
    return dict(mapped=mapped, shares={z:counts.get(z,0)/mapped for z in ZONES},
                rates=rates, league=league, games=data.get("rate_samples",{}).get(opponent,0),
                league_n=data.get("league_n",len(data.get("rates",{}))),fallback=data.get("fallback",False))


def pp_share(data, team, player):
    p=data.get("pp",{}).get((team,player),{})
    n=p.get("total",0)
    if n<(10 if data.get("fallback") else 20) or p.get("known",0)!=n:
        return None
    return p.get("pp",0)/n


def shot_totals(data, before):
    totals=Counter()
    for game,counts in data.get("shotgames",{}).items():
        if data.get("covered",{}).get(game,("9999",))[0]<before:
            totals.update(counts)
    return totals


def posgroup(pos):
    return "D" if pos=="D" else "F" if pos in ("L","R","C","LW","RW","F") else None


def rank_group(rank, group):
    return 0 if rank==1 else 1 if rank==2 else 2 if group=="D" or rank<=6 else None


def comparable(data, opponent, group, boxes):
    """Opponent's last covered games: actual dressed skaters ranked BEFORE their game
    by cumulative season SOG on that team, separately for F/D. No outcome-based ranking.
    Only games whose boxscore and shot archive agree on both teams are included."""
    result=[[],[],[]]
    failed=0
    for game,box in boxes:
        try:
            gd,away,home=data["covered"][game]
            if opponent not in (away,home):
                continue
            attack=home if opponent==away else away
            side="homeTeam" if attack==home else "awayTeam"
            if box.get(side,{}).get("abbrev")!=attack:
                raise ValueError("mismatch")
            groups=box["playerByGameStats"][side]
            raw=groups["defense" if group=="D" else "forwards"]
            totals=shot_totals(data,gd)
            skaters=[]
            for r in raw:
                player=pid(r.get("playerId"))
                shots=number(r.get("sog"))
                minutes=toi(r.get("toi"))
                if not player or shots is None or shots<0 or not shots.is_integer() or minutes is None:
                    raise ValueError("invalid box")
                if minutes<=0:
                    continue
                name=r.get("name") or {}
                name=name.get("default") if isinstance(name,dict) else name
                skaters.append((player,str(name or player),int(shots),totals[(attack,player)]))
            skaters.sort(key=lambda r:(-r[3],r[0]))
            # Skip ties crossing a tier boundary rather than arbitrarily assigning a sample.
            if not skaters or not skaters[0][3]:
                continue
            for index,(_,name,shots,total) in enumerate(skaters,1):
                tier=rank_group(index,group)
                if tier is None or not total:
                    continue
                tied=[rank_group(j,group) for j,r in enumerate(skaters,1) if r[3]==total]
                if any(t!=tier for t in tied):
                    continue
                result[tier].append(dict(date=gd,opp=attack,name=name,shots=shots))
        except (ValueError,TypeError,KeyError):
            failed+=1
    return result,failed


def implied(price):
    p=number(price)
    if p is None or abs(p)<100:
        return None
    return 100/(100+p) if p>0 else -p/(100-p)


def best_prices(canon, player, team, away, home, unique, now=None):
    """Only exact identified Over SOG lines, fresh pregame quotes, newest per book."""
    from odds_scorers_v59 import norm_name
    now=now or datetime.now(timezone.utc)
    found={}
    if not unique:
        return {}
    for q in canon:
        if (q.get("market")!="Shots On Goal" or q.get("selection","").casefold()!="over"
            or q.get("state")!="pre" or q.get("away")!=away or q.get("home")!=home
            or q.get("team_code") not in ("",team) or norm_name(q.get("player",""))!=norm_name(player)):
            continue
        line, price=number(q.get("line")),number(q.get("price"))
        if line is None or not .5<=line<=9.5 or line%1!=.5 or implied(price) is None:
            continue
        try:
            stamp=datetime.fromisoformat(q["updated"].replace("Z","+00:00"))
            start=datetime.fromisoformat(q["start"].replace("Z","+00:00"))
            if stamp.tzinfo is None or start.tzinfo is None or not now<start or not now-timedelta(hours=2)<=stamp<=now:
                continue
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        book=q.get("book")
        if not book:
            continue
        key=(line,book)
        if key not in found or found[key][0]<stamp:
            found[key]=(stamp,int(price))
    result=defaultdict(dict)
    for (line,book),(_,price) in found.items():
        result[line][book]=price
    return dict(result)


def fmt(n, digits=1):
    return "N/A" if n is None else f"{n:.{digits}f}"


def esc(s):
    return escape(str(s or ""))


def bars(rows,line,limit=10):
    if not rows:
        return '<p class="sr-muted">No verified game sample.</p>'
    rows=list(reversed(rows[:limit]))
    peak=max(1,line,*[r["shots"] for r in rows])
    threshold=100*line/peak
    cells=[]
    for r in rows:
        shots=r["shots"]
        tag=esc(r.get("name") or r.get("opp"))
        cells.append(f'<div class="sr-barcell" title="{esc(r.get("date"))} · {tag} · {shots} SOG"><div class="sr-bararea"><i style="height:{max(2,100*shots/peak):.2f}%;background:{"#26c6ad" if shots>line else "#73849b"}"></i></div><b>{shots}</b><small>{tag}</small></div>')
    return f'<div class="sr-chart"><div class="sr-threshold" style="bottom:{33+threshold*.88:.2f}px"></div>{"".join(cells)}</div>'


def section(title,body):
    return f'<section class="sr-panel"><div class="sr-section-title" role="heading" aria-level="4">{title}</div>{body}</section>'


def rink(z):
    if not z:
        return '<p class="sr-muted">Shot map unavailable. Load detailed data; at least 20 season SOG or 10 recent NHL SOG, with 90% coordinate coverage, are required.</p>'
    share, rates, league=z["shares"],z["rates"],z["league"]
    tiles=[]
    for key in ("Left circle","Net front","Right circle","Slot","Left point","Middle point","Right point"):
        rate,avg=rates.get(key),league.get(key)
        mood="neutral" if rate is None or not avg or abs(rate/avg-1)<.05 else "good" if rate>avg else "bad"
        area=key.lower().replace(" ","_")
        tiles.append(f'<div class="sr-zone {mood} {area}"><small>{key}</small><b>{share[key]:.0%}</b><small>{fmt(rate)} / {fmt(avg)}</small></div>')
    most=max(ZONES,key=share.get)
    return (f'<p class="sr-muted">{z["mapped"]} mapped SOG · {"recent NHL games" if z.get("fallback") else "season to date"} · opponent / {"league sample" if z.get("fallback") else "league"} per game</p><div class="sr-rink">{"".join(tiles)}</div>'
            f'<p><b>{most}</b> · {share[most]:.1%} of mapped shots. Other locations: {share["Other"]:.1%}.</p>'
            f'<p class="sr-muted">Opponent sample: {z["games"]} games · reference: {z["league_n"]} teams. Teal: more allowed, red: fewer, gray: average or unavailable.</p>')


def report_html(p,rows,line,prices,z,tiers,rank,group,pp,opp_rate,league_rate,game_time,failed=0):
    m=metrics(rows,line,opp_rate,league_rate)
    chance=m["chance"]
    best=max(prices,key=lambda b:1/implied(prices[b])) if prices else None
    price=prices.get(best) if best else None
    be=implied(price)
    price_text=f"{price:+d}" if price is not None else "N/A"
    price_class="sr-plus" if chance is not None and be is not None and chance>be else "sr-minus" if chance is not None and be is not None and chance<be else ""
    kpis=f'<div class="sr-kpis"><div><small>Projected SOG</small><strong>{fmt(m["projection"])}</strong><small>baseline model</small></div><div><small>Over {line:g}</small><strong>{fmt(100*chance)+"%" if chance is not None else "N/A"}</strong><small>estimated chance</small></div><div><small>Best observed</small><strong class="{price_class}">{price_text}</strong><small>{esc(best) or "No fresh quote"}</small><small>{"Break-even "+fmt(100*be)+"%" if be is not None else ""}</small></div></div>'
    hit=f'<p><b>{m["hits"]}/{m["sample"]}</b> over {line:g} in prior games</p>' if m["sample"] else ""
    tiers_html='<p class="sr-muted">Comparable matchup sample unavailable. Load detailed data.</p>'
    if isinstance(tiers,dict):
        sample=tiers["samples"]
        n=len(sample)
        if n:
            tiers_html=(f'<p>{"Defensemen" if group=="D" else "Forwards"} vs {esc(p["opp"])} · {n} skater-game observations across {len(tiers["averages"])} prior games.</p>'
                f'<div class="sr-kpis"><div><small>Peer SOG/game</small><strong>{fmt(mean(sample))}</strong></div>'
                f'<div><small>Over {line:g}</small><strong>{sum(s>line for s in sample)}/{n}</strong></div></div>'
                '<p class="sr-muted">Per-game peer average (not individual results):</p>'+bars(tiers["averages"],line,7)
                +'<p class="sr-muted">Official NHL boxscores. Same-position sample includes zero-shot skaters.</p>')
        else:
            tiers_html='<p class="sr-muted">No verified same-position boxscore sample.</p>'
        archived=tiers.get("archived")
        if archived and any(archived):
            labels=("No. 1","No. 2","No. 3+" if group=="D" else "No. 3–6")
            tiles=[]
            for i,records in enumerate(archived):
                tiles.append(f'<div class="sr-tier {"active" if rank and rank_group(rank,group)==i else ""}"><small>{labels[i]}</small><b>{fmt(mean([x["shots"] for x in records]))}</b><small>SOG/game · n={len(records)}</small></div>')
            match=rank_group(rank,group) if rank else None
            tiers_html+=f'<p><b>Archived shooter ranks</b> · {tiers["archived_games"]} complete prior lineups.</p><div class="sr-kpis">{"".join(tiles)}</div><p class="sr-muted">Ranks use season SOG before each game. Current loaded-roster rank: {rank or "N/A"}.</p>'
            if match is not None and archived[match]:
                records=sorted(archived[match],key=lambda r:r["date"],reverse=True)
                tiers_html+=f'<p><b>{sum(x["shots"]>line for x in records)}/{len(records)}</b> matching-tier observations above {line:g}.</p>'+bars(records,line,7)
        else:
            tiers_html+='<p class="sr-muted">Complete pregame rank snapshots unavailable; no rank tiers are inferred.</p>'
    elif tiers:
        labels=("No. 1","No. 2","No. 3+" if group=="D" else "No. 3–6")
        tiles=[]
        for i,sample in enumerate(tiers):
            avg=mean([r["shots"] for r in sample])
            tiles.append(f'<div class="sr-tier {"active" if rank and rank_group(rank,group)==i else ""}"><small>{labels[i]}</small><b>{fmt(avg)}</b><small>SOG/game · n={len(sample)}</small></div>')
        tier=rank_group(rank,group) if rank else None
        sample=tiers[tier] if tier is not None else []
        ordered=sorted(sample,key=lambda r:r["date"],reverse=True)
        sample_text=(f'<p><b>{sum(r["shots"]>line for r in sample)}/{len(sample)}</b> comparable skaters went over {line:g}.</p>'+bars(ordered,line,7)) if sample else '<p class="sr-muted">No matching tier sample.</p>'
        tiers_html=f'<p>Ranked by cumulative pregame SOG among dressed skaters of the same position group. Loaded-roster rank: {rank or "N/A"}.</p><div class="sr-kpis">{"".join(tiles)}</div>{sample_text}<p class="sr-muted">Up to seven prior opponent games; ties across tiers excluded. {failed} boxscores unavailable or invalid.</p>'
    positive,negative=[],[]
    if m["gp"]:
        (positive if m["season"]>line else negative).append(f'Season average: {fmt(m["season"])} SOG ({m["gp"]} GP).')
    if m["trend"] is not None:
        (positive if m["trend"]>=0 else negative).append(f'Last five: {fmt(m["last5"])} SOG vs {fmt(m["earlier"])} previously.')
    if opp_rate is not None and league_rate is not None:
        (positive if opp_rate>=league_rate else negative).append(f'{esc(p["opp"])} allows {fmt(opp_rate)} mapped non-empty-net SOG/game vs {fmt(league_rate)} {"league reference sample" if p.get("fallback") else "league average"}.')
    loc=m["home"] if p["team"]==p["home"] else m["road"]
    n=m["home_n"] if p["team"]==p["home"] else m["road_n"]
    if loc is not None and m["season"] is not None and n>=3:
        (positive if loc>=m["season"] else negative).append(f'{"Home" if p["team"]==p["home"] else "Road"} average: {fmt(loc)} SOG in {n} games.')
    def case(lst):
        return ''.join(f'<p>• {s}</p>' for s in lst) or '<p class="sr-muted">No supported signal.</p>'
    def usage(label,a,b):
        width=min(100,a/max(a,b,1)*100) if a is not None and b is not None else 0
        return f'<div class="sr-usage"><span>{label}</span><i><em style="width:{width:.1f}%"></em></i><b>{fmt(a)}</b><small>{fmt(b)} szn</small></div>'
    trend=f'{m["trend"]:+.1f}%' if m["trend"] is not None else 'N/A'
    usage_html=usage("TOI last 3",m["toi3"],m["toi_season"])+usage("SOG last 3",m["shots3"],m["season"])+f'<p>Man-advantage shots (5v4, 5v3, 4v3): <b>{fmt(pp*100) + "%" if pp is not None else "N/A"}</b></p><p>Recent form: <b>{trend}</b> (last five vs earlier games).</p>'
    return (f'<article class="sr-card"><header><small>{esc(p["away"])} @ {esc(p["home"])} · {esc(game_time)}</small><div class="sr-name" role="heading" aria-level="3">{esc(p["name"])}</div><span>{esc(p["team"])} · {esc(p["position"])} · {m["gp"]} verified prior GP</span></header>'
            +section("Shot outlook",kpis+hit+bars(rows,line))
            +section("Ice profile",rink(z))
            +section("Opponent vs comparable shooters",tiers_html)
            +section('<span class="sr-plus">Supporting evidence</span>',case(positive))
            +section('<span class="sr-minus">Risk factors</span>',case(negative))
            +section("Usage and form",usage_html)+'</article>')


CSS = """<style>
.sr-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:15px;align-items:start}
.sr-card{min-width:0;background:var(--v5-glass,#111827);color:var(--v5-ink,#f1f5f9);border:1px solid var(--v5-line,#344154);border-radius:19px;padding:12px;font-size:13px;font-variant-numeric:tabular-nums;overflow:hidden}
.sr-card header{border-left:4px solid var(--v5-neon,#40bfff);padding:7px 12px 10px;margin-bottom:12px}
.sr-card .sr-name{font-size:23px!important;font-weight:750;letter-spacing:-.025em;margin:5px 0 4px!important;line-height:1.12;color:inherit!important;overflow-wrap:anywhere}
.sr-card small,.sr-muted,.sr-card header span{color:var(--v5-mut,#a6b6c7);font-size:11px;line-height:1.4}
.sr-panel{padding:12px;margin-bottom:10px;border:1px solid var(--v5-line,#344154);border-radius:13px;background:color-mix(in srgb,var(--v5-glass,#111827) 75%,transparent)}
.sr-panel:last-child{margin-bottom:0}.sr-card .sr-section-title{font-size:14px!important;font-weight:700;margin:0 0 10px!important;line-height:1.25;color:inherit!important}.sr-card p{font-size:12px!important;margin:8px 0!important;line-height:1.4}
.sr-kpis{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:5px;margin-bottom:10px;text-align:left}
.sr-kpis>div{min-height:82px;border-radius:8px;padding:7px 5px;border:1px solid var(--v5-line,#344154);min-width:0}
.sr-kpis small,.sr-zone small{display:block;overflow-wrap:anywhere}.sr-kpis strong{font-size:clamp(17px,1.5vw,22px)!important;display:block;line-height:1.25;white-space:nowrap!important;overflow-wrap:normal!important;word-break:normal!important}.sr-tier b{display:block;font-size:20px}.sr-tier.active{border-color:#26c6ad}
.sr-chart{display:flex;position:relative;gap:4px;height:122px;align-items:end;padding:0;isolation:isolate}
.sr-barcell{flex:1;min-width:0;height:100%;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;text-align:center}
.sr-bararea{height:88px;display:flex;align-items:end;width:100%}.sr-bararea i{display:block;border-radius:5px 5px 1px 1px;width:100%;opacity:.9}
.sr-barcell b{font-size:12px;line-height:16px}.sr-barcell small{width:100%;height:17px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:10px}
.sr-threshold{position:absolute;left:0;right:0;border-top:1px dashed #dfad58;z-index:2;pointer-events:none}
.sr-rink{display:grid;grid-template-columns:repeat(6,1fr);grid-template-areas:"lc lc nf nf rc rc" "lc lc sl sl rc rc" "lp lp mp mp rp rp";gap:4px;border:1px solid var(--v5-line,#344154);border-radius:28px 28px 4px 4px;padding:12px 5px 6px;border-bottom:3px solid #418ff0;overflow:hidden}
.sr-zone{display:flex;flex-direction:column;align-items:center;text-align:center;justify-content:center;min-height:48px;padding:6px 2px;border:1px solid #657488;border-radius:7px;background:rgba(112,128,145,.15)}.sr-zone b{font-size:18px}.sr-zone small{color:inherit;font-size:10px}
.sr-zone.good{background:rgba(21,157,139,.23);border-color:#269c90}.sr-zone.bad{background:rgba(220,86,110,.18);border-color:#b76175}
.sr-zone.left_circle{grid-area:lc}.sr-zone.net_front{grid-area:nf}.sr-zone.right_circle{grid-area:rc}.sr-zone.slot{grid-area:sl}.sr-zone.left_point{grid-area:lp}.sr-zone.middle_point{grid-area:mp}.sr-zone.right_point{grid-area:rp}
.sr-plus{color:#26c6ad}.sr-minus{color:#fa8499}.sr-usage{display:grid;grid-template-columns:76px 1fr auto auto;align-items:center;gap:5px;margin:8px 0}.sr-usage i{height:6px;background:rgba(115,132,155,.3);border-radius:5px}.sr-usage em{display:block;height:6px;background:var(--v5-neon,#40bfff);border-radius:5px}
@media(max-width:700px){.sr-grid{grid-template-columns:minmax(0,1fr)}.sr-card{padding:10px}.sr-kpis strong{font-size:21px!important}}
</style>"""


def official_game(payload, canonical):
    """Compact official NHL completed regular-season PBP; rotate to attacking end.
    Keep only confirmed SOG/goal events and never infer unknown rink direction."""
    if payload.get("gameState") not in ("OFF","FINAL") or number(payload.get("gameType"))!=2:
        return {}
    game=pid(payload.get("id"))
    gd=payload.get("gameDate")
    home,away=payload.get("homeTeam",{}),payload.get("awayTeam",{})
    h,a=canonical(home.get("abbrev")),canonical(away.get("abbrev"))
    if not game or not gd or not h or not a or h==a:
        return {}
    teams={pid(home.get("id")):h,pid(away.get("id")):a}
    if None in teams or len(teams)!=2:
        return {}
    players=defaultdict(Counter)
    pp=defaultdict(Counter)
    allowed={h:Counter(),a:Counter()}
    seen=set()
    for e in payload.get("plays",[]):
        kind=e.get("typeDescKey")
        if kind not in ("shot-on-goal","goal") or (e.get("periodDescriptor") or {}).get("periodType")=="SO":
            continue
        eid=pid(e.get("eventId"))
        if not eid or eid in seen:
            continue
        d=e.get("details") or {}
        team=teams.get(pid(d.get("eventOwnerTeamId")))
        shooter=pid(d.get("scoringPlayerId") if kind=="goal" else d.get("shootingPlayerId"))
        if not team or not shooter:
            continue
        seen.add(eid)
        opponent=a if team==h else h
        key=(team,shooter)
        t=pp[key]; t["total"]+=1
        situation=str(e.get("situationCode") or "")
        empty=None
        if len(situation)==4 and situation.isdigit() and situation[0] in "01" and situation[3] in "01":
            away_n,home_n=int(situation[1]),int(situation[2])
            if 3<=away_n<=6 and 3<=home_n<=6:
                empty=situation[0]=="0" if team==h else situation[3]=="0"
                t["known"]+=1
                if ((home_n,away_n) if team==h else (away_n,home_n)) in ((5,4),(5,3),(4,3)) and not empty:
                    t["pp"]+=1
        if empty is True:
            continue
        p=players[key]; count=allowed[opponent]
        p["total"]+=1;count["total"]+=1
        side=e.get("homeTeamDefendingSide")
        x,y=number(d.get("xCoord")),number(d.get("yCoord"))
        if side not in ("left","right") or x is None or y is None or empty is None:
            continue
        if (side=="right" and team==h) or (side=="left" and team==a):
            x,y=-x,-y
        z=zone(x,y)
        if z:
            p[z]+=1;count[z]+=1
    return dict(id=game,date=str(gd)[:10],away=a,home=h,players=dict(players),pp=dict(pp),allowed=allowed)


def official_summary(games, player_games, opponent_games, league_ids, day):
    """Separate bounded recent-game samples; never pass off a reference sample as season-wide."""
    safe={g["id"]:g for g in games if g and g["date"]<day}
    players=defaultdict(Counter)
    pp=defaultdict(Counter)
    for key,ids in player_games.items():
        for gid in ids:
            g=safe.get(gid)
            if g:
                players[key].update(g["players"].get(key,{}))
                pp[key].update(g["pp"].get(key,{}))
    def valid(c):
        return c and c.get("total",0)>0 and sum(c.get(z,0) for z in ZONES)/c["total"]>=.9
    rates={}; samples={}
    for team,ids in opponent_games.items():
        counts=[safe[gid]["allowed"].get(team) for gid in ids if gid in safe]
        counts=[c for c in counts if valid(c)]
        if len(counts)>=4:
            rates[team]={z:mean([c.get(z,0) for c in counts]) for z in ZONES}
            samples[team]=len(counts)
    ref=[(t,c) for gid in league_ids if gid in safe for t,c in safe[gid]["allowed"].items() if valid(c)]
    teams=len({t for t,_ in ref})
    league={z:mean([c.get(z,0) for _,c in ref]) for z in ZONES} if teams>=16 else {}
    return dict(players=dict(players),pp=dict(pp),rates=rates,rate_samples=samples,league=league,
                league_n=teams,reference_games=len({gid for gid in league_ids if gid in safe}),
                fallback=True,covered={gid:(g["date"],g["away"],g["home"]) for gid,g in safe.items()})


def position_peers(opponent, group, boxes, day):
    """Fallback sample: every dressed skater in the same position group, no fabricated rank."""
    samples=[]; averages=[]; failed=0
    for gid,box in boxes:
        try:
            gd=str(box.get("gameDate") or "")[:10]
            if not gd or gd>=day or box.get("gameState") not in ("OFF","FINAL"):
                raise ValueError()
            away=box["awayTeam"]["abbrev"];home=box["homeTeam"]["abbrev"]
            side="homeTeam" if opponent==away else "awayTeam" if opponent==home else None
            if side is None:
                raise ValueError()
            attack=home if side=="homeTeam" else away
            raw=box["playerByGameStats"][side]["defense" if group=="D" else "forwards"]
            clean=[]
            for r in raw:
                sog=number(r.get("sog")); minutes=toi(r.get("toi"))
                if sog is None or sog<0 or not sog.is_integer() or minutes is None:
                    raise ValueError()
                if minutes>0:
                    clean.append(int(sog))
            if clean:
                samples.extend(clean)
                averages.append(dict(date=gd,opp=attack,shots=round(mean(clean),1)))
        except (KeyError,ValueError,TypeError):
            failed+=1
    return dict(samples=samples,averages=sorted(averages,key=lambda r:r["date"],reverse=True),
                failed=failed)


def snapshot_tiers(opponent,group,boxes,day,loader):
    """Historical pre-slate rankings from the app's own strict-cutoff NHL snapshots.
    Rank only actually dressed, verified-stat skaters. Reject incomplete lineups."""
    tiers=[[],[],[]]
    games=0
    for gid,box in boxes:
        try:
            gd=str(box.get("gameDate") or "")[:10]
            if not gd or gd>=day or box.get("gameState") not in ("OFF","FINAL"):
                continue
            a,h=box["awayTeam"]["abbrev"],box["homeTeam"]["abbrev"]
            side="homeTeam" if opponent==a else "awayTeam" if opponent==h else None
            if not side:
                continue
            team=h if side=="homeTeam" else a
            snap=loader(gd) or {}
            if not any(pid(g.get("Game ID") or g.get("game_id"))==gid for g in snap.get("games",[])):
                continue
            prior={}
            for r in snap.get("rankings",[]):
                t=number(r.get("Season SOG"))
                p=pid(r.get("Player ID"))
                if r.get("Team")==team and p and r.get("Data status")=="Historical log available" and t is not None and t>=0:
                    prior[p]=t
            lineup=[]
            missing=0
            for r in box["playerByGameStats"][side]["defense" if group=="D" else "forwards"]:
                mins,sog,p=toi(r.get("toi")),number(r.get("sog")),pid(r.get("playerId"))
                if mins is None or sog is None or not p or sog<0 or not sog.is_integer():
                    raise ValueError()
                if mins<=0:
                    continue
                if p not in prior:
                    missing+=1
                    continue
                name=r.get("name") or {}
                name=name.get("default") if isinstance(name,dict) else name
                lineup.append((p,prior[p],int(sog),str(name or p)))
            if len(lineup)<(5 if group=="D" else 10) or missing>0:
                continue
            lineup.sort(key=lambda r:(-r[1],r[0]))
            games+=1
            for i,(_,score,sog,name) in enumerate(lineup,1):
                tier=rank_group(i,group)
                if tier is None or any(rank_group(j,group)!=tier for j,r in enumerate(lineup,1) if r[1]==score):
                    continue
                tiers[tier].append(dict(date=gd,opp=team,name=name,shots=sog))
        except (KeyError,ValueError,TypeError):
            continue
    return tiers,games
