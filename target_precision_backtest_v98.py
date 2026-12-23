"""Reproduce the retrospective V98 threshold benchmark, not the new combined rule."""
import json
from pathlib import Path
from collections import Counter
import null_adaptive_v90 as a
def strict_candidates(record, inputs):
    if (inputs.get("day")!=record["day"] or inputs.get("frozen_at")!=record["frozen_at"]
        or inputs.get("first_start")!=record["first_start"] or
        "ESPN out list at freeze time" not in str((record.get("parlay") or {}).get("note"))):
        return {}
    columns=inputs.get("columns",[])
    rows=[dict(zip(columns,c)) for c in inputs.get("candidates",[]) if isinstance(c,list)]
    counts=Counter(c.get("pid") for c in rows)
    return {c["pid"]:c for c in rows if c.get("pid") is not None and counts[c["pid"]]==1}


def study(records, inputs, start="2026-11-07", end="2026-12-21"):
    out={k:[0,0] for k in ("top10","top3","p35","p40")}
    days=0
    for r in records:
        s=a.verified(r)
        if not s or not start<=r["day"]<=end:continue
        c=strict_candidates(r,inputs.get(r["day"],{}))
        pool=sorted([row for row in s["rows"] if
            (x:=c.get(row[0],{})).get("team")==row[2] and x.get("p")==row[3]
            and x.get("phase")=="pregame" and str(x.get("game_id")) in r["games"]],
            key=lambda row:(row[4],row[0]))
        if len(pool)<3:continue
        days+=1
        for key, group in (("top10",pool[:10]),("top3",pool[:3]),
                          ("p35",[x for x in pool[:3] if x[3]>=.35]),
                          ("p40",[x for x in pool[:3] if x[3]>=.4])):
            out[key][0]+=sum(row[0] in s["scorers"] for row in group)
            out[key][1]+=len(group)
    return dict(slates=days, results=out)

if __name__=="__main__":
    records=a.load_records()
    inputs={p.stem:json.loads(p.read_text()) for p in (a.ROOT/"strict_card_inputs").glob("????-??-??.json")}
    print(json.dumps(study(records,inputs),indent=2))
