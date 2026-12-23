"""Read-only V96 historical research results. No live calls, forecasts, or promotion."""
from pathlib import Path
import json

STUDY=Path(__file__).with_name("opportunity_study_v96.json")
LABELS={"allocation":"Team goal allocation proxy","pp_matchup":"Power-play opportunity proxy",
        "danger_momentum":"High-danger momentum","finishing":"Finishing efficiency",
        "drought":"Drought quality","combined":"Combined opportunity"}

def rate(hits,slots):
    return f"{hits}/{slots} ({hits/slots:.1%})" if slots else "Unavailable"

def render(st,path=STUDY):
    try:
        p=json.loads(Path(path).read_text())
        if p["version"]!="v96.0":raise ValueError("Wrong study version")
        rows=[]
        for key,v in p["variants"].items():
            n=v["slates"]
            rows.append({"Signal":LABELS[key],"Slates":n,
                         "Original Top 3":rate(v["base3"],3*n),"V96 Top 3":rate(v["candidate3"],3*n),
                         "Original Top 10":rate(v["base10"],10*n),"V96 Top 10":rate(v["candidate10"],10*n)})
        st.caption(f"Historical walk-forward study · {p['shot_rows']:,} MoneyPuck.com shot records · "
                   f"{p['verified_slates']} verified archived slates. Matched coverage differs between variants.")
        st.dataframe(rows,hide_index=True,use_container_width=True)
        st.caption("Research only. Combined Top 3 improved by one scorer; Top 10 declined. "
                   "No production ranking changes or prospective V96 forecasts.")
        with st.expander("V96 data and method limitations"):
            for note in p["limitations"]:st.caption(note)
    except (OSError,KeyError,TypeError,ValueError,AttributeError):
        st.caption("V96 historical research unavailable.")
