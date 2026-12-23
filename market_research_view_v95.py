"""Read-only presentation shared by Research and Prediction Models."""
from pathlib import Path
import elite_three_v94 as e
import market_convergence_v95 as m

STUDY = Path(__file__).with_name("market_convergence_study_v95.json")
LABELS = {"model":"Original model","market":"Sportsbook consensus","blend":"Model + market",
          "market_tight":"Consensus + spread","blend_tight":"Model + market + spread"}


def metric(row):
    n=row["slots"];hits=row["hits"]
    return f"{hits}/{n} ({hits/n:.1%})" if n else "Awaiting results"


def render(st,day,injured,root=m.ROOT,study_path=STUDY):
    """No fetching, no model mutations. Forecast and history both read from disk."""
    st.caption("Research only. At least three timestamped sportsbook quotes; stale and extreme outlier prices excluded. "
               "Research scores are not calibrated probabilities.")
    historical=e.load(study_path)
    if historical and historical.get("version")==m.VERSION:
        st.markdown("**Historical multi-book backtest**")
        st.caption(f"{historical['period']} · {historical['population']['n']} player observations · "
                   f"{historical['games']} games · {historical['population']['hits']} actual goal scorers")
        st.dataframe([{"Method":LABELS[k],"Top 10":metric(v),
                       "Top 3":metric(historical["slate_top3"][k]),
                       "Game top 1":metric(historical["game_top1"][k])}
                      for k,v in historical["slate_top10"].items()],hide_index=True,use_container_width=True)
        st.markdown("**Model probability 15–25% · market discrepancy**")
        st.dataframe([{"Group":label,"Scored":metric(historical["model_15_25_band"][key])}
                      for key,label in (("market_favored","Market higher by 5+ pp"),
                                        ("within_5pp","Within 5 pp"),
                                        ("model_favored","Model higher by 5+ pp"))],
                     hide_index=True,use_container_width=True)
        with st.expander("Historical coverage and limitations"):
            for note in historical["limitations"]:st.caption(note)
    else:
        st.caption("Historical multi-book study unavailable.")
    st.markdown("**Frozen pregame research shortlist**")
    root=Path(root)
    forecast=e.load(root/"market_convergence"/(day+".json"))
    available=bool(forecast and forecast.get("version")==m.VERSION and forecast.get("day")==day
                   and forecast.get("hash")==e.digest(forecast))
    if available and getattr(injured,"verified",False):
        evidence={r[0]:r for r in forecast.get("evidence",[])}
        rows=[]
        for pid,name,team,score in forecast["top"]["blend"]:
            if injured.is_injured(name,team):continue
            data=evidence.get(pid)
            rows.append({"Player":name,"Team":team,"Research score":round(score,3),
                         "Market estimate":f"{data[1]:.1%}" if data else "Unavailable",
                         "Books":data[2] if data else None})
        st.caption(f"Frozen {forecast['captured_at']} · {forecast['population']} eligible covered players.")
        if rows:st.dataframe(rows,hide_index=True,use_container_width=True)
        if len(rows)<10:st.caption("Verified injured players removed from display; frozen archive unchanged.")
    else:st.caption("Waiting for a verified pregame forecast and current injury evidence.")
    st.markdown("**Prospective tracking**")
    summary=e.load(root/"market_convergence"/"summary.json")
    if summary and summary.get("version")==m.VERSION:
        st.caption(f"Settled research slates: {summary['settled']}")
        st.dataframe([{"Method":LABELS[k],"Top 10":metric(v)} for k,v in summary["top10"].items()],
                     hide_index=True,use_container_width=True)
    else:st.caption("No settled prospective research yet.")
