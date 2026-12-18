"""V5.6 shared live state (not a tab body): slate games, score endpoint, per-game PBP pollers and the next-goal model.

Runs once per script run before the tabs so Home (board scores + live strip), Matchup Center, Live Next Goal and
Edge Flags all read the same numbers. Network only through the cached, never-raising fetchers defined in app.py."""

try:
    _v56_games_raw=np_snapshot['games'] if np_snapshot is not None else schedule_cached(np_day)
except (requests.RequestException, ValueError, KeyError, TypeError):
    _v56_games_raw=[]
_v56_games=mc.slate_games([g for g in (_v56_games_raw or []) if isinstance(g,dict)])
_v56_ranked=st.session_state.get('signals_ranked')
_v56_rows=_v56_ranked.to_dict('records') if isinstance(_v56_ranked,pd.DataFrame) and st.session_state.get('signals_day')==np_day else []
_v56_priors=ng.priors_from_rankings(_v56_rows)
_v56_now=datetime.now(timezone.utc)
_v56_scores,_v56_scores_err=v56_scores_cached(np_day) if _v56_games else ({},None)
_v56_force=st.session_state.pop('v56_force_refresh',False)
vn.fill(_v56_games,_v56_scores)   # V5.8: older snapshots without a Venue get the score endpoint's real arena (never guessed)


def v56_collect(force=False, scores=None):
    """Poll every game that has (or should have) play-by-play. Returns ({game_id: parsed}, {game_id: poller})."""
    pbp, pollers = {}, {}
    for g in _v56_games:
        gid = str(g.get('game_id') or '')
        if not gid:
            continue
        state = ((_v56_scores if scores is None else scores).get(gid) or {}).get('state')
        if state is None and v5.game_state(g, _v56_now) in ('live', 'done'):
            state = 'LIVE'  # score endpoint unavailable: the clock says the game has started
        if not lstate.needs_pbp(state, g.get('status')):
            continue
        parsed, p = v56_poll(gid, force)
        pollers[gid] = p
        if parsed is not None:
            parsed = dict(parsed)
            if ng.phase(parsed) in ('live', 'shootout') and p.updated_at is not None and datetime.now(timezone.utc).timestamp() - p.updated_at > 90:
                parsed['pbp_warning'] = 'PBP snapshot is stale (over 90 seconds since local fetch); retaining last good data.'
            pbp[gid] = parsed
    return pbp, pollers


_v56_pbp,_v56_pollers=v56_collect(_v56_force)


def v56_pbp_due(scores=None, now=None):
    """V6.1: ids of the slate games that need play-by-play right now (the same rule v56_collect polls by)."""
    now = now or datetime.now(timezone.utc)
    due = []
    for g in _v56_games:
        gid = str(g.get('game_id') or '')
        state = ((_v56_scores if scores is None else scores).get(gid) or {}).get('state')
        if state is None and v5.game_state(g, now) in ('live', 'done'):
            state = 'LIVE'
        if gid and lstate.needs_pbp(state, g.get('status')):
            due.append(gid)
    return tuple(due)


_v56_pbp_due0=v56_pbp_due(now=_v56_now)   # V6.1: what this full run saw; the go-live watcher reruns when it changes
_v56_pbp_live0=tuple(sorted(gid for gid,g in _v56_pbp.items() if ng.phase(g) in ('live','shootout')))
_v56_mem=st.session_state.setdefault('v56_rank_mem',{})
ng.D_ATTEMPTS=np_flags.model_d_attempts(st.secrets)   # audit D1: MODEL_D_ATTEMPTS (secrets/env/default) for every surface
_v56_situ=None   # V5.8: situational layer (PP split, opposing goalie, TOI deployment); off -> the V5.6 model exactly
if _v56_games and _v56_priors and np_flags.model_situational(st.secrets):
    _v56_parts=np_flags.model_parts(st.secrets)
    _v56_st=starters_cached(np_day,tuple((g['key'],g['game_id'],g['away'],g['home'],g['status']) for g in _v56_games))[0] if 'goalie' in _v56_parts else {}
    _v56_situ=sit.layer(situ_cached(np_day,SEASON,_v56_parts,xg_cutoff(np_day,_v56_games)),_v56_st,np_flags.model_pp_coherent(st.secrets))


def v56_slate_results(scores=None, pbp=None, memory=None, use_form=False):
    """V5.9: the ONE next-goal path for every surface (Home, Matchup Center, Live Next Goal, Edge Flags): same priors and
    the same situational layer ``_v56_situ`` (None when MODEL_SITUATIONAL is off, i.e. the V5.6 model exactly)."""
    rows = lstate.slate_results(_v56_games,_v56_priors,_v56_scores if scores is None else scores,_v56_pbp if pbp is None else pbp,
                                _v56_mem if memory is None else memory,use_form=use_form,situ=_v56_situ)
    return [dict(r, result=injf.filter_live_result(r['result'], _np_injured)) if isinstance(r, dict) and 'result' in r else r for r in rows]


def v56_model(game, use_form=False):
    """One game through the same model + situational layer (used by the Live Next Goal DEMO replay)."""
    return injf.filter_live_result(lstate.model(game,_v56_priors,use_form=use_form,situ=_v56_situ), _np_injured)


_v56_results=v56_slate_results()
_v56_by_key={r['slate']['key']:r for r in _v56_results}
_v56_live_n=sum(1 for r in _v56_results if r['result'].get('display_phase',r['result']['phase'])=='live')
_v56_go_live=(not _v56_live_n) and (lstate.awaiting_live(_v56_games,_v56_pbp_due0,_v56_now) or len(_v56_pbp_live0)>0)


def v56_updated(gid):
    p = _v56_pollers.get(str(gid))
    if p is None or p.updated_at is None:
        return None
    return datetime.fromtimestamp(p.updated_at, timezone.utc).strftime('%H:%M:%S UTC')
