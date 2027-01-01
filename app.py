"""Null's Playbook V5.6 (NULL NHL engine V3.2): source-first NHL slate, descriptive player form, odds, numbers and EdgeLab.

V5.5: neon-arena redesign (v55_ui.py / v55_state.py), EdgeLab research tab (edgelab_v55.py), GitHub-upload safety.
V5.6: tabs split into tabs/*.py (every file < 100 KB), live next-goal model (live_nextgoal_v56.py) fed by official NHL
play-by-play, goalies + real H2H in Matchup Center (h2h_v56.py), Numbers by game (numboard_v56.py), edge flags (edgeflags_v56.py)."""
# Startup-crash fix: Streamlit Cloud updates the repo in place on every push, but each NEW browser session starts
# with an empty module-eviction queue, so it keeps the project modules imported by the old code while app.py and
# tabs/*.py are re-read fresh (e.g. new app.py -> sit.with_xg(..., cutoff) on the old situational_v58 -> TypeError).
# Before importing anything local: if any project module's file changed since it was loaded (or since this process
# started), drop every project module so the whole app re-imports one consistent version. No-op otherwise.
def _np_drop_stale_modules():
    import os, sys, time, types
    here = os.path.dirname(os.path.abspath(__file__))
    reg = sys.modules.get('_np_module_mtimes')
    if reg is None:
        reg = sys.modules['_np_module_mtimes'] = types.ModuleType('_np_module_mtimes')
        reg.seen = {}
        try:   # process start (Linux): /proc/stat btime + /proc/self/stat starttime ticks; else 0 = trust first sight
            btime = next(int(l.split()[1]) for l in open('/proc/stat') if l.startswith('btime'))
            ticks = int(open('/proc/self/stat').read().rsplit(')', 1)[1].split()[19])
            reg.last = btime + ticks / os.sysconf('SC_CLK_TCK') - 2
        except Exception:
            reg.last = 0
    local, stale = {}, False
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, '__file__', None) or ''
        if name == '__main__' or not f.startswith(here + os.sep) or 'site-packages' in f:
            continue
        try:
            mt = os.stat(f).st_mtime
        except OSError:
            continue
        local[name] = mt
        if (reg.seen[name] != mt) if name in reg.seen else (reg.last and mt > reg.last):
            stale = True
    if stale:
        try:   # V6.1: let the dropped module objects be collected (resource_guard_v61 re-freezes after re-import)
            _gcs = sys.modules.get('_np_gc_state')
            if _gcs is not None and getattr(_gcs, 'frozen', False):
                import gc
                gc.unfreeze()
                _gcs.frozen = False
        except Exception:
            pass
        for name in local:
            sys.modules.pop(name, None)
        reg.seen = {}
    else:
        reg.seen.update(local)
    reg.last = time.time()   # modules first seen next run were imported after this point


try:
    _np_drop_stale_modules()
except Exception:   # the guard must never be the thing that breaks startup
    pass
try:   # V7.4: clean up an earlier run this session never finished (memory_guard_v74), and register this one
    import memory_guard_v74 as _np_memguard
    _np_memguard.begin_of_run(globals())
except Exception:   # the cleanup must never be the thing that breaks startup
    pass
from datetime import date, datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from zoneinfo import ZoneInfo
import pandas as pd
import re
import requests
import streamlit as st
from nhl_data import get_schedule, load_team, SEASON
from rankings import rank_players
from matchups import defense_summary, attach_matchups
from backtesting import make_snapshot, score_snapshot, top_k_metrics
from signals import build_signals, universal_day
from auto_signals import fetch_metadata
from storylines_v36 import build_storylines, combined_table
from storyline_v37 import select_storyline_watch
from storyline_v38 import fetch_history, merge_history
from data_integrity_v381 import merge_profile_batches, coverage_audit
from diagnostics_v382 import diagnostic_summary
from schedule_validation_v384 import audit_schedule
from roster_schedule_v385 import audit_roster_and_history
from history_v386 import fetch_multi_history, merge_multi_history, missing_player_ids
from storyline_v387 import separate_leaders
from ranking_integrity_v3871 import assign_statistical_ranks, validate_statistical_ranks
from historical_coverage_v388 import historical_coverage
from player_intelligence_v54 import intelligence_from_state as intel_from_state, four_picks as intel_four_picks, LEADER_LABELS as INTEL_LABELS
import goalies_v54 as gk
import matchup_center_v54 as mc
import probable_goalies_v54 as pgk
import prediction_tracker_v54 as trk

import ui_theme_v53 as ui
import v55_ui as v5
import v55_state as v5state
import edgelab_v55 as edgelab
import live_nextgoal_v56 as ng
import live_feed_v56 as lf
import live_state_v56 as lstate
import h2h_v56 as h2h
import edgeflags_v56 as eflags
import numboard_v56 as numboard
import mc_goalies_v56 as mcg
import v56_ui as v56
import os, threading
from tabs import run_tab
from safe_section_v61 import safe_section, safe_callback  # V6.1: a failing section shows a warning, not a blank page
import app_footer  # audit P1.7d: shared footer (21+, sources, not affiliated, not advice, model card)

# V5.3.1: brand favicon from assets/ (emoji fallback if the file is missing).
st.set_page_config(page_title="Null's Playbook | NHL", page_icon=ui.page_icon(), layout='wide', initial_sidebar_state='collapsed')
from playbook_odds import compare_odds, CSV_TEMPLATE
from odds_intelligence_v46 import attach_model, order_opportunities, quote_audit, quotes_for_market, price_label, normalized_name, identity_ambiguities
from odds_api_v45 import fetch_odds, OddsFeedError
from snapshot_store import load_snapshot
from numerology_v48 import universal_day as num_universal_day, gematria as num_gematria, analyze_game as num_analyze_game
from player_targets_v49 import slate_targets as num_slate_targets
from home_leaders_v52 import all_targets as home_all_targets, choose_leaders as home_choose_leaders, gematria_shortlist as home_gematria_shortlist
import home_pricegap_v61 as hpg   # V6.1: Home-only price-gap scope (Yes side, this slate, unstarted games)
from streamlit_autorefresh import st_autorefresh
import scorers_tonight_v58 as sctn
import parlay_v58 as parlay
import longshot_v58 as longshot
import numbers_v58_ui as numv58
import feature_flags_v58 as np_flags
import edgelab_v58 as elv58
import storylines_v58 as slx
import injury_filter as injf
import venue_v58 as vn
import gem_match_v58 as gmx
import gematria_log_v59 as gemlog
import odds_scorers_v59 as oddsc
import firstgoal_v60 as fgv
import goalie_weak_v59 as gweak
import goalie_pos_v59 as gpos   # V5.9: goalie weakness by shooter position (display only)
import goalie_board_v69 as gboard   # V6.9: Matchup 'Who scores most on him' leaderboard (display only)
import threat_badges_v59 as threat
import winprob_v59 as winprob
import parlay_tracker_v59 as ptrack
import situational_v58 as sit
import xg_v59 as xgm
import resource_guard_v61 as np_rguard
import startup_v78 as _np_startup
import live_rankings as _np_live_rankings
np_rguard.freeze_imports()   # V6.1 resource limits: once per process; post-run gc.collect(2) then skips import-time objects
# V5.8: display-only 'Scored tonight' badges in every model view (markdown/html/dataframe pass-through proxy).
st = sctn.MarkingStreamlit(st)

