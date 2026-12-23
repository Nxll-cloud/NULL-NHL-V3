"""Read-only display. No simulated 70% probabilities."""
from pathlib import Path
import elite_three_v94 as e
import target_precision_v98 as v

def render(st,day,injured,root=v.ROOT):
    st.caption("Goal: 70% of selected players score. Research target, not a guaranteed or calibrated player probability.")
    st.markdown("**Historical benchmark · Nov 7–Dec 21, 2026 · 43 matched slates**")
    st.dataframe([dict(Method=k,Scorers=h,Selections=n,Precision=f"{h/n:.1%}") for k,h,n in [
        ("Original Top 10",151,430),("Original Top 3",59,129),
        ("Top 3, model ≥35%",40,76),("Top 3, model ≥40%",23,39)]],
        hide_index=True,use_container_width=True)
    st.caption("Exploratory historical results, not validation of the new rule. Actual participation not independently verified.")
    st.markdown("**Opportunity + market confirmation (experimental)**")
    st.caption("Top 3 only; model ≥40%, fresh multi-book market estimate ≥35% and within 5 percentage points below model, recent shots and even-strength time at least season averages, confirmed opposing goalie evidence. Missing data means no qualification. Skater lineups are not confirmed.")
    root=Path(root); p=e.load(root/"target_precision"/(day+".json"))
    if p and p.get("version")==v.VERSION and p.get("day")==day and p.get("hash")==e.digest(p) and getattr(injured,"verified",False):
        rows=[dict(Player=r[1],Team=r[2],**{"Original model":f"{r[3]:.1%}"})
              for r in p["selected"] if not injured.is_injured(r[1],r[2])]
        st.caption("Frozen pregame: "+p["parent"]["captured_at"])
        if rows:st.dataframe(rows,hide_index=True,use_container_width=True)
        else:st.caption("No qualified selections. No forced replacements.")
    else:st.caption("Waiting for verified pregame evidence.")
    s=e.load(root/"target_precision"/"summary.json")
    st.markdown("**Prospective 70% target tracking (latest 60 forecast files)**")
    if s and s.get("version")==v.VERSION:
        n=s["slots"]; b=s["baseline_slots"]
        st.dataframe([dict(Method=k,Scorers=h,Selections=t,Precision=f"{h/t:.1%}" if t else "Unavailable") for k,h,t in [
            ("Experimental",s["hits"],n),("Same-count original",s["matched_hits"],n),
            ("Full original Top 3",s["baseline_hits"],b)]], hide_index=True,use_container_width=True)
        st.caption(f"{s['active_slates']} active settled slates · {s['no_selection']} no-selection slates")
        if n:st.caption(f"Descriptive 95% Wilson lower bound: {s['lower_95']:.1%}")
        st.caption("Evidence threshold met; independent review still required." if s["target_evidence"] else "70% target not demonstrated.")
    else:st.caption("No settled prospective comparison yet.")
    st.caption("Review requires at least 100 settled selections across 30 active slates and a descriptive 95% lower bound of at least 70%. Even then, independent validation is required; no automatic promotion.")
