"""Transparent display-only screening rules for existing Playbook tabs.

No model training, probability changes, extra feed requests, or paper-log writes.
The thresholds are heuristic research gates, not backtested performance claims.
"""
from datetime import datetime, timezone
from html import escape
import math

SLATE_RULE = ("Pregame · model goal chance ≥30% · last-five SOG/game ≥2.0 · "
              "positive model EV at 2+ observed books · unique roster match.")
ZERO_RULE = ("Pregame · at least 10 prior games with zero season goals · model goal chance ≥10% · "
             "last-five SOG/game ≥1.5 · last-ten ≥1.25 · last-five at least 0.25 above season average.")
LIVE_RULE = ("Verified live game · no goal in this game · at least 3 SOG · "
             "at least 1 slot attempt · positive existing next-goal estimate.")
SCOUT_RULE = ("Pregame · ≥10 prior games · projected SOG, last-five and last-ten averages each ≥2.5 · "
              "≥20 mapped shots · ≥80% zone-share coverage · opponent zone-exposure ratio ≥1.05.")


def num(v):
    if isinstance(v,bool):
        return None
    try:
        n=float(v)
        return n if math.isfinite(n) else None
    except (ValueError,TypeError,OverflowError):
        return None


def between(v,lo,hi):
    n=num(v)
    return n is not None and lo<=n<=hi


def at_least(v,threshold):
    n=num(v)
    return n is not None and n>=threshold


def price_text(v):
    n=num(v)
    if n is None or abs(n)<100:
        return "N/A"
    return f"{n:+.0f}"


def pct(v,digits=1):
    n=num(v)
    return f"{n:.{digits}f}%" if n is not None else "N/A"


def dec(v,digits=1):
    n=num(v)
    return f"{n:.{digits}f}" if n is not None else "N/A"


def before_start(value,now=None):
    now=now or datetime.now(timezone.utc)
    try:
        t=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return t.tzinfo is not None and t>now
    except (ValueError,TypeError):
        return False


def model_positive_books(r):
    p=num(r.get("Model %"))
    if not between(p,0,100):
        return 0
    good=0
    for key,value in r.items():
        if not str(key).startswith("Book: "):
            continue
        odds=num(value)
        if odds is None or abs(odds)<100:
            continue
        implied=10000/(odds+100) if odds>0 else 100*abs(odds)/(abs(odds)+100)
        if p>implied+1e-9:
            good+=1
    return good


def slate_signal(rows,now=None):
    """Highest goal probability among qualified rows, EV only a price gate."""
    qualified=[]
    for r in rows or ():
        if (r.get("State")!="pre" or not before_start(r.get("Start (UTC)"),now)
            or not r.get("Player ID") or r.get("Identity")!="Unique roster name (unverified provider ID)"
            or not between(r.get("Model %"),30,100) or not at_least(r.get("L5 SOG/game"),2)
            or not at_least(r.get("Books"),2) or model_positive_books(r)<2 or not at_least(r.get("Model EV %"),.000001)
            or price_text(r.get("Best odds"))=="N/A" or not between(r.get("Break-even %"),0,100)):
            continue
        qualified.append(r)
    if not qualified:
        return None
    q=sorted(qualified,key=lambda r:(-num(r["Model %"]),-num(r["L5 SOG/game"]),-num(r["Model EV %"]),str(r["Player"])))[0]
    return dict(name=q["Player"],game=q["Game"],metrics=[("Goal model",pct(q["Model %"])),
        ("Last 5 SOG/G",dec(q["L5 SOG/game"])),("Model EV",pct(q["Model EV %"])),
        ("Best observed",price_text(q["Best odds"])),("Break-even",pct(q["Break-even %"])),
        ("Positive EV books",f"{model_positive_books(q)}/{dec(q['Books'],0)}")],count=len(qualified),
        summary="Highest model goal estimate among qualifiers; model-price support is required at two or more observed books.")