# V5.3: one design system (ui_theme_v53.py) replaces the eight ad-hoc style blocks.
st.markdown(ui.stylesheet(),unsafe_allow_html=True)
# V5.3.1: native app logo where supported (st.logo arrived after Streamlit 1.35).
if hasattr(st,'logo') and ui.logo_path('mark',fallback=True):  # V5.7: crowned-N mark (PNG for widest support)
    try:
        st.logo(ui.logo_path('mark',fallback=True),icon_image=ui.logo_path('mark',fallback=True))
    except Exception:  # unsupported signature/SVG: the inline brand still renders
        pass


def np_eastern_today():
    """Slate dates follow the NHL's Eastern calendar, not the server clock (UTC on Streamlit Cloud)."""
    return ui.eastern_today()

with st.sidebar:
    st.markdown(ui.brand('full','sm'),unsafe_allow_html=True)
    st.caption('DATA · NUMBERS · EDGES')
    st.markdown('**🏒 NHL**')
    st.caption('Additional leagues require separate data feeds. NHL remains the live statistical engine.')
    st.divider()
    st.markdown('**Sportsbook intelligence**')
    st.caption('Automatic odds and optional CSV import.')
    _np_sidebar_status=st.empty()   # V6.1: build commit + where the odds key was found (filled after the key is read)


# Session-local 30-minute timer: reruns only while this Streamlit page is open.
# Data calls are cached independently and the user can force a refresh below.
st_autorefresh(interval=30 * 60 * 1000, key='playbook_v42_30min_timer')

# One shared date for every screen; a date change automatically invalidates the slate.
_np_date_col,_np_theme_col=st.columns([3,2])
with _np_date_col:
    np_selected_date=st.date_input('📅 NHL slate date',np_eastern_today(),key='playbook_v42_date')
_np_theme_label='Night'
with _np_theme_col, safe_section('Theme picker'):  # V5.5: server-side theme (native widget; no fake HTML toggles)
    _np_theme_opts=list(v5.THEMES)
    if hasattr(st,'segmented_control'):
        _np_theme_label=st.segmented_control('🎨 Theme',_np_theme_opts,default='Night',key='v55_theme')
    else:
        _np_theme_label=st.radio('🎨 Theme',_np_theme_opts,horizontal=True,key='v55_theme')
with safe_section('Page style'):
    v5.set_theme(v5.theme_from_label(_np_theme_label or 'Night'))
    st.markdown(v5.page_style(),unsafe_allow_html=True)
np_day=np_selected_date.isoformat()
# Load the last completed, validated snapshot before any live NHL API calls.
# Research uses the same session state so it does not recompute on each visit.
np_snapshot=load_snapshot(np_day)
_np_injured=injf.current_injured()
with safe_section('Saved slate snapshot'):  # V6.1: a malformed snapshot shows a warning; tabs keep their own empty states
    if np_snapshot is not None:
        _previous=st.session_state.get('v44_snapshot_at')
        if _previous != (np_day, np_snapshot['updated_at']):
            _raw_ranked=pd.DataFrame(np_snapshot['rankings'])
            st.session_state['_signals_ranked_raw']=_raw_ranked
            st.session_state['_signals_ranked_raw_day']=np_day
            st.session_state['signals_ranked']=injf.compact_statistical_ranks(injf.filter_dataframe(_raw_ranked,_np_injured))
            st.session_state['signals_day']=np_day
            st.session_state['v44_snapshot_at']=(np_day,np_snapshot['updated_at'])
            st.session_state['v42_last_rank']={'key':(np_day,3,True),'at':datetime.now(timezone.utc),'snapshot':True}
            if np_snapshot.get('history'):
                st.session_state['history_v386']=pd.DataFrame(np_snapshot['history'])
                st.session_state['history_v386_day']=np_day
                st.session_state['history_v386_years']=3
        if isinstance(np_snapshot.get('rankings'), list):
            np_snapshot={**np_snapshot,'rankings':injf.compact_statistical_ranks(injf.filter_records(np_snapshot['rankings'],_np_injured))}
if st.session_state.get('signals_day')==np_day:
    if st.session_state.get('_signals_ranked_raw_day')==np_day and isinstance(st.session_state.get('_signals_ranked_raw'),pd.DataFrame):
        st.session_state['signals_ranked']=injf.compact_statistical_ranks(injf.filter_dataframe(st.session_state['_signals_ranked_raw'],_np_injured))
    elif isinstance(st.session_state.get('signals_ranked'),pd.DataFrame):
        st.session_state['signals_ranked']=injf.compact_statistical_ranks(injf.filter_dataframe(st.session_state['signals_ranked'],_np_injured))

# V7.8: create the original navigation before any shared odds/goalie calls.
# The original eager rendering is a rollback option, including older Streamlit builds.
np_show_track=np_flags.show_track_record(st.secrets)
_np_tab_labels=['🏠 Home','🎯 Matchup Center','⚡ Odds','📊 Research','🔮 Numbers']+(['📈 Track Record'] if np_show_track else [])+['🧪 EdgeLab','⏱ Live Next Goal','🚩 Edge Flags','📰 Storylines','🧠 Prediction Models','📋 Slate Intelligence','🥅 Zero Goal Skaters','🔬 Scouting Reports']
_np_scorer_slot=st.container()
_np_rank_slot=st.container()
_np_eager_tabs=_np_startup.eager_mode(os.environ.get('PLAYBOOK_EAGER_TABS'))
try:
    _np_tabs=st.tabs(_np_tab_labels) if _np_eager_tabs else st.tabs(_np_tab_labels, key=_np_startup.PRIMARY_TAB_KEY, on_change='rerun')
