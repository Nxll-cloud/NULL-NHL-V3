"""Mobile odds intelligence: exact-market comparisons and descriptive model overlap."""
import re
import pandas as pd
from playbook_odds import compare_odds
import odds_scorers_v59 as _osc   # implied / no_vig / FAIR_FACTOR: the SAME vig strip as Projected scorers (odds); never duplicated

def normalized_name(value):
    return re.sub(r"[^a-z0-9]+", "", _osc.norm_name(value))


def price_label(value):
    if isinstance(value,bool): return "—"
    try:
        n=int(float(value))
        return f"+{n}" if n>0 else str(n)
    except (TypeError,ValueError,OverflowError): return "—"

def quote_audit(raw, cleaned):
    """Report ingestion, filtering, and duplicate consolidation transparently."""
    raw_count=len(raw)
    # compare_odds retains one quote per event/player/market/selection/line/book.
    return {"received":raw_count,"accepted":len(cleaned),
            "excluded_or_consolidated":max(0,raw_count-len(cleaned))}

def attach_model(discrepancies, ranked):
    """Conservative identity matching: duplicate names must never receive a guessed rank."""
    out=discrepancies.copy()
    out['model_rank']=pd.NA
    out['model_index']=pd.NA
    if 'team' not in out:
        out['team']=''
    out['player_id']=''
    out['identity_status']='Unverified: no unique provider player ID'
    if ranked is None or ranked.empty or 'Player' not in ranked:
        return out
    model=ranked.copy()
    if 'Statistical rank' not in model and 'V3.2 Adjusted Index' in model:
        model=model.sort_values('V3.2 Adjusted Index',ascending=False)
        model['Statistical rank']=range(1,len(model)+1)
    model['_name']=[normalized_name(_osc.book_player_name(
        row.get('Player'), jersey=row.get('Jersey'), player_id=row.get('Player ID'),
        position=row.get('Position'))) for row in model.to_dict('records')]
    groups=model.groupby('_name',dropna=False)
    for i,row in out.iterrows():
        if _osc.norm_name(row['player']) in ('elias pettersson', 'elias pettersson unverified'):
            out.at[i,'identity_status']='Ambiguous: identify by jersey or NHL player ID'
            continue
        key=normalized_name(row['player'])
        if key not in groups.groups: continue
        matches=groups.get_group(key)
        team = str(row.get('team') or '').strip().upper()
        if team and 'Team' in matches:
            matches = matches[matches['Team'].astype(str).str.upper().eq(team)]
        if matches.empty:
            continue
        if len(matches)!=1:
            out.at[i,'identity_status']='Ambiguous: multiple NHL players share this name'
            continue
        match=matches.iloc[0]
        out.at[i,'model_rank']=match.get('Statistical rank',pd.NA)
        out.at[i,'model_index']=match.get('V3.2 Adjusted Index',pd.NA)
        out.at[i,'team']=str(match.get('Team',''))
        pid=match.get('Player ID','')
        try: out.at[i,'player_id']=str(int(float(pid)))
        except (TypeError,ValueError): pass
        # A name-only provider feed cannot establish that two books refer to the same individual.
        out.at[i,'identity_status']='Unverified: name-only sportsbook feed'
    return out


# ---------------------------------------------------------------------------------------------- model-backed flag (V7.2)
# A prop is "model-backed" when the app's MODEL CHANCE (a real per-player anytime-goal probability, 1 - exp(-lambda_game),
# the number Prediction Models / Home / EdgeLab already use; frozen nightly in snapshots/accuracy/ with a reliability table)
# beats the book's no-vig chance by at least MARGIN points:  edge = model chance - implied(price) x FAIR_FACTOR (0.86).
# NOT the V3.2 Adjusted Index: that is an index (never a probability) and has no calibration to one. The card's
# "Model #n" rank is still the V3.2 Statistical rank; the flag's probability comes from the Model chance of that same player ID.
# Price compared: the BEST price (best_odds, highest payout = lowest no-vig chance = the number a bettor can actually take).
# The cross-book median (consensus) edge is also computed for context (model_edge_consensus_pts), but never decides the flag.
MODEL_BACKED_MARGIN_PTS=3.0
CONS_KEYS=('event_id','player','market','selection','line','_player_group')
MARGIN_MIN_PTS,MARGIN_MAX_PTS,MARGIN_STEP_PTS=0.0,15.0,0.5
ANYTIME_MARKET=_osc.MARKET
FAIR_FACTOR=_osc.FAIR_FACTOR

def clamp_margin(value, default=MODEL_BACKED_MARGIN_PTS):
    """UI value -> a margin in points inside [MARGIN_MIN_PTS, MARGIN_MAX_PTS]; junk falls back to the default."""
    try: m=float(value)
    except (TypeError,ValueError): return float(default)
    if m!=m: return float(default)
    return min(max(m,MARGIN_MIN_PTS),MARGIN_MAX_PTS)

def no_vig_chance(american):
    """American price -> no-vig chance (implied x 0.86, odds_scorers_v59.no_vig); None for an unusable price."""
    return _osc.no_vig(_osc.implied(american))

def model_chance_map(players):
    """Accuracy-entry rows [[pid,name,team,p,...]] or dicts {'pid','p'} -> {str(player_id): probability in (0,1)}."""
    out={}
    for r in players or []:
        try:
            if isinstance(r,dict): pid,p=r.get('pid'),r.get('p')
            else: pid,p=r[0],r[3]
            p=float(p)
            if not (0.0<p<1.0) or p!=p: continue
            out[str(int(float(pid)))]=p
        except (TypeError,ValueError,IndexError,KeyError):
            continue
    return out

