"""Prospective 70% precision target, research only; not promised player probability.
Requires archived, hash-bound model, injury, market, and opportunity evidence.
No production writes, network or credential access.
"""
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import math
import adaptive_features_v91 as f
import elite_three_v94 as e
import selective_confidence_v97 as v

VERSION = "v98.0"
ROOT = v.ROOT
TARGET = .70
MIN_SELECTIONS = 100
MIN_SLATES = 30
FIELDS = ("shots_l5", "season_shots_pg", "recent_ev_toi_min", "ev_toi_min",
          "opp_confirmed_goalie_sv")


def decide(base, values, market):
    """Fixed conservative hypothesis. No imputation or forced slots."""
    out = []
    for r in base:
        d = dict(zip(f.FEATURES, values.get(r[0], [])))
        z = [d.get(k) for k in FIELDS]
        m = market.get(r[0])
        if (r[3] >= .40 and m is not None and m >= .35 and m >= r[3] - .05
                and all(x is not None for x in z)
                and z[0] >= z[1] and z[2] >= z[3]):
            out.append(r)
    return out


def forecast(record, features, market, now):
    parent = v.forecast(record, features, market, now)
    if not parent:
        return None
    known = v.market_evidence(market, record, now)
    val = f.validated(features, record)
    selected = decide(parent["picks"]["elite3"], val, known)
    p = dict(version=VERSION, parent=parent, day=parent["day"],
             selected=selected)
    p["hash"] = e.digest(p)
    return p


def grade(saved, record, features, market):
    try:
        if saved["version"] != VERSION or saved["hash"] != e.digest(saved):
            return None
        p = saved["parent"]
        g = v.grade(p, record)
        if not g or saved["day"] != p["day"]:
            return None
        vals = f.validated(features, record)
        if not vals or p["feature_hash"] != features["hash"]:
            return None
        now = f.time(p["captured_at"])
        known = v.market_evidence(market, record, now) if p["market_hash"] else {}
        if p["market_hash"] and (not known or market["hash"] != p["market_hash"]):
            return None
        base = p["picks"]["elite3"]
        eligible = sorted([r[:5] for r in record["players"] if r[0] in vals],
                          key=lambda r:(r[4],r[0]))[:3]
        if base != eligible or saved["selected"] != decide(base, vals, known):
            return None
        scorers = {r[0] for r in record["results"]["scorers"]}
        n = len(saved["selected"])
        return dict(day=saved["day"], slots=n, hits=sum(r[0] in scorers for r in saved["selected"]),
                    matched_hits=sum(r[0] in scorers for r in base[:n]),
                    baseline_hits=g["rules"]["elite3"]["hits"], baseline_slots=len(base))
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        return None


def lower_bound(hits, n):
    if not n:
        return None
    p = hits/n
    z = 1.96
    return (p+z*z/(2*n)-z*math.sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n)


def summarize(days):
    n=sum(d["slots"] for d in days); h=sum(d["hits"] for d in days)
    active=sum(d["slots"]>0 for d in days)
    lo=lower_bound(h,n)
    return dict(version=VERSION, settled_slates=len(days), active_slates=active,
                no_selection=len(days)-active, slots=n, hits=h,
                matched_hits=sum(d["matched_hits"] for d in days),
                baseline_hits=sum(d["baseline_hits"] for d in days),
                baseline_slots=sum(d["baseline_slots"] for d in days),
                lower_95=lo, target=TARGET,
                target_evidence=bool(n>=MIN_SELECTIONS and active>=MIN_SLATES and lo is not None and lo>=TARGET),
                note="Wilson interval is descriptive; correlated games may widen uncertainty. Never auto-promotes. No confirmed skater lineup or participation data.")


def update(root=ROOT, now=None):
    root=Path(root); now=now or datetime.now(timezone.utc)
    day=now.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    path=root/"target_precision"/(day+".json")
    record=e.load(root/"accuracy"/(day+".json"))
    features=e.load(root/"adaptive_inputs"/(day+".json"))
    market=e.load(root/"market_convergence"/(day+".json"))
    if record and features:
        current=forecast(record,features,market,now)
        prior=e.load(path)
        if current and (not prior or any(current["parent"].get(k)!=prior.get("parent",{}).get(k)
                                          for k in ("model_hash","feature_hash","market_hash"))):
            e.write(path,current)
    results=[]
    for p in sorted((root/"target_precision").glob("????-??-??.json"))[-60:]:
        saved=e.load(p); r=e.load(root/"accuracy"/p.name); feat=e.load(root/"adaptive_inputs"/p.name)
        m=e.load(root/"market_convergence"/p.name)
        if saved and r and feat:
            g=grade(saved,r,feat,m)
            if g:results.append(g)
    report=summarize(results)
    e.write(root/"target_precision"/"summary.json",report)
    return report

if __name__=="__main__":
    print(update())