except TypeError:  # old Streamlit version: preserve the original navigation
    _np_eager_tabs=True
    _np_tabs=st.tabs(_np_tab_labels)
_np_tab_map=dict(zip(_np_tab_labels,_np_tabs))
_np_open_flags=[getattr(t,'open',None) for t in _np_tabs]
if not _np_eager_tabs:
    # The tracked tab's widget value is its selected label; the default is Home.
    # Use the documented widget value if present (including AppTest), and otherwise
    # the container open state. A new session with no selection starts on Home.
    _np_selected=st.session_state.get(_np_startup.PRIMARY_TAB_KEY)
    if _np_selected in _np_tab_labels:
        _np_open_flags=[label==_np_selected for label in _np_tab_labels]
    elif sum(opened is True for opened in _np_open_flags)!=1:
        _np_open_flags=[i==0 for i in range(len(_np_tab_labels))]
_np_active_tab,_np_render_tabs=_np_startup.tab_plan(_np_tab_labels,_np_open_flags,eager=_np_eager_tabs)
st.session_state['np_startup_active_tab']=_np_active_tab
st.session_state['np_startup_render_tabs']=tuple(sorted(_np_render_tabs))
np_home_tab,np_mc_tab,np_odds_tab,np_research_tab,np_numbers_tab=(_np_tab_map[k] for k in _np_tab_labels[:5])
np_track_tab=_np_tab_map.get('📈 Track Record')
np_edgelab_tab,np_nextgoal_tab,np_edgeflags_tab,np_storylines_tab,np_predmodels_tab=(_np_tab_map[k] for k in
    ('🧪 EdgeLab','⏱ Live Next Goal','🚩 Edge Flags','📰 Storylines','🧠 Prediction Models'))

def np_goalie_columns(ranked, day, games):
    """V5.8: rankings 'Starting goalie' / 'Goalie adjustment' from the SAME probable-starter source (starters_cached) and
    the same situational goalie step the next-goal model uses. Never invents a starter; never raises."""
    if ranked is None or getattr(ranked, 'empty', True) or not games:
        return ranked
    try:
        sg=mc.slate_games(games)
        starters=starters_cached(day,tuple((g['key'],g['game_id'],g['away'],g['home'],g['status']) for g in sg))[0] if sg else {}
        parts=np_flags.model_parts(st.secrets) if np_flags.model_situational(st.secrets) else ()
        ctx=sit.with_starters(situ_cached(day,SEASON,parts,xg_cutoff(day,games)) if 'goalie' in parts else sit.context(parts=()),starters)
        return pd.DataFrame(sit.goalie_columns(ranked.to_dict('records'),ctx))
    except Exception:  # keep the rankings visible even if the goalie lookup fails
        return ranked



@st.cache_data(ttl=1800, show_spinner=False, max_entries=32)
def schedule_cached(day):
    return get_schedule(day)

@st.cache_data(ttl=1800, show_spinner=False, max_entries=256)
def _team_cached_raw(team, day):
    return load_team(team, day, SEASON)

def team_cached(team, day):
    rows, errors = _team_cached_raw(team, day)
    return injf.filter_records(rows, _np_injured), errors

@st.cache_data(ttl=1800, show_spinner=False, max_entries=256)
def defense_cached(team, day):
    return defense_summary(team, day, SEASON)

@st.cache_data(ttl=1800, show_spinner=False, max_entries=64)
def _goalies_cached_raw(teams, season):
    """V5.4: NHL club-stats goalie rows for the given teams (parallel, cached 30 min). Never raises."""
    rows, errors = [], []
    teams = [t for t in dict.fromkeys(teams) if t]
    if not teams:
        return rows, errors
    with ThreadPoolExecutor(max_workers=min(8, len(teams))) as pool:
        futures = {pool.submit(gk.fetch_team_goalies, t, season): t for t in teams}
        for f in as_completed(futures):
            try:
                rows.extend(f.result())
            except Exception as exc:  # network/HTTP/JSON -> team shown as 'No data'
                errors.append(f'{futures[f]}: {type(exc).__name__}')
    return rows, sorted(errors)

def goalies_cached(teams, season):
    rows, errors = _goalies_cached_raw(teams, season)
    return injf.filter_goalies(rows, _np_injured), errors

@st.cache_data(ttl=3 * 3600, show_spinner=False, max_entries=8)
def situ_cached(day, season, parts, cutoff=None):
    """V5.8: situational next-goal inputs (NHL stats API: PP / TOI / goalie / team PP reports, games before ``day``).
    Cached 3 h. Never raises: a failed report leaves its adjustment neutral.
    V5.9: with 'xg' in parts the MoneyPuck shot-quality data (xg_cached) is attached, gated per day by xg_v59.for_day.
    Audit fix: ``cutoff`` = the slate's first puck drop (ISO, xg_v59.slate_cutoff); a file modified at/after it is not used."""
    ctx = sit.fetch_context(day, season, parts=parts)
    return sit.with_xg(ctx, xg_cached(season), day, season, cutoff) if 'xg' in (parts or ()) else ctx


def xg_cutoff(day, games):
    """ISO first puck drop of the slate (00:00 ET on ``day`` when no start times), the situ_cached cache key part."""
    try:
        return xgm.slate_cutoff(day, [g for g in (games or ()) if isinstance(g, dict)]).isoformat()
    except Exception:
        return None

@st.cache_data(ttl=6 * 3600, show_spinner=False, max_entries=2)
def xg_cached(season):
    """V5.9: MoneyPuck season skater xG summary (one listed CSV, credited on screen). Cached 6 h. Never raises."""
    return xgm.fetch(season)

@st.cache_data(ttl=pgk.STARTER_TTL_SECONDS, show_spinner=False, max_entries=32)
def _starters_cached_raw(day, games_key):
    """V5.4: probable/confirmed starters, cached 5 min (pregame starters change slowly). Never raises."""
    games = [dict(zip(('key','game_id','away','home','status'), g)) for g in games_key]
    return pgk.fetch_starters(day, games)

