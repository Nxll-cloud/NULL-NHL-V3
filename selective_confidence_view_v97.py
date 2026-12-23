"""Read-only Research tab view for Selective Confidence."""
from pathlib import Path
import elite_three_v94 as e
import selective_confidence_v97 as v

STUDY=Path(__file__).with_name("selective_confidence_study_v97.json")
LABEL={"elite3":"Elite 3 baseline","strong":"35%+ filter","elite":"40%+ filter",
       "market_covered_base":"Market-covered baseline","market_blend":"Market blend (covered)",
       "market_confirmed":"35%+ and market confirmation"}

def table_rows(rows):
    return [{"Method":LABEL[k],"Scorers":r["hits"],"Selections":r["slots"],
             "Hit rate":f"{r['hits']/r['slots']:.1%}" if r["slots"] else "Unavailable",
             "No-selection slates":r["no_selection"]} for k,r in rows.items()]

def render(st,day,injured,root=v.ROOT,path=STUDY):
    st.caption("Fixed pregame model-probability thresholds; no forced selections. "
               "Higher hit rate may identify fewer total scorers. Research only.")
    hist=e.load(path)
    if hist and hist.get("version")==v.VERSION:
        st.markdown("**Historical confidence thresholds**")
        st.caption(f"{hist['period']} · {hist['slates']} matched slates")
        st.dataframe(table_rows(hist["total"]),hide_index=True,use_container_width=True)
        with st.expander("First 14 vs last 7 historical slates"):
            st.caption("First 14 slates")
            st.dataframe(table_rows(hist["first14"]),hide_index=True,use_container_width=True)
            st.caption("Last 7 slates")
            st.dataframe(table_rows(hist["last7"]),hide_index=True,use_container_width=True)
            st.caption(hist["note"])
    root=Path(root)
    st.markdown("**Frozen selective shortlist**")
    p=e.load(root/"selective_confidence"/(day+".json"))
    if p and p.get("version")==v.VERSION and p.get("day")==day and p.get("hash")==e.digest(p) and getattr(injured,"verified",False):
        yes={r[0] for r in p["picks"]["market_confirmed"]}
        picks=[dict(Player=r[1],Team=r[2],Probability=f"{r[3]:.1%}",
                    Tier="Elite" if r[3]>=.4 else "Strong",
                    Market="Confirmed by research rule" if r[0] in yes else "Not confirmed")
               for r in p["picks"]["strong"] if not injured.is_injured(r[1],r[2])]
        st.caption(f"Frozen {p['captured_at']} · {p['population']} eligible model players · {p['market_covered']} market-covered")
        if picks:st.dataframe(picks,hide_index=True,use_container_width=True)
        else:st.caption("No qualifying eligible selections. No replacements forced.")
        st.caption("Market confirmation requires verified coverage, the 35% threshold and a market estimate no more than 5 percentage points below the model; exploratory only.")
    else:st.caption("Waiting for verified pregame forecast and injury evidence.")
    st.markdown("**Prospective comparison**")
    summary=e.load(root/"selective_confidence"/"summary.json")
    if summary and summary.get("version")==v.VERSION:
        st.caption(f"Settled slates: {summary['settled_slates']} · market methods use matched covered pools only")
        st.dataframe(table_rows(summary["rules"]),hide_index=True,use_container_width=True)
        st.caption(summary["note"])
    else:st.caption("No settled prospective research yet.")