def load_model_chances(day, results=None, ranked_rows=None):
    """Frozen pre-game Model chances for ``day`` (snapshots/accuracy/<day>.json); if that night is not frozen yet, the same
    chances from the app's live model results (parlay_v58.candidates). Never raises; {} when neither exists."""
    try:
        import accuracy_v58 as acc
        entry=acc.load_entry(day)
        m=model_chance_map((entry or {}).get('players'))
        if m: return m
    except Exception: pass
    try:
        if results:
            import parlay_v58 as parlay
            return model_chance_map(parlay.candidates(results,ranked_rows))
    except Exception: pass
    return {}

def attach_model_edge(frame, chance_by_pid, margin=MODEL_BACKED_MARGIN_PTS, quotes=None):
    """Adds model_chance, book_nv_best, book_nv_consensus, model_edge_pts, model_edge_consensus_pts, model_backed.
    Only anytime-goal rows whose player_id (set by attach_model, i.e. a UNIQUE name match) has a Model chance can be flagged;
    ambiguous names and unranked players always stay model_backed=False."""
    out=frame.copy()
    n=len(out)
    for c in ('model_chance','book_nv_best','book_nv_consensus','model_edge_pts','model_edge_consensus_pts'):
        out[c]=pd.Series([float('nan')]*n,index=out.index,dtype=float)
    out['model_backed']=pd.Series([False]*n,index=out.index,dtype=bool)
    if out.empty or not chance_by_pid: return out
    margin=clamp_margin(margin)
    cons={}
    keys=[]
    if quotes is not None and len(quotes):
        keys=[k for k in CONS_KEYS if k in quotes and k in out]
        for key,g in quotes.groupby(keys,dropna=False):
            vals=[v for v in (no_vig_chance(x) for x in g['american_odds']) if v is not None]
            if vals:
                cons[tuple(str(x) for x in (key if isinstance(key,tuple) else (key,)))]=float(pd.Series(vals).median())
    for i,row in out.iterrows():
        if str(row.get('identity_status','')).startswith('Ambiguous'): continue
        if 'market' in out and str(row.get('market',''))!=ANYTIME_MARKET: continue
        pid=str(row.get('player_id','') or '')
        if not pid or pid not in chance_by_pid: continue
        nv=no_vig_chance(row.get('best_odds'))
        if nv is None: continue
        p=float(chance_by_pid[pid])
        out.at[i,'model_chance']=p
        out.at[i,'book_nv_best']=nv
        edge=round((p-nv)*100.0,4)
        out.at[i,'model_edge_pts']=edge
        c=cons.get(tuple(str(row.get(k,'')) for k in keys)) if keys else None
        if c is not None:
            out.at[i,'book_nv_consensus']=c
            out.at[i,'model_edge_consensus_pts']=round((p-c)*100.0,4)
        out.at[i,'model_backed']=bool(edge>=margin)
    return out

def model_backed_label(edge_pts):
    return f"Model-backed +{float(edge_pts):.1f} pts"

def order_opportunities(frame, mode="Biggest discrepancy", minimum_odds=None, max_rank=None, model_backed_only=False):
    result=frame.copy()
    if model_backed_only:
        result=result[result.get("model_backed",pd.Series(False,index=result.index)).fillna(False).astype(bool)]
    if minimum_odds is not None:
        result=result[pd.to_numeric(result["best_odds"],errors="coerce")>=minimum_odds]
    if max_rank is not None:
        result=result[pd.to_numeric(result.get("model_rank",pd.Series(pd.NA,index=result.index)),errors="coerce")<=max_rank]
    if mode=="Model-backed":
        result["_rank"]=pd.to_numeric(result.get("model_rank",pd.Series(pd.NA,index=result.index)),errors="coerce")
        result=result.sort_values(["_rank","decimal_price_improvement_pct"],ascending=[True,False],na_position="last")
    elif mode=="Model edge":   # V7.2: biggest model chance minus best-price no-vig chance first; unflagged/unrated last
        result["_edge"]=pd.to_numeric(result.get("model_edge_pts",pd.Series(float("nan"),index=result.index)),errors="coerce")
        result=result.sort_values(["_edge","decimal_price_improvement_pct"],ascending=[False,False],na_position="last")
    elif mode=="Longshots":
        result=result[pd.to_numeric(result["best_odds"],errors="coerce")>=300]
        result["_rank"]=pd.to_numeric(result.get("model_rank",pd.Series(pd.NA,index=result.index)),errors="coerce")
        result=result.sort_values(["_rank","best_odds"],ascending=[True,False],na_position="last")
    else:
        result=result.sort_values(["decimal_price_improvement_pct","sportsbooks_compared"],ascending=[False,False])
    return result.drop(columns=["_rank","_edge"],errors="ignore")

def quotes_for_market(cleaned, row):
    mask=pd.Series(True,index=cleaned.index)
    for field in CONS_KEYS:
        if field in cleaned and field in row:
            mask &= cleaned[field].astype(str).eq(str(row[field]))
    return cleaned.loc[mask].sort_values("decimal_odds",ascending=False)


def identity_ambiguities(discrepancies, ranked):
    """Return suspected identity collisions even when model coverage is partial."""
    if ranked is None or ranked.empty or 'Player' not in ranked:
        return set()
    counts=ranked['Player'].map(normalized_name).value_counts()
    return set(counts[counts>1].index)