def starters_cached(day, games_key):
    starters, errors, fetched_at = _starters_cached_raw(day, games_key)
    return injf.filter_starters(starters, _np_injured), errors, fetched_at

@st.cache_data(ttl=6 * 3600, show_spinner=False, max_entries=32)
def v55_rosters_cached(teams):
    """V5.5: jersey numbers for the Home design (NHL roster feed, parallel, cached 6 h). Never raises."""
    return v5state.safe_many(lambda t: v5state.fetch_roster_numbers(t, requests.get), teams)

@st.cache_data(ttl=6 * 3600, show_spinner=False, max_entries=32)
def v55_roster_records_cached(teams):
    """Full public NHL roster records per team (name, team, player_id, jersey, position), cached 6 h. Never raises."""
    return v5state.safe_many(lambda t: v5state.fetch_roster_records(t, requests.get), teams)

@st.cache_data(ttl=12 * 3600, show_spinner=False, max_entries=16)
def v61_births_cached(teams, pids):
    """t209: {pid: 'YYYY-MM-DD'} birthdates (NHL roster feed, landing fallback, cached 12 h) for snapshots saved before
    the Birth date column. Never raises; failures leave birthdates missing."""
    import lifepath_v61 as _lp
    return _lp.fetch_map(teams, requests.get, pids=pids)[0]

@st.cache_data(ttl=900, show_spinner=False, max_entries=32)
def v55_logs_cached(pids):
    """V5.5: last-10 game logs for sparklines (parallel, cached 15 min). Never raises."""
    return v5state.safe_many(lambda p: v5state.fetch_game_log(p, SEASON, requests.get), pids)

@st.cache_data(ttl=7 * 24 * 3600, show_spinner=False, max_entries=4)
def historical_cached(day, years, player_ids, games_signature, _ranked_rows, _games):
    return fetch_multi_history(_ranked_rows, _games, day, max_players=len(_ranked_rows), years=years)

# ---------------------------------------------------------------- V5.6 live feeds (cached; never raise)
# PLAYBOOK_V56_PBP_DIR (preview/dev only): read {id}.json / score.json from a folder of real captured payloads instead of the network.
_V56_DIR=os.environ.get('PLAYBOOK_V56_PBP_DIR','')

def _v56_read(name):
    import json as _json
    with open(os.path.join(_V56_DIR,name),encoding='utf-8') as fh:
        return _json.load(fh)

@st.cache_data(ttl=25, show_spinner=False, max_entries=16)
def v56_scores_cached(day):
    """Official score endpoint (states, scores, clock) for the board/live strip. Cached 25 s. Never raises."""
    try:
        return (lf.parse_scores(_v56_read('score.json')) if _V56_DIR else lf.fetch_scores(day, requests.get)), None
    except Exception as exc:
        return {}, f'{type(exc).__name__}'

@st.cache_data(ttl=25, show_spinner=False, max_entries=64)
def v56_pbp_raw(game_id):
    """Raw play-by-play, cached 25 s (live cadence is 30 s). Raises on failure (exceptions are not cached)."""
    return _v56_read(f'{game_id}.json') if _V56_DIR else lf.fetch_pbp(game_id, requests.get)

@st.cache_resource(show_spinner=False, max_entries=1)   # V7.4: explicit bound (one process-wide instance)
def v56_pollers():
    """One Poller per game for the server process: last good state, eventId dedupe, backoff + jitter, stops when final."""
    return {}, threading.Lock()

def v56_poll(game_id, force=False):
    pollers, lock = v56_pollers()
    with lock:
        p = pollers.get(str(game_id))
        if p is None:
            p = pollers[str(game_id)] = ng.Poller(str(game_id), v56_pbp_raw)
            for _old in list(pollers)[:-64]:   # V6.1: bound the process-wide poller map (oldest games first; ~16 per slate)
                pollers.pop(_old, None)
        if force:
            v56_pbp_raw.clear()
        return p.poll(force=force), p

@st.cache_data(ttl=6 * 3600, show_spinner=False, max_entries=16)
def v56_h2h_cached(matchups, day, season):
    """REAL shooter-vs-goalie H2H from past meetings' PBP for every (away, home) pair (local file cache, 5 MB cap).
    Parallel across games, cached 6 h (completed games never change). Never raises."""
    def one(pair):
        records, errors = h2h.load_meetings(pair[0], pair[1], day, season, requests.get)
        pairs, names = h2h.aggregate(records)
        return {'pairs': pairs, 'names': names, 'games': len(records), 'errors': errors,
                'dates': sorted(r.get('date') or '' for r in records)}
    if not matchups:
        return {}
    with ThreadPoolExecutor(max_workers=min(6, len(matchups))) as pool:
        return dict(zip(matchups, pool.map(one, matchups)))

@st.cache_data(ttl=6 * 3600, show_spinner=False, max_entries=256)
def v59_goalie_weak_cached(goalie_id, team, day, season):
    """V5.9: REAL goalie game logs + PBP of his games vs ``team`` (goalie_weak_v59; disk cache). Never raises."""
    # V6.9: shares the goalie's cross-team play-by-play counts with the position chip and the Matchup leaderboard (one load).
    return gweak.load(goalie_id, team, day, season, requests.get, pos_data=v59_goalie_pos_cached(goalie_id, day, season))


@st.cache_data(ttl=6 * 3600, show_spinner=False, max_entries=128)
def v59_goalie_pos_cached(goalie_id, day, season):
    """V5.9: REAL goalie game logs + PBP of his games, goals/shots by shooter position (goalie_pos_v59; disk cache)."""
    return gpos.load(goalie_id, day, season, requests.get)

def format_game_time(raw):
    try:
        return datetime.fromisoformat(str(raw).replace('Z', '+00:00')).astimezone(ZoneInfo('America/New_York')).strftime('%-I:%M %p ET')
    except (TypeError, ValueError, OverflowError):
        return 'Time pending'

@st.cache_resource(max_entries=1)   # V7.4: explicit bound (one process-wide pool)
def history_executor():
    return ThreadPoolExecutor(max_workers=2, thread_name_prefix='playbook-history')