def zero_signal(rows,now=None):
    """Only a pregame season-zero breakout screen; never claim a player is due."""
    candidates=[]
    for r in rows or ():
        gp,season,l5,l10,p=(num(r.get(k)) for k in ("GP","SOG/G","L5 SOG/G","L10 SOG/G","Goal prob %"))
        if (None in (gp,season,l5,l10,p) or r.get("Scored on slate") or num(r.get("Goals before slate"))!=0
            or str(r.get("Game status") or "").upper() not in ("FUT","PRE","PREGAME","SCHEDULED")
            or not before_start(r.get("Start (UTC)"),now) or gp<10 or season<0 or l5<1.5 or l10<1.25
            or l5-season<.25-1e-9 or not 10<=p<=100):
            continue
        candidates.append((r,l5-season))
    if not candidates:
        return None
    q,delta=sorted(candidates,key=lambda pair:(-num(pair[0]["Goal prob %"]),-pair[1],-num(pair[0]["L5 SOG/G"]),str(pair[0]["Skater"])))[0]
    return dict(name=q["Skater"],game=q["Game"],metrics=[("Goal model",pct(q["Goal prob %"])),
        ("Zero-goal GP",dec(q["GP"],0)),("Last 5 SOG/G",dec(q["L5 SOG/G"])),
        ("Last 10 SOG/G",dec(q["L10 SOG/G"])),("Season SOG/G",dec(q["SOG/G"])),
        ("Volume change",f"+{delta:.2f}")],count=len(candidates),
        summary="Highest goal-model estimate among verified season-zero skaters with rising shot volume. A drought itself is not evidence.")


def live_signal(rows):
    """Live next-goal probabilities measure the next goal, not an anytime goal."""
    q=[r for r in rows or () if at_least(r.get("SOG"),3) and at_least(r.get("HD (slot)"),1)
        and between(r.get("Next goal %"),.000001,100)]
    if not q:
        return None
    r=sorted(q,key=lambda r:(-num(r["Next goal %"]),-num(r["SOG"]),-num(r["HD (slot)"]),str(r["Skater"])))[0]
    return dict(name=r["Skater"],game=r["Game"],metrics=[("Next goal model",pct(r["Next goal %"],2)),
        ("SOG this game",dec(r["SOG"],0)),("Slot attempts",dec(r["HD (slot)"],0)),
        ("Unblocked attempts",dec(r.get("iFF"),0)),("Heuristic xG",dec(r.get("xG (heuristic)"),2))],
        count=len(q),summary="Highest existing next-goal estimate among live skaters meeting shot-volume and slot-attempt gates.")


def zone_fit(z):
    """Player-share weighted opponent/league zone exposure, excluding Other.
    This is a shot-opportunity ratio, not goal conversion or probability."""
    if not z or not at_least(z.get("mapped"),20) or not at_least(z.get("games"),4) or not at_least(z.get("league_n"),16):
        return None
    covered,total=0.,0.
    for key,share in (z.get("shares") or {}).items():
        s=num(share)
        rate=num((z.get("rates") or {}).get(key))
        baseline=num((z.get("league") or {}).get(key))
        if key=="Other" or s is None or s<0 or rate is None or rate<0 or baseline is None or baseline<=0:
            continue
        covered+=s
        total+=s*rate/baseline
    if covered<.8-1e-9 or covered>1.00001:
        return None
    return total/covered


def scouting_signal(rows,now=None):
    """Comparable absolute shot volume, not each player's different prop line."""
    volume=[]
    for r in rows or ():
        m=r.get("metrics") or {}
        if (not before_start(r.get("start"),now) or not at_least(m.get("gp"),10)
            or not all(at_least(m.get(k),2.5) for k in ("projection","last5","last10"))):
            continue
        z=r.get("zones")
        fit=zone_fit(z)
        volume.append((r,m,fit,z))
    if not volume:
        return None
    qualified=[x for x in volume if x[2] is not None and x[2]>=1.05-1e-9]
    # Do not force a green signal if matchup coverage or fit is insufficient.
    pool=qualified or volume
    r,m,fit,z=sorted(pool,key=lambda x:(-num(x[1]["projection"]),-(x[2] or 0),-num(x[1]["last5"]),str(x[0]["name"])))[0]
    full=bool(qualified)
    fit_text=f"{fit:.2f}×" if fit is not None else "N/A"
    notes=("Highest projected SOG among fully qualified compared skaters. Exposure ratio >1 means more shots allowed "
           "in the player's mapped shooting areas." if full else
           "Volume watch only. No compared skater passed the verified zone-exposure gate; enable detailed analysis or inspect the matchup.")
    return dict(name=r["name"],game=r["game"],metrics=[("Projected SOG",dec(m["projection"])),
        ("Last 5 SOG/G",dec(m["last5"])),("Last 10 SOG/G",dec(m["last10"])),
        ("Zone exposure",fit_text),("Mapped SOG",dec(z.get("mapped") if z else None,0)),
        ("Reference",("Recent NHL" if z.get("fallback") else "Season") if z else "N/A")],
        count=len(qualified),summary=notes,watch=not full)


