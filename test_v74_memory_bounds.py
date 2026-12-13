"""V7.4 memory limits: per-run namespace cleanup (memory_guard_v74) and bounded caches."""
import ast
import re
import types
from pathlib import Path

import memory_guard_v74 as mg

HERE = Path(__file__).parent


def _ns():
    ns = {'__name__': '__main__'}
    code = '''
import json
big_unused = list(range(10000))
frame_like = {'rows': [1, 2, 3]}
kept_by_fragment = {'x': 1}
kept_by_string = [1, 2]
kept_by_helper = 'abc' * 1000
def helper():
    return kept_by_helper
def np_scorer_watch():
    helper()
    return kept_by_fragment, globals().get('kept_by_string'), json
def unrelated():
    return big_unused, frame_like
'''
    exec(code, ns)
    return ns


def test_release_drops_only_unreachable_data():
    ns = _ns()
    dropped = mg.release_unreferenced(ns)
    assert set(dropped) == {'big_unused', 'frame_like'}
    for name in ('kept_by_fragment', 'kept_by_string', 'kept_by_helper', 'helper', 'np_scorer_watch', 'unrelated', 'json'):
        assert name in ns
    assert ns['np_scorer_watch']() == ({'x': 1}, [1, 2], ns['json'])


def test_decorated_and_callback_roots_are_followed():
    ns = _ns()
    inner = ns['np_scorer_watch']

    def wrapper():
        return inner()
    wrapper.__wrapped__ = inner
    ns['np_scorer_watch'] = wrapper                  # like @st.fragment / @safe_section
    exec('def cb():\n    return frame_like\n', ns)  # a widget callback found at run time
    mg.release_unreferenced(ns, extra=[ns['cb']])
    assert 'kept_by_helper' in ns and 'frame_like' in ns and 'big_unused' not in ns


def test_end_of_run_reports_and_trims(monkeypatch):
    monkeypatch.setattr(mg, '_session_id', lambda: None)
    ns = _ns()
    dropped = mg.end_of_run(ns)
    assert 'big_unused' in dropped and mg.LAST_RUN['dropped'] == len(dropped)
    assert isinstance(mg.trim_heap(), bool)


class _T:
    def __init__(self, alive):
        self.alive = alive

    def is_alive(self):
        return self.alive


def test_interrupted_runs_are_swept(monkeypatch):
    reg = mg._registry()
    reg.runs.clear()
    dead, alive, same = _ns(), _ns(), _ns()
    reg.runs.update({'s-dead': (dead, _T(False)), 's-alive': (alive, _T(True)), 's-me': (same, _T(True))})
    monkeypatch.setattr(mg, '_session_id', lambda: 's-me')
    cur = _ns()
    assert mg.begin_of_run(cur) == 2
    assert 'big_unused' not in dead and 'big_unused' not in same      # stopped run + this session's older run
    assert 'big_unused' in alive                                       # another session still running: untouched
    assert reg.runs['s-me'][0] is cur and 's-alive' in reg.runs and 's-dead' not in reg.runs
    mg.end_of_run(cur)
    assert 's-me' not in reg.runs and 'big_unused' not in cur
    reg.runs.clear()


def _fragment_callback_names(src):
    tree = ast.parse(src)
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in node.decorator_list:
                if 'fragment' in ast.unparse(d):
                    names.add(node.name)
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg in ('on_click', 'on_change') and isinstance(kw.value, ast.Name):
                    names.add(kw.value.id)
            f = node.func
            if isinstance(f, ast.Call) and 'fragment' in ast.unparse(f.func):   # st.fragment(...)(body)
                for a in node.args:
                    for n in ast.walk(a):
                        if isinstance(n, ast.Name) and n.id not in ('safe_section',):
                            names.add(n.id)
            if isinstance(f, ast.Attribute) and f.attr == 'submit' and 'history_executor' in ast.unparse(f.value):
                if node.args and isinstance(node.args[0], ast.Name):
                    names.add(node.args[0].id)
    return names


def test_roots_cover_every_fragment_callback_and_background_job():
    found = set()
    for p in [HERE / 'app.py', *sorted((HERE / 'tabs').glob('*.py'))]:
        src = p.read_text(encoding='utf-8')
        found |= _fragment_callback_names(src)
        found |= set(re.findall(r'job_for\([^,]+,\s*(\w+)', src))
        found |= {m for m in re.findall(r'^(\w+)\s*=\s*st\.fragment\(', src, re.M)}
    missing = sorted(n for n in found if n not in mg.ROOTS and not n.startswith('st'))
    assert not missing, f'add to memory_guard_v74.ROOTS: {missing}'


def test_app_registers_and_cleans_each_run():
    src = (HERE / 'app.py').read_text(encoding='utf-8')
    assert src.index('begin_of_run(globals())') < src.index('import pandas as pd')
    tail = ast.parse(src).body[-1]
    assert isinstance(tail, ast.Try) and 'end_of_run(globals())' in ast.unparse(tail)


def test_every_streamlit_cache_is_bounded():
    for p in [HERE / 'app.py', *sorted((HERE / 'tabs').glob('*.py'))]:
        for m in re.finditer(r'@st\.cache_(data|resource)(\([^)]*\))?\s*\n', p.read_text(encoding='utf-8')):
            assert m.group(2) and 'max_entries' in m.group(2), f'{p.name}: {m.group(0).strip()}'


def test_lru_caches_bounded():
    import auto_signals
    import storyline_v38
    import history_v386
    assert auto_signals.cached_player_profile.cache_info().maxsize <= 256
    assert storyline_v38.cached_log.cache_info().maxsize <= 256
    assert history_v386.season_log.cache_info().maxsize <= 1500


def test_quote_cache_drops_expired_events():
    from odds_feed_cache_v60 import QuoteCache
    now = [0.0]
    qc = QuoteCache(clock=lambda: now[0])
    ok = {'bookmakers': [{'markets': [{'last_update': 'x', 'outcomes': [{'price': -110, 'description': 'A', 'name': 'Yes'}]}]}]}
    for i in range(5):
        qc.event_get(('k', 'us', 'm'), i, lambda: ok)
    assert len(qc.events) == 5
    now[0] = 4000.0                                         # every 30-min entry has expired
    assert qc.event_get(('k', 'us', 'm'), 99, lambda: ok) == ok
    assert list(qc.events) == [('k', 'us', 'm', '99')]
    now[0] = 4001.0
    assert qc.event_get(('k', 'us', 'm'), 99, lambda: {'bad': 1}) == ok   # live entry still served from cache