@safe_section('History status')
def _history_status_body(day, quiet=False):
    job=st.session_state.get('v43_history_job')
    if not job or job['day'] != day:
        return
    future=job['future']
    if not future.done():
        if not quiet:
            st.caption('⏳ Three-season opponent history is updating separately. Rankings remain usable.')
        return
    if st.session_state.get('v43_history_completed') == job['key']:
        return
    st.session_state['v43_history_completed']=job['key']
    try:
        history, errors=future.result()
        st.session_state['history_v386']=history
        st.session_state['history_v386_day']=day
        st.session_state['history_v386_years']=3
        st.session_state['history_v386_errors']=errors
        st.session_state['v42_history_loaded_at']=datetime.now(timezone.utc)
        st.rerun()
    except Exception as exc:
        st.session_state['v531_history_error']=f'{type(exc).__name__}: {exc}'
        if not quiet:
            st.warning(f'History unavailable: {type(exc).__name__}: {exc}')

_history_status_poll=st.fragment(run_every='10s')(_history_status_body)

def history_pending(day):
    """True only while this day's background history job still has a result to collect."""
    job=st.session_state.get('v43_history_job')
    return bool(job) and job['day'] == day and st.session_state.get('v43_history_completed') != job['key']

def history_status(day, quiet=False):
    """V6.1 resource limits: the 10-second polling fragment exists only while a history job is pending for this day.
    Before, it re-ran every 10 s in every open session forever (each run = a full gc.collect(2) on the server) although
    the body returns at once, with no output, when there is nothing to collect. Same body, same output."""
    if history_pending(day):
        return _history_status_poll(day, quiet)
    return _history_status_body(day, quiet)


# Full-slate fallback: the saved-snapshot path stays authoritative. Only start
# a bounded, process-shared job for an upcoming slate with no saved rankings.
@st.cache_resource(show_spinner=False,max_entries=1)
def np_rank_jobs():
    return _np_live_rankings.RankJobs()


@st.fragment(run_every='10s')
def np_rank_poll(day,games):
    status,_=np_rank_jobs().request(day,games)
    if status in ('ready','failed'):
        st.rerun()
    st.info('Building this slate’s verified player rankings in the background. Model and zero-goal signals will update automatically.')


np_live_rank_status='not_needed'
with safe_section('Live slate rankings'):
    if np_snapshot is None and 0<=(np_selected_date-np_eastern_today()).days<=7:
        _np_rank_games=schedule_cached(np_day) or []
        if _np_live_rankings.eligible(np_day,np_eastern_today().isoformat(),_np_rank_games,np_snapshot):
            np_live_rank_status,_np_live_rank_data=np_rank_jobs().request(np_day,_np_rank_games)
            if np_live_rank_status=='ready':
                _raw_ranked=pd.DataFrame(_np_live_rank_data['rankings'])
                st.session_state['_signals_ranked_raw']=_raw_ranked
                st.session_state['_signals_ranked_raw_day']=np_day
                st.session_state['signals_ranked']=injf.compact_statistical_ranks(injf.filter_dataframe(_raw_ranked,_np_injured))
                st.session_state['signals_day']=np_day
                st.session_state['v42_last_rank']={'key':(np_day,3,True),'at':datetime.now(timezone.utc),'snapshot':False}
                with _np_rank_slot:
                    st.caption(f"Live slate rankings: {len(st.session_state['signals_ranked'])} skaters loaded" +
                               (f" · {len(_np_live_rank_data['errors'])} retrieval warnings" if _np_live_rank_data.get('errors') else ""))
            elif np_live_rank_status in ('loading','busy'):
                with _np_rank_slot:
                    np_rank_poll(np_day,_np_rank_games)
            elif np_live_rank_status=='failed':
                with _np_rank_slot:
                    st.warning('Live player rankings could not be loaded. The app retains any last verified data and retries after the short cooldown.')


# V5.1: Load sportsbook data once for all tabs, not only inside Odds.
# Streamlit executes tab bodies in order; Home must not depend on Odds running first.
@st.cache_resource(show_spinner=False, max_entries=1)   # V7.4: explicit bound (one process-wide instance)
def np_quote_cache():
    from odds_feed_cache_v60 import QuoteCache
    return QuoteCache()


def np_live_odds_cached(api_key, regions, markets, *, key_pool=None):
    # Backward-compatible (frame, warnings); explicit short negative cooldown, never 30-min empty success.
    # When a KeyPool is present, rotation happens inside the fetch (before a 429 is cached).
    # V6.8: PropLine, one bulk request for the whole slate per 30-min refresh, under the app's daily budget guard.
    import propline_api_v68 as _pl
    cache = np_quote_cache()
    if key_pool is not None and key_pool.has_keys():
        def _fetch(k, **kw):
            return fetch_odds(key_pool.first_value(), key_pool=key_pool, budget=_pl.APP_BUDGET, **kw)
        return cache.get(_fetch, key_pool.cache_id(), regions, markets)
    def _fetch1(k, **kw):
        return fetch_odds(k, budget=_pl.APP_BUDGET, **kw)
    return cache.get(_fetch1, api_key, regions, markets)

@st.cache_resource(show_spinner=False, max_entries=1)   # V7.4: explicit bound (one process-wide instance)
def np_odds_key_pool():
    from odds_api_v45 import KeyPool
    return KeyPool()

def np_api_key():
    # V6.8: runtime read on every rerun of PROPLINE_API_KEY (any capitalisation, a [propline] section or the
    # environment; propline_api_v68.find_key). Only the location is kept, never the value.
    from deploy_info_v61 import find_odds_key
    try:
        value,where=find_odds_key(st.secrets)
    except Exception:
        value,where='',None
    st.session_state['v61_odds_key_where']=where
    return value

def np_odds_key_entries():
    # V6.8: the single PropLine key (PROPLINE_API_KEY). Locations only go into session state.
    from deploy_info_v61 import odds_key_entries
    try:
        return odds_key_entries(st.secrets)
    except Exception:
        return []


_np_live_quotes=pd.DataFrame()
_np_live_error=None
_np_live_warnings=[]
_np_feed_status={'state':'missing_key','quotes':0}
_np_key_entries=np_odds_key_entries()
_np_key_pool=np_odds_key_pool()
_np_key_pool.set_entries(_np_key_entries)
_np_key=np_api_key()
_np_key_misconfigured = _np_key is not None and not isinstance(_np_key, str)
if _np_key_pool.has_keys():
    _np_key=_np_key_pool.first_value()
    st.session_state['v61_odds_key_where']=_np_key_entries[0].get('where')