CSS="""<style>
.psig{margin:8px 0 14px;padding:16px;border:1px solid var(--v5-line,#39465a);border-left:4px solid var(--v5-neon,#36bceb);border-radius:14px;background:var(--v5-glass,#111827);color:var(--v5-ink,#fafafa)}
.psig.pass{border-left-color:#27c5a7}.psig.watch{border-left-color:#d9a34e}
.psig .psig-label{font:700 12px/1.4 var(--font,Arial);color:var(--v5-muted,var(--v5-mut,#a8b5c7));letter-spacing:.045em;text-transform:uppercase}
.psig .psig-name{font-size:23px!important;font-weight:750;line-height:1.2;margin:6px 0 2px;overflow-wrap:anywhere}
.psig .psig-context,.psig .psig-rule{color:var(--v5-mut,#a8b5c7);font-size:12px;line-height:1.45;margin:6px 0}
.psig .psig-note{font-size:13px;line-height:1.45;margin-top:8px}
.psig .psig-metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(100px,1fr));gap:7px;margin:12px 0}
.psig .psig-metric{padding:9px;border:1px solid var(--v5-line,#39465a);border-radius:9px;min-width:0}
.psig .psig-metric small{display:block;font-size:11px;color:var(--v5-mut,#a8b5c7);overflow-wrap:anywhere}
.psig .psig-metric b{display:block;font-size:20px;font-variant-numeric:tabular-nums;line-height:1.25;white-space:nowrap}
.psig .psig-status{font-size:13px;font-weight:650;color:#27c5a7}.psig.watch .psig-status{color:#d9a34e}
@media(max-width:640px){.psig{padding:12px}.psig .psig-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.psig .psig-name{font-size:21px!important}}
</style>"""


def card_html(title,signal,rule,scope,available=True):
    safe=lambda s:escape(str(s or ""))
    if not available:
        signal=None
    if not signal:
        msg="Current injury coverage is unverified; no player is promoted." if not available else "No qualifying signal in this selection."
        return (CSS+f'<div class="psig watch"><div class="psig-label">{safe(title)}</div><div class="psig-name">{safe(msg)}</div>'
            f'<div class="psig-context">{safe(scope)}</div><div class="psig-rule">{safe(rule)}</div>'
            '<div class="psig-rule">Fixed research screen; not a validated prediction or guaranteed outcome.</div></div>')
    status="Volume watch · matchup not qualified" if signal.get("watch") else f"Qualified screen · {signal['count']} match(es)"
    tiles="".join(f'<div class="psig-metric"><small>{safe(label)}</small><b>{safe(value)}</b></div>' for label,value in signal["metrics"])
    return (CSS+f'<div class="psig {"watch" if signal.get("watch") else "pass"}"><div class="psig-label">{safe(title)}</div>'
            f'<div class="psig-name">{safe(signal["name"])}</div><div class="psig-context">{safe(signal["game"])} · {safe(scope)}</div>'
            f'<div class="psig-status">{safe(status)}</div><div class="psig-metrics">{tiles}</div>'
            f'<div class="psig-note">{safe(signal["summary"])}</div><div class="psig-rule">{safe(rule)}</div>'
            '<div class="psig-rule">Fixed research screen; not a validated prediction or guaranteed outcome.</div></div>')


def render(st,title,signal,rule,scope,available=True):
    st.markdown(card_html(title,signal,rule,scope,available),unsafe_allow_html=True)
