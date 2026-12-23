"""Point-in-time shot-zone research from MoneyPuck.com's published shot ZIP.

No picks, model changes, or private API. Current-day shots, unknown game
dates, empty-net attempts, duplicate shots and invalid IDs are excluded.
Use a single cached daily profile, not per-player downloads.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
import hashlib
import json
import math
import os
from team_names import canonical_abbr

SOURCE = "MoneyPuck.com"
ZONE_COLUMNS = ("shotID", "goalieIdForShot", "homeTeamCode", "awayTeamCode",
                "teamCode", "arenaAdjustedXCord", "arenaAdjustedYCord",
                "xCordAdjusted", "yCordAdjusted")
ZONES = ("slot", "inner_flank", "perimeter")
FEATURES = ("slot_attempt_share", "zone_team_allowance_ratio",
            "confirmed_goalie_zone_ga_minus_xg")
MIN_PLAYER_ATTEMPTS = 20
MIN_GOALIE_ZONE = 30
MIN_TEAM_GAMES = 6
MIN_COORD_COVERAGE = .90


def num(v):
    try:
        v = float(v)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError):
        return None


def idnum(v):
    n = num(v)
    return int(n) if n is not None and n > 0 and n.is_integer() else None


def zone(row):
    x,y = num(row.get("arenaAdjustedXCord")),num(row.get("arenaAdjustedYCord"))
    if x is None or y is None:
        x,y = num(row.get("xCordAdjusted")),num(row.get("yCordAdjusted"))
    if x is None or y is None or abs(x)>100 or abs(y)>43:
        return None
    x,y=abs(x),abs(y)
    if 69<=x<=89 and y<=15: return "slot"
    if 54<=x<=89 and y<=30: return "inner_flank"
    return "perimeter"


def aggregate(rows, game_dates, day, year):
    """Season-to-date, raw unblocked attempts; team rates per covered game.
    Goalie residual = goals minus expected goals per defended attempt,
    shrunk toward neutral. This is not a save percentage.
    """
    if not game_dates or not rows:
        return None
    # Track duplicate provider shot IDs within games, not across seasons.
    seen = Counter((idnum(r.get("game_id")),idnum(r.get("shotID"))) for r in rows)
    players=defaultdict(Counter); goalies=defaultdict(lambda:defaultdict(lambda:[0,0.,0.]))
    teams=defaultdict(lambda:defaultdict(Counter)); total=Counter(); valid=Counter()
    p_total=Counter(); g_total=Counter(); g_valid=Counter()
    for r in rows:
        gid,sid=idnum(r.get("game_id")),idnum(r.get("shotID"))
        if not gid or not sid or seen[(gid,sid)] != 1: continue
        full=int(f"{year}{gid:06d}") if gid<1_000_000 else gid
        gd=game_dates.get(full)
        if not gd or gd>=day or num(r.get("isPlayoffGame"))!=0 or num(r.get("shotOnEmptyNet"))!=0: continue
        home,away,shot_team=(canonical_abbr(r.get(k)) for k in ("homeTeamCode","awayTeamCode","teamCode"))
        ih=num(r.get("isHomeTeam"))
        if not isinstance(home,str) or not isinstance(away,str) or home==away or not home or not away or ih not in (0,1): continue
        shooter,defender=(home,away) if ih==1 else (away,home)
        if shot_team!=shooter: continue
        pid,goalie=idnum(r.get("shooterPlayerId")),idnum(r.get("goalieIdForShot"))
        z=zone(r); key=(defender,full);total[key]+=1
        if pid: p_total[(shooter,pid)]+=1
        if goalie: g_total[goalie]+=1
        if not z: continue
        valid[key]+=1; teams[defender][full][z]+=1
        if pid: players[(shooter,pid)][z]+=1
        xg,g=num(r.get("xGoal")),num(r.get("goal"))
        if goalie and xg is not None and 0<=xg<=1 and g in (0,1):
            a=goalies[goalie][z];a[0]+=1;a[1]+=xg;a[2]+=g;g_valid[goalie]+=1
    team_rates={}
    for team,games in teams.items():
        covered=[counts for gid,counts in games.items()
                 if valid[(team,gid)]/total[(team,gid)]>=MIN_COORD_COVERAGE]
        if len(covered)<MIN_TEAM_GAMES: continue
        team_rates[team]=[round(sum(g[z] for g in covered)/len(covered),5) for z in ZONES]
    league=[sum(v[i] for v in team_rates.values())/len(team_rates) for i in range(3)] if len(team_rates)>=16 else None
    if not players: return None
    return dict(players={f"{team}:{pid}":[v[z] for z in ZONES] for (team,pid),v in players.items()
                         if sum(v.values())>=MIN_PLAYER_ATTEMPTS and sum(v.values())/p_total[(team,pid)]>=MIN_COORD_COVERAGE},
                goalies={str(g):[[a[0],round(a[1],5),int(a[2])] for a in (zs.get(z,[0,0,0]) for z in ZONES)]
                         for g,zs in goalies.items() if g_valid[g]/g_total[g]>=MIN_COORD_COVERAGE},
                teams=team_rates,league=league,team_count=len(team_rates))


def lookup(profiles, pid, team, opp, goalie_id=None):
    """Weighted exposure to all three zones. No unconfirmed-goalie fallback."""
    team,opp=canonical_abbr(team),canonical_abbr(opp)
    p=profiles.get("players",{}).get(f"{team}:{pid}")
    if not p or sum(p)<MIN_PLAYER_ATTEMPTS: return {}
    shares=[n/sum(p) for n in p]
    out={"slot_attempt_share":round(shares[0],5)}
    rates=profiles.get("teams",{}).get(opp); baseline=profiles.get("league")
    if rates and baseline and all(x>0 for x in baseline):
        out["zone_team_allowance_ratio"]=round(sum(s*r/b for s,r,b in zip(shares,rates,baseline)),5)
    g=profiles.get("goalies",{}).get(str(goalie_id)) if goalie_id else None
    # Require coverage of >=80% of the player's historical shot mixture.
    if g and sum(s for s,v in zip(shares,g) if v[0]>=MIN_GOALIE_ZONE)>=.80:
        used=[(s,v) for s,v in zip(shares,g) if v[0]>=MIN_GOALIE_ZONE]
        out["confirmed_goalie_zone_ga_minus_xg"]=round(sum(s*(v[2]-v[1])/(v[0]+50) for s,v in used)/sum(s for s,v in used),5)
    return out


def digest(value):
    return hashlib.sha256(json.dumps({k:v for k,v in value.items() if k!="hash"},
                         sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def read_daily(path,day,now):
    try:
        p=json.loads(path.read_text())
        stamp=datetime.fromisoformat(p["captured_at"])
        if p["day"]==day and p["source"]==SOURCE and p["hash"]==digest(p) and stamp<=now:
            return p
    except (OSError,ValueError,KeyError,TypeError): pass
    return None


def prepare(day, season, root, first_start, *, allow_fetch=True, clock=None, getter=None):
    """Use existing PIT cache when available. Otherwise at most one bounded
    public shot ZIP + schedule request per slate, after normal predictions save.
    Write the attempt before network access; failures stay unavailable.
    """
    clock=clock or (lambda:datetime.now(timezone.utc))
    now=clock()
    if now>=first_start or first_start-now<timedelta(minutes=3): return None
    path=Path(root)/"adaptive_zones"/"latest.json"
    saved=read_daily(path,day,now)
    if saved is not None: return saved if saved.get("profiles") else None
    path.parent.mkdir(parents=True,exist_ok=True)
    def save(profiles):
        p=dict(day=day,source=SOURCE,captured_at=clock().isoformat(),profiles=profiles)
        p["hash"]=digest(p)
        raw=json.dumps(p,separators=(",",":"),allow_nan=False)
        if len(raw.encode())>=99000: return None
        tmp=path.with_suffix(".tmp");tmp.write_text(raw);os.replace(tmp,path)
        return p
    save(None)
    try:
        import xg_v59 as xg
        year=xg.mp_year(season)
        if not year: return None
        cache=xg._PIT_CACHE.get(season)
        if cache:
            rows,dates=cache
            if not rows or not all(k in rows[0] for k in ZONE_COLUMNS): return None
        elif allow_fetch:
            if getter is None:
                import requests
                def getter(url,params=None):
                    r=requests.get(url,params=params,timeout=(5,18),headers={"User-Agent":"Nulls Playbook research"})
                    r.raise_for_status()
                    return r
            dates=xg.fetch_game_dates(season,getter)
            if not dates: return None
            raw=getter(xg.SHOTS_URL.format(yr=year)).content
            rows=xg.read_shots(raw,tuple(dict.fromkeys((*xg.SHOT_COLUMNS,*ZONE_COLUMNS))))
        else:
            return None
        profiles=aggregate(rows,dates,day,year)
        if not profiles or clock()>=first_start: return None
        return save(profiles)
    except Exception:
        return None