elif _np_key_misconfigured:
    pass  # handled below as configuration error
def np_extra_keys():
    # V6.1 odds board: optional SGO_API_KEY = SportsGameOdds game lines (PropLine has no backup key).
    # Locations only are kept in session state; values stay in this rerun's locals.
    from deploy_info_v61 import find_extra_keys
    try:
        return find_extra_keys(st.secrets,primary=_np_key if isinstance(_np_key,str) else '')
    except Exception:
        return {'backup':None,'sgo':None,'other':[]}
_np_extra_keys=np_extra_keys()
try:   # names only, never values: shown when no odds key was recognised
    from deploy_info_v61 import missing_key_help as _np_mkh
    _np_key_help='' if (_np_key_pool.has_keys() or _np_key) else _np_mkh(st.secrets)
except Exception:
    _np_key_help=''
def np_odds_regions():
    # V6.8: PropLine returns every book on the plan in one request. Optional PROPLINE_BOOKMAKERS secret (comma-separated
    # PropLine book keys, not a credential) narrows the books; the cost is 1 request either way.
    import odds_board_v61 as _ob
    try:
        bk = st.secrets.get('PROPLINE_BOOKMAKERS')
    except Exception:
        bk = None
    try:
        return _ob.scope_token(_ob.feed_scope(bookmakers_secret=bk))
    except Exception:
        return _ob.scope_token(_ob.feed_scope())
_np_regions=np_odds_regions()
try:   # V6.1: deploy freshness + key location (never the value) in the sidebar
    import deploy_info_v61 as _np_deploy
    _np_sidebar_status.caption(_np_deploy.sidebar_caption(_np_deploy.build_stamp(),st.session_state.get('v61_odds_key_where'),_np_extra_keys))
except Exception:
    pass
if _np_key_misconfigured and not _np_key_pool.has_keys():
    _np_feed_status={'state':'configuration','quotes':0}
    _np_key=''
if _np_key:
    try:
        st.session_state.pop('v61_odds_failover',None)
        _np_live_quotes,_np_live_warnings=np_live_odds_cached(_np_key,_np_regions,'player_goal_scorer_anytime',key_pool=_np_key_pool)
        if 'injf' in globals() and '_np_injured' in globals():
            _np_live_quotes=injf.filter_quotes(_np_live_quotes,_np_injured)
        _np_feed_status=dict(_np_live_quotes.attrs.get('feed_status') or {})
        if _np_feed_status.get('key_line'):
            st.session_state['v61_odds_failover']=_np_feed_status['key_line']
    except (OddsFeedError,ValueError,KeyError,TypeError) as _exc:
        _np_live_error=str(_exc)
        _np_feed_status=dict(getattr(_exc,'status',{}) or {},state=getattr(_exc,'code','malformed'))
    except Exception as _exc:  # V6.1: any other provider/cache failure = no live prices, never a dead page
        _np_live_quotes,_np_live_warnings=pd.DataFrame(),[]
        _np_live_error=f'Odds feed unavailable ({type(_exc).__name__}).'
        _np_feed_status={'state':'network','quotes':0}
_np_csv_quotes=st.session_state.get('playbook_odds_data')
_np_source=st.session_state.get('v46_source','Automatic API')
_np_frames=[]
_np_quote_origins=[]
if _np_source in ('Automatic API','Combine both') and not _np_live_quotes.empty:
    _np_frames.append(_np_live_quotes)
    _np_quote_origins.extend(['provider']*len(_np_live_quotes))
if _np_source in ('Uploaded CSV','Combine both') and isinstance(_np_csv_quotes,pd.DataFrame) and not _np_csv_quotes.empty:
    _np_csv_filtered=injf.filter_quotes(_np_csv_quotes,_np_injured) if ('injf' in globals() and '_np_injured' in globals()) else _np_csv_quotes
    if not _np_csv_filtered.empty:
        _np_frames.append(_np_csv_filtered)
        _np_quote_origins.extend(['csv']*len(_np_csv_filtered))
_np_shared_quotes=pd.concat(_np_frames,ignore_index=True) if _np_frames else pd.DataFrame()
# EdgeLab-only provenance copy; shared/export quote schema remains unchanged.
_np_edge_quotes=_np_shared_quotes.assign(_quote_origin=_np_quote_origins) if _np_frames else pd.DataFrame()
_np_shared_clean=pd.DataFrame()
_np_shared_discrepancies=pd.DataFrame()
_np_shared_error=None
if not _np_shared_quotes.empty:
    try:
        _np_shared_clean,_np_shared_discrepancies=compare_odds(_np_shared_quotes)   # V7.9: content-memoized (playbook_odds)
    except (ValueError,KeyError,TypeError) as _exc:
        _np_shared_error=str(_exc)
    except Exception as _exc:  # V6.1: never let the price comparison take the page down
        _np_shared_error=f'Price comparison unavailable ({type(_exc).__name__}).'

# V5.9: Projected scorers (odds) - one shared data load for Home + Odds. Source order: the PropLine quotes above (same
# 30-min cache, no extra requests) -> free ESPN DraftKings props (cached 30 min) -> empty state. Odds only, never the model.
@st.cache_data(ttl=1800,show_spinner=False, max_entries=16)
def _np_espn_scorer_quotes_raw(day, idx):
    return oddsc.fetch_espn(day, idx)

def np_espn_scorer_quotes(day, idx):
    quotes, errs = _np_espn_scorer_quotes_raw(day, idx)
    return injf.filter_records(quotes, _np_injured), errs

# V6.2 odds board: free ESPN DraftKings game lines (one scoreboard request, 30 min), used by the board only when the
# keyed feeds return no game line. Errors raise inside the cached body so they are not cached for 30 minutes.
@st.cache_data(ttl=1800,show_spinner=False, max_entries=8)
def _np_espn_lines_ok(day):
    import odds_board_v61 as _ob
    frame,err=_ob.fetch_espn_lines(day)
    if err:
        raise RuntimeError(err)
    return frame

