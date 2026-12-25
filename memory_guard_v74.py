"""V7.4 memory guard: stop every browser session from pinning a full copy of the page's data in RAM.

Measured on Streamlit 1.66 (see test_v74_memory_bounds.py for the regression checks):

* Streamlit runs app.py in a fresh `__main__` namespace on every rerun. The fragments (`st.fragment`) and widget callbacks
  defined by the script keep that namespace alive through their `__globals__` for as long as the session lives, and a
  closed or reloaded tab's session is kept for at least 2 more minutes (up to 128 of them). One namespace held about 26 MB
  of plain Python data (three copies of the matchup intel, injuries, the snapshot, odds board frames, the live model...),
  so every open, reloaded or recently closed tab cost roughly 40-60 MB of RSS and the container hit its memory cap.
* Nothing that runs after the script needs that data except what those functions name. `release_unreferenced` drops
  the script-level DATA names that no function defined by the script refers to (by name, or as a string constant such as
  `globals().get('_v56_results')`). Functions, classes, modules, and every name a function can still reach are kept, so
  fragments, callbacks and the background jobs behave exactly as before; the page that was already sent is unchanged.
* `trim_heap` hands freed C heap pages back to the OS (glibc `malloc_trim`), so the RSS falls after a heavy rerun instead
  of staying at its high-water mark. No-op where glibc is not available.
"""
import gc
import types

_KEEP_TYPES = (types.ModuleType, type)


def _unwrap(obj, depth=0):
    """Python functions reachable from a callable: decorators (__wrapped__), st.cache_* wrappers, bound methods,
    functools.partial and closure cells."""
    if depth > 6 or obj is None:
        return []
    if isinstance(obj, types.FunctionType):
        out = [obj]
        for cell in obj.__closure__ or ():
            try:
                c = cell.cell_contents
            except ValueError:
                continue
            if callable(c) and not isinstance(c, _KEEP_TYPES):
                out += _unwrap(c, depth + 1)
        w = getattr(obj, '__wrapped__', None)
        if w is not None and w is not obj:
            out += _unwrap(w, depth + 1)
        return out
    out = []
    for attr in ('__wrapped__', '__func__', 'func', '_func'):
        try:
            w = getattr(obj, attr, None)
        except Exception:
            w = None
        if w is not None and w is not obj and callable(w):
            out += _unwrap(w, depth + 1)
    info = getattr(obj, '_info', None)   # streamlit CachedFunc keeps the user function on ._info.func
    if info is not None and callable(getattr(info, 'func', None)):
        out += _unwrap(info.func, depth + 1)
    return out


def _code_names(code, names, seen):
    if id(code) in seen:
        return
    seen.add(id(code))
    names.update(code.co_names)
    names.update(code.co_freevars)
    for c in code.co_consts:
        if isinstance(c, types.CodeType):
            _code_names(c, names, seen)
        elif isinstance(c, str) and c.isidentifier():
            names.add(c)          # globals().get('name') / getattr-by-string lookups
        elif isinstance(c, tuple):
            names.update(x for x in c if isinstance(x, str) and x.isidentifier())


# Functions that can run AFTER the script finished, i.e. against this run's namespace: fragments (they rerun alone on a
# timer or interaction), widget callbacks (they run before the next rerun) and functions handed to background threads.
# test_v74_memory_bounds.py fails if app.py or tabs/*.py gains a fragment / callback / background submit not listed here;
# fragments registered this run and widget callbacks are also picked up automatically (best effort, see _live_roots).
ROOTS = (
    'np_scorer_watch', 'np_rank_poll', '_history_status_poll', '_history_status_body', 'history_status', 'historical_cached', 'history_executor',
    '_mc_open', '_mc_back',
    '_ng_refresh', '_ng_set', '_ng_step', '_ng_play', '_pause', '_ng_live_fragment', '_ng_panels', '_ng_strip_body', '_ng_demo_body',
    '_num_shift', '_num_goto', '_num_from_input', '_num_apply',
    '_sl_reset_groups', '_sl_build', 'np_storylines_view',
    '_dash_live_fragment',   # V7.9: Zero Goal Skaters' 30 s live board fragment (tabs/zero_goal_skaters.py)
)


def _callables_in(value, depth=0):
    """Callables stored directly in a kept value (e.g. a dict of lambdas)."""
    if callable(value) and not isinstance(value, _KEEP_TYPES):
        return [value]
    if depth < 2 and isinstance(value, dict):
        return [c for v in list(value.values()) for c in _callables_in(v, depth + 1)]
    if depth < 2 and isinstance(value, (list, tuple)):
        return [c for v in value for c in _callables_in(v, depth + 1)]
    return []


