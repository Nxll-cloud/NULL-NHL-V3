"""Research-only pregame feature evidence and per-feature walk-forward tests.

Capture the exact inputs already fetched by the production accuracy freeze.
No additional network calls, no backfilled feature values, no production scores.
"""
from collections import defaultdict, Counter
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import math
import os

LEGACY_FEATURES = (
    "shots_l5", "shots_l10", "season_shots_pg", "recent_goals_pg",
    "ixg_pg", "ixg_per_shot", "ev_toi_min", "recent_ev_toi_min",
    "pp_toi_pg_min", "pp_shots_pg", "projected_pp_unit",
    "opp_confirmed_goalie_sv", "opp_shots_allowed_l10",
    "opp_goals_allowed_l10",
)
from zone_profiles_v92 import FEATURES as ZONE_FEATURES
FEATURES = LEGACY_FEATURES + ZONE_FEATURES
SCHEMA = 2


def digest(value):
    body = {k: v for k, v in value.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def time(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return stamp if stamp.utcoffset() is not None else None
    except (ValueError, TypeError):
        return None


def numeric(value, low=0, high=100000):
    if type(value) not in (int, float) or not math.isfinite(value):
        return None
    return round(float(value), 5) if low <= value <= high else None


def ratio(n, d, high=100):
    n, d = numeric(n), numeric(d)
    return numeric(n/d, high=high) if n is not None and d else None


def capture(snapshot, entry, context, injured, root, *, now=None,
            pp_lookup=None, goalie_lookup=None, zone_lookup=None, zone_source=None):
    """Fail closed if injury feed is missing or the actual capture is late.

    pp_lookup and goalie_lookup consume already-loaded local evidence. The
    archived population is not equivalent to confirmed participants.
    """
    from null_adaptive_v90 import digest as model_digest
    now = now or datetime.now(timezone.utc)
    start, frozen, obs = map(time, (entry.get("first_start"),
                                  entry.get("frozen_at"), snapshot.get("updated_at")))
    if not (start and frozen and obs and obs <= now and frozen <= now < start):
        return None
    if (entry.get("source") != "workflow" or entry.get("final") or
            entry.get("day") != snapshot.get("day") or
            entry.get("snapshot_at") != snapshot.get("updated_at") or
            model_digest(entry) != entry.get("content_hash") or
            not getattr(injured, "verified", False)):
        return None
    if zone_source:
        zs_at = time(zone_source.get("captured_at"))
        if (zone_source.get("source") != "MoneyPuck.com" or not zs_at or not zs_at <= now < start
                or zone_source.get("cutoff") != entry["day"] or not zone_source.get("profile_hash")):
            zone_lookup = zone_source = None
    else:
        zone_lookup = None
    rankings = {}
    counts = Counter(r.get("Player ID") for r in snapshot.get("rankings", []))
    for r in snapshot.get("rankings", []):
        pid = r.get("Player ID")
        if type(pid) is int and counts[pid] == 1:
            rankings[pid] = r
    games = defaultdict(list)
    for game in snapshot.get("games", []):
        for team in (game.get("Home"), game.get("Away")):
            games[team].append(game)
    xg = context.get("xg") or {}
    xg_at = time(xg.get("as_of"))
    xg_ok = bool(xg_at and xg_at < start and xg_at <= now and not xg.get("error"))
    rows, excluded = [], []
    for pid, name, team, *_ in entry.get("players", []):
        if injured.is_injured(name, team):
            excluded.append(pid)
            continue
        r = rankings.get(pid)
        if not r or r.get("Team") != team or len(games[team]) != 1:
            continue
        game = games[team][0]
        gid = str(game.get("Game ID"))
        if gid not in set(map(str, entry.get("games", []))):
            continue
        opp = game["Home"] if team == game["Away"] else game["Away"]
        sk = (context.get("skaters") or {}).get(pid) or {}
        x = ((xg.get("players") or {}).get(pid) or {}).get("all") if xg_ok else None
        # All-situations xG from its own source, normalized by observed prior GP.
        gp = sk.get("gp")
        vals = {
            "shots_l5": numeric(r.get("Shots/G L5"), high=25),
            "shots_l10": numeric(r.get("Shots/G L10"), high=25),
            "season_shots_pg": numeric(r.get("Season SOG/G"), high=25),
            "recent_goals_pg": numeric(r.get("Goals/G L5"), high=10),
            "ixg_pg": ratio(x[0], gp, 10) if x and len(x) >= 2 else None,
            "ixg_per_shot": ratio(x[0], x[1], 5) if x and len(x) >= 2 else None,
            "ev_toi_min": ratio(sk.get("ev_toi_pg"), 60, 60),
            "recent_ev_toi_min": ratio(sk.get("recent_ev_toi_pg"), 60, 60)
                if numeric(sk.get("recent_gp")) else None,
            "pp_toi_pg_min": ratio(sk.get("pp_toi_min"), sk.get("pp_gp"), 60) if sk.get("pp_toi_min") else None,
            "pp_shots_pg": ratio(sk.get("pp_shots"), sk.get("pp_gp"), 25) if sk.get("pp_shots") else None,
            "opp_shots_allowed_l10": numeric(r.get("Opp SA/G L10"), high=100)
                if r.get("Adjustment status") == "Applied" and r.get("Opp defense verified GP") == 10 else None,
            "opp_goals_allowed_l10": numeric(r.get("Opp GA/G L10"), high=30)
                if r.get("Adjustment status") == "Applied" and r.get("Opp defense verified GP") == 10 else None,
        }
        pp = pp_lookup(game, team, pid) if pp_lookup else None
        if pp and pp[0] in (1, 2) and pp[1] < start and pp[1] <= now and pp[2]:
            vals["projected_pp_unit"] = pp[0]
        g = goalie_lookup({"pid": pid, "team": team, "opp": opp, "game_id": gid}) if goalie_lookup else None
        stamp = time(g.get("fetched_at")) if g else None
        if (g and g.get("status") == "confirmed" and stamp and stamp < start and
                stamp <= now and g.get("source") and numeric(g.get("sa")) and
                numeric(g.get("gp"))):
            vals["opp_confirmed_goalie_sv"] = numeric(g.get("sv"), high=1)
        if zone_lookup:
            # A goalie profile is used only if the same confirmed, timestamped evidence passed above.
            goalie_id = g.get("goalie_id") if "opp_confirmed_goalie_sv" in vals and vals["opp_confirmed_goalie_sv"] is not None else None
            zs = zone_lookup(pid, team, opp, goalie_id)
            vals.update({k: numeric(v, low=-1 if k == "confirmed_goalie_zone_ga_minus_xg" else 0)
                         for k,v in zs.items() if k in ZONE_FEATURES and (k != "confirmed_goalie_zone_ga_minus_xg" or goalie_id)})
        rows.append([pid, *[vals.get(k) for k in FEATURES]])
    payload = dict(schema=SCHEMA, day=entry["day"], model_hash=entry["content_hash"],
                   captured_at=now.isoformat(), frozen_at=entry["frozen_at"],
                   first_start=entry["first_start"], injury_verified=True,
                   excluded_injured=sorted(excluded), columns=list(FEATURES), rows=rows,
                   xg_as_of=xg.get("as_of") if xg_ok else None,
                   xg_source=xg.get("source") if xg_ok else None,
                   zone_source=zone_source,
                   unavailable=([] if zone_source else ["shooting_zone_matchup"])+["market_consensus", "confirmed_skater_lineup"])
    payload["hash"] = digest(payload)
    path = Path(root)/"adaptive_inputs"/(entry["day"]+".json")
    data = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    if len(data.encode()) >= 99000:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(data)
    os.replace(tmp, path)
    return payload


def validated(payload, record):
    try:
        when, freeze, start = (time(payload[k]) for k in
                               ("captured_at", "frozen_at", "first_start"))
        if (payload["schema"] not in (1,SCHEMA) or payload["hash"] != digest(payload)
                or payload["day"] != record["day"] or payload["model_hash"] != record["content_hash"]
                or payload["frozen_at"] != record["frozen_at"]
                or payload["first_start"] != record["first_start"]
                or not (when and freeze and start and freeze <= when < start)
                or payload["injury_verified"] is not True or payload["columns"] != list(LEGACY_FEATURES if payload["schema"]==1 else FEATURES)):
            return {}
        known = {r[0] for r in record["players"]} - set(payload["excluded_injured"])
        rows = payload["rows"]
        if len({r[0] for r in rows}) != len(rows) or any(
                len(r) != len(payload["columns"])+1 or r[0] not in known for r in rows):
            return {}
        return {r[0]: [numeric(v, low=-1 if k=="confirmed_goalie_zone_ga_minus_xg" else 0)
                         for k,v in zip(payload["columns"],r[1:])] +
                        [None]*(len(FEATURES)-len(payload["columns"])) for r in rows}
    except (KeyError, TypeError, ValueError, IndexError):
        return {}


def load_inputs(root):
    out = {}
    for p in (Path(root)/"adaptive_inputs").glob("????-??-??.json"):
        try:
            out[p.stem] = json.loads(p.read_text())
        except (OSError, ValueError):
            pass
    return out


def band(p):
    return min(3, int(p*10))


def fit_bands(rows):
    # Shrunk mean residual per fixed band; no holdout tuning.
    sums = defaultdict(lambda: [0., 0])
    for _, p, _, y, _ in rows:
        sums[band(p)][0] += y-p
        sums[band(p)][1] += 1
    return {k: a/(n+100) for k, (a,n) in sums.items()}


def calibrate(p, offsets):
    return min(.9999, max(.0001, p+offsets.get(band(p), 0.)))


def feature_study(slates, records, payloads, metrics, summarize, history_for):
    """Each feature independently tested on identical complete-case players.
    Buckets determined by prior training only; no automatic weight promotion.
    """
    archives = {r.get("day"): r for r in records}
    datasets = {}
    for s in slates:
        day = s["day"].isoformat()
        data = validated(payloads.get(day, {}), archives[day])
        datasets[s["day"]] = [(r[0], r[3], r[4], int(r[0] in s["scorers"]), data[r[0]])
                               for r in s["rows"] if r[0] in data]
    output = {}
    for idx, name in enumerate(FEATURES):
        nights = []
        coverage = sum(r[4][idx] is not None for d in datasets.values() for r in d)
        for s in slates[-21:]:
            train_slates = [[r for r in datasets[t["day"]] if r[4][idx] is not None]
                            for t in history_for(slates, s)]
            train = [r for d in train_slates for r in d]
            test = [r for r in datasets[s["day"]] if r[4][idx] is not None]
            if sum(bool(d) for d in train_slates) < 14 or len(train) < 500 or len(test) < 10:
                continue
            vals = sorted(r[4][idx] for r in train)
            lo, hi = vals[len(vals)//3], vals[2*len(vals)//3]
            group = lambda v: int(v > lo)+int(v > hi)
            baseline = fit_bands(train)
            residual = defaultdict(lambda: [0., 0])
            for _, p, _, y, x in train:
                k = (band(p), group(x[idx]))
                residual[k][0] += y-calibrate(p, baseline)
                residual[k][1] += 1
            ps = [calibrate(r[1], baseline) for r in test]
            qs = [min(.9999, max(.0001,p+residual[(band(r[1]),group(r[4][idx]))][0]/
                   (100+residual[(band(r[1]),group(r[4][idx]))][1]))) for p,r in zip(ps,test)]
            nights.append({"base":metrics(test,ps), "feature":metrics(test,qs)})
        output[name] = dict(covered_rows=coverage, test_slates=len(nights),
                            baseline=summarize(nights,"base"), candidate=summarize(nights,"feature"))
    return output