def np_espn_lines(day):
    try:
        return _np_espn_lines_ok(day),None
    except RuntimeError as exc:
        return pd.DataFrame(),str(exc)

_np_odds_scorers=None
if np_flags.show_odds_scorers(st.secrets):
    try:
        _os_games=(np_snapshot or {}).get('games') or []
        _os_rank=list((np_snapshot or {}).get('rankings') or [])
        try:
            import jersey_v61 as _os_jy, odds_board_v61 as _os_ob
            _os_g=_os_games or _os_ob.games_from_quotes(_np_live_quotes,np_day)
            _os_teams=sorted({str(g.get(k) or '').upper() for g in (_os_g or []) for k in ('Away','Home') if g.get(k)})
            if _os_teams:
                _os_rmaps=v55_roster_records_cached(tuple(_os_teams))[0]
                if _os_rmaps:
                    _os_rank=_os_jy.merge_roster_records(_os_rank,_os_rmaps)
        except Exception:
            pass
        _np_odds_scorers=injf.filter_odds_scorers(
            oddsc.load(np_day,_os_games,_os_rank,
                       _np_live_quotes,np_espn_scorer_quotes),
            _np_injured)
    except Exception:  # never break Home / Odds
        _np_odds_scorers=None
# V6.0: First Goal Intelligence (firstgoal_v60) - separate market board for Prediction Models + Research. Only with
# PROPLINE_API_KEY; tonight's events only; cached 30 min like the anytime feed (1 PropLine request per refresh).
@st.cache_data(ttl=1800,show_spinner=False, max_entries=8)
def np_firstgoal_cached(api_key, day, _games, _rankings, sig, pool_id=''):
    import propline_api_v68 as _pl
    pool = np_odds_key_pool() if pool_id else None
    # A failed refresh returns a cached, explicit error instead of repeatedly
    # hitting the provider when a user switches tabs. Same 30-minute cadence.
    try:
        return fgv.fetch_board(api_key, day, _games, _rankings, key_pool=pool, budget=_pl.APP_BUDGET)
    except (OddsFeedError,ValueError,KeyError,TypeError) as exc:
        return {'_refresh_error':str(exc)}
    except Exception as exc:
        return {'_refresh_error':type(exc).__name__}

_np_firstgoal=None
_np_firstgoal_error=None
if _np_key and _np_startup.needs_firstgoal(_np_render_tabs):
    try:
        _np_firstgoal=np_firstgoal_cached(_np_key,np_day,(np_snapshot or {}).get('games') or [],(np_snapshot or {}).get('rankings') or [],
                                          len((np_snapshot or {}).get('games') or []),
                                          _np_key_pool.cache_id() if _np_key_pool.has_keys() else '')
        if _np_firstgoal and _np_firstgoal.get('_refresh_error'):
            _np_firstgoal_error=_np_firstgoal['_refresh_error']
            _np_firstgoal=None
        elif _np_firstgoal:
            _np_firstgoal=injf.filter_firstgoal(_np_firstgoal,_np_injured)
    except (OddsFeedError,ValueError,KeyError,TypeError) as _exc:
        _np_firstgoal_error=str(_exc)
    except Exception as _exc:  # never break the app
        _np_firstgoal_error=type(_exc).__name__
elif not _np_key:
    _np_firstgoal_error='No PROPLINE_API_KEY in Streamlit secrets: first-goal prices are not loaded (no demo prices are shown).'
# V6.1 white-screen hardening: every tab body (and the shared live state) runs inside safe_section, so one failing
# section shows a compact warning and the other tabs still render. Some tabs publish names that later tabs read; when a
# tab fails before defining them, these empty/neutral defaults are filled in (setdefault only, so nothing the tab DID
# define is touched, and nothing at all changes when no section fails).
def _np_tab_defaults(name):
    if name == 'live':
        _games = [g for g in ((np_snapshot or {}).get('games') or []) if isinstance(g, dict)]
        return {'_v56_games': mc.slate_games(_games), '_v56_rows': [], '_v56_priors': {}, '_v56_scores': {}, '_v56_scores_err': 'unavailable',
                '_v56_pbp': {}, '_v56_pollers': {}, '_v56_situ': None, '_v56_results': [], '_v56_by_key': {}, '_v56_live_n': 0,
                '_v56_mem': st.session_state.setdefault('v56_rank_mem', {}),
                'v56_collect': lambda force=False, scores=None: ({}, {}), 'v56_slate_results': lambda *a, **k: [],
                'v56_model': lambda game, use_form=False: None, 'v56_updated': lambda gid: None,
                'v56_pbp_due': lambda scores=None, now=None: (), '_v56_pbp_due0': (), '_v56_pbp_live0': (), '_v56_go_live': False}
    if name == 'home':
        _games = [g for g in ((np_snapshot or {}).get('games') or []) if isinstance(g, dict)]
        return {'np_games': _games, 'np_ranked': st.session_state.get('signals_ranked'), 'np_ready': False,
                '_home_targets': [], '_home_leaders': {}, '_trk_badges': None, '_v5_st': {}}
    if name == 'research':
        from home_leaders_v52 import TEAM_NAMES as _tn   # identical to the dict tabs/research.py defines last
        return {'_TEAM_NAMES': dict(_tn)}
    return {}


def np_run_section(name, label):
    with safe_section(label) as _sec:
        run_tab(name, globals())
    if _sec.failed is not None:
        try:
            for _k, _v in _np_tab_defaults(name).items():
                globals().setdefault(_k, _v)
        except Exception:   # defaults are best effort; later tabs are wrapped too
            pass


def np_run_tab(name, label):
    if name not in _np_render_tabs:
        return
    np_run_section(name, f'The {label} tab')
    with safe_section(f'{label} footer'):
        app_footer.render(st)  # audit P1.7d: shared footer on every tab


# V5.8: the Track Record tab may be hidden; Home still runs for the tracker/DB/auto-save.
# V5.8: rankings 'Starting goalie' / 'Goalie adjustment' read the same starter source as the model
with safe_section('Starting goalie columns'):
    if st.session_state.get('signals_day')==np_day and 'signals_ranked' in st.session_state:
        st.session_state['signals_ranked']=np_goalie_columns(st.session_state['signals_ranked'],np_day,
            np_snapshot['games'] if np_snapshot is not None else schedule_cached(np_day))