def _live_roots():
    """Fragments registered in this session and its widget callbacks (Streamlit internals; empty if unavailable)."""
    out = []
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        ctx = get_script_run_ctx()
        if ctx is None:
            return out
        frags = getattr(getattr(ctx, 'fragment_storage', None), '_fragments', None) or {}
        out += list(frags.values())
        state = getattr(getattr(ctx, 'session_state', None), '_state', None)
        for attr in ('_old_state', '_new_session_state'):   # functions kept in session_state (e.g. AppTest format_func)
            for v in list((getattr(state, attr, None) or {}).values()):
                out += _callables_in(v)
        meta = getattr(getattr(state, '_new_widget_state', None), 'widget_metadata', None) or {}
        for m in list(meta.values()):   # callback plus the (de)serializers, which close over format_func lambdas
            try:
                vals = list(vars(m).values())
            except TypeError:
                vals = [getattr(m, a, None) for a in getattr(type(m), '__slots__', ()) or ('callback', 'deserializer', 'serializer')]
            out += [v for v in vals if callable(v) and not isinstance(v, _KEEP_TYPES)]
    except Exception:
        pass
    return out


def referenced_names(ns, roots=ROOTS, extra=()):
    """Every global name of ns that the root functions (and whatever they call, transitively) can look up."""
    names, seen_code, seen_fn = set(), set(), set()
    todo = [r for r in roots if r in ns]
    names.update(todo)
    objs = list(extra)
    done = set()
    while todo or objs:
        while todo:
            n = todo.pop()
            if n in done:
                continue
            done.add(n)
            objs += _callables_in(ns.get(n))
        while objs:
            for fn in _unwrap(objs.pop()):
                if id(fn) in seen_fn:
                    continue
                seen_fn.add(id(fn))
                if fn.__globals__ is not ns:
                    continue        # library function: it looks names up in its own module
                found = set()
                _code_names(fn.__code__, found, seen_code)
                for d in (fn.__defaults__ or ()) + tuple((fn.__kwdefaults__ or {}).values()):
                    objs += _callables_in(d)
                found -= names
                names.update(found)
                todo += [x for x in found if x in ns]
    return names


def release_unreferenced(ns, keep=(), roots=ROOTS, extra=()):
    """Delete the data names in ns (a finished script run's globals) that no root can reach. Returns the names."""
    refs = referenced_names(ns, roots, extra)
    keep = set(keep)
    dropped = []
    for k, v in list(ns.items()):
        if k.startswith('__') or k in refs or k in keep:
            continue
        if isinstance(v, _KEEP_TYPES) or callable(v) or v is None or isinstance(v, (bool, int, float)):
            continue
        del ns[k]
        dropped.append(k)
    return dropped


def trim_heap():
    """Return free heap memory to the OS (glibc). True when malloc_trim ran."""
    try:
        import ctypes
        libc = ctypes.CDLL('libc.so.6')
        libc.malloc_trim(0)
        return True
    except Exception:
        return False


def _registry():
    """Process-wide {session_id: (namespace, thread)} of script runs that have not been cleaned up yet. Kept on a
    sys.modules entry so it survives app.py's stale-module guard re-importing this file after a deploy."""
    import sys
    reg = sys.modules.get('_np_memguard_runs')
    if reg is None:
        import threading
        reg = sys.modules['_np_memguard_runs'] = types.ModuleType('_np_memguard_runs')
        reg.runs, reg.lock = {}, threading.Lock()
    return reg


def _session_id():
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        ctx = get_script_run_ctx()
        return getattr(ctx, 'session_id', None) if ctx is not None else None
    except Exception:
        return None


def sweep(current_sid=None):
    """Clean up runs that can no longer be executing: an older run of the current session (a new full run has
    started) or any run whose script thread has ended (finished, stopped by a reload/close, or interrupted).
    Returns the number of namespaces cleaned."""
    reg = _registry()
    todo = []
    with reg.lock:
        for sid, (ns, th) in list(reg.runs.items()):
            if sid == current_sid or not th.is_alive():
                todo.append(ns)
                del reg.runs[sid]
    for ns in todo:
        try:
            release_unreferenced(ns)
        except Exception:
            pass
    return len(todo)


def begin_of_run(ns):
    """Called near the top of app.py: an interrupted earlier run (a reload or new interaction stopped it before
    end_of_run) would otherwise pin its whole namespace (snapshot, frames, intel...) for the life of the session.
    Clean those, then register this run so it is cleaned even if it never reaches the end either."""
    import threading
    sid = _session_id()
    cleaned = sweep(sid)
    if sid is not None:
        reg = _registry()
        with reg.lock:
            reg.runs[sid] = (ns, threading.current_thread())
    LAST_RUN.update(begin_cleaned=cleaned)
    return cleaned


def end_of_run(ns, keep=()):
    """Called as the last statement of app.py: drop unreachable data, collect it, give the pages back."""
    sid = _session_id()
    if sid is not None:
        reg = _registry()
        with reg.lock:
            if reg.runs.get(sid, (None,))[0] is ns:
                del reg.runs[sid]
    dropped = release_unreferenced(ns, keep, extra=_live_roots())
    swept = sweep()
    gc.collect()
    LAST_RUN.update(dropped=len(dropped), kept=len(ns), swept=swept, trimmed=trim_heap())
    return dropped


LAST_RUN = {}   # stats of the most recent begin/end_of_run in this process (diagnostics / tests)