np_run_section('live', 'Live scores and next-goal data')  # V5.6: shared live state (scores, PBP, next-goal model) for Home, Matchup Center and the new tabs
# V5.8: one scorer record per slate date from the same polled play-by-play (a new date starts empty).
with safe_section('Scored tonight record'):
    sctn.for_slate(st.session_state, np_day, sctn.from_pbp(_v56_pbp, np_day, demo=bool(_V56_DIR)))

def np_scorer_signature(rec):
    return tuple(sorted((p, r['goals']) for p, r in ((rec or {}).get('players') or {}).items()))

# V6.1 fix: a session opened before puck drop had NO live timer (run_every was decided when no game was live), so goals,
# scored-tonight badges and the live panels stayed empty until a manual reload or the 30-minute timer. While a slate game
# is still to go live, a light watcher (60 s; score feed cached 25 s) reruns the page once, the moment one does.
_np_watch_go_live = bool(not _v56_live_n and globals().get('_v56_go_live'))

def np_go_live_changed():
    try:
        _due = v56_pbp_due(v56_scores_cached(np_day)[0])
        if _due != _v56_pbp_due0:
            return True
        _pbp, _ = v56_collect(False)
        return tuple(sorted(g for g, v in _pbp.items() if ng.phase(v) in ('live', 'shootout'))) != _v56_pbp_live0
    except Exception:
        return False

@st.fragment(run_every=('45s' if _v56_live_n else '60s' if _np_watch_go_live else None))
@safe_section('Scored tonight ticker')   # V6.1: st.rerun() inside still propagates (control flow is never caught)
def np_scorer_watch():
    """Header chip; while a game is live it re-polls PBP (cached ~25 s) and reruns the app only when a new goal lands."""
    rec = st.session_state.get(sctn.STATE_KEY)
    if _np_watch_go_live and np_go_live_changed():
        st.rerun()
    if _v56_live_n:
        _pbp = None
        try:
            _pbp, _ = v56_collect(False)
            fresh = sctn.from_pbp(_pbp, np_day, demo=bool(_V56_DIR))
        except Exception:
            fresh = rec
        if fresh is not None and np_scorer_signature(fresh) != np_scorer_signature(rec):
            sctn.for_slate(st.session_state, np_day, fresh)
            st.rerun()
        # V5.9 parlay tracker: same poll, same fragment; also rerun Home when a game enters OT/SO or ends (legs go dead).
        _pt_prev = st.session_state.get('v59_pt_phase')
        if _pbp is not None and _pt_prev is not None and ptrack.phase_signature(_pbp) != _pt_prev:
            st.session_state['v59_pt_phase'] = ptrack.phase_signature(_pbp)
            st.rerun()
    chip = sctn.ticker(rec)
    if chip:
        st._st.markdown(v5.inline(chip, 'v58-sc'), unsafe_allow_html=True)

with _np_scorer_slot:
    np_scorer_watch()

def np_tracker():
    """V5.4: open the prediction tracker store; None (with the reason) if the filesystem refuses."""
    try:
        return trk.connect(), None
    except Exception as exc:  # read-only or unavailable filesystem
        return None, f'{type(exc).__name__}: {exc}'

def np_track_state():
    conn, err = np_tracker()
    if conn is None:
        return None, [], pd.DataFrame(), err
    try:
        evals = trk.history(conn)
        return conn, evals, trk.player_records(evals), None
    except Exception as exc:
        return conn, [], pd.DataFrame(), f'{type(exc).__name__}: {exc}'

with np_home_tab:
    np_run_tab('home', 'Home')  # V6.1: tab body + shared footer, each in safe_section

with np_odds_tab:
    np_run_tab('odds', 'Odds')  # V6.1: tab body + shared footer, each in safe_section

with np_research_tab:
    np_run_tab('research', 'Research')  # V6.1: tab body + shared footer, each in safe_section
# The Numbers tab used to get this constant from the always-rendered Research tab.
if '_TEAM_NAMES' not in globals():
    globals().update(_np_tab_defaults('research'))

with np_mc_tab:
    np_run_tab('matchup', 'Matchup Center')  # V6.1: tab body + shared footer, each in safe_section

with np_edgelab_tab:
    np_run_tab('edgelab', 'EdgeLab')  # V6.1: tab body + shared footer, each in safe_section

if np_track_tab is not None:  # V5.8: hidden unless FEATURE_TRACK_RECORD is on
    with np_track_tab:
        np_run_tab('track', 'Track Record')  # V6.1: tab body + shared footer, each in safe_section

with np_nextgoal_tab:
    np_run_tab('nextgoal', 'Live Next Goal')  # V6.1: tab body + shared footer, each in safe_section

with np_edgeflags_tab:
    np_run_tab('edgeflags', 'Edge Flags')  # V6.1: tab body + shared footer, each in safe_section

with np_storylines_tab:
    np_run_tab('storylines', 'Storylines')  # V6.1: tab body + shared footer, each in safe_section

# Render Numbers after its context producers, without changing the visible tab order.
if getattr(globals().get('_sl_job'), 'running', False):
    st.session_state['_np_numbers_story_wait'] = _sl_key
else:
    st.session_state.pop('_np_numbers_story_wait', None)
with np_numbers_tab:
    np_run_tab('numbers', 'Numbers')  # V6.1: tab body + shared footer, each in safe_section

with np_predmodels_tab:  # V5.9: model vs NP leaderboard vs experimental blend (prediction_models_v59)
    np_run_tab('predmodels', 'Prediction Models')  # V6.1: tab body + shared footer, each in safe_section


with _np_tab_map['📋 Slate Intelligence']:
    np_run_tab('slate_intelligence', 'Slate Intelligence')

with _np_tab_map['🥅 Zero Goal Skaters']:
    np_run_tab('zero_goal_skaters', 'Zero Goal Skaters')

with _np_tab_map['🔬 Scouting Reports']:
    np_run_tab('scouting', 'Scouting Reports')

# V7.4 memory guard: this run's page is already sent. Drop the script-level data that no fragment, callback or helper can
# still reach, so an open, reloaded or recently closed browser tab no longer pins ~26 MB of it (memory_guard_v74).
try:
    import memory_guard_v74 as _np_memguard
    _np_memguard.end_of_run(globals())
except Exception:   # never let the cleanup break a finished page
    pass


