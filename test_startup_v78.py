"""Regression tests for snapshot-first startup and its explicit eager rollback."""
from pathlib import Path
import startup_v78 as su


def plan(active):
    labels = list(su.TAB_NAMES)
    return su.tab_plan(labels, [su.TAB_NAMES[x] == active for x in labels])


def test_home_defers_hidden_expensive_tabs_and_first_goal():
    active, needed = plan('home')
    assert active == 'home' and needed == {'home', 'storylines'}
    assert not su.needs_firstgoal(needed)


def test_dependencies_preserve_selected_model_and_odds_inputs():
    assert plan('edgelab') == ('edgelab', {'home','edgelab'})
    assert plan('predmodels') == ('predmodels', {'home','predmodels','numbers','storylines','odds'})
    assert plan('zero_goal_skaters') == ('zero_goal_skaters', {'home','zero_goal_skaters','odds','matchup'})
    assert plan('slate_intelligence') == ('slate_intelligence', {'home','slate_intelligence','odds'})
    assert plan('numbers') == ('numbers', {'home','numbers','storylines'})
    assert su.needs_firstgoal(plan('odds')[1])
    assert su.needs_firstgoal(plan('research')[1])


def test_eager_rollback_and_static_tab_fallback():
    labels = list(su.TAB_NAMES)
    assert su.tab_plan(labels,[None]*len(labels))[1] == set(su.TAB_NAMES.values())
    assert su.tab_plan(labels,[True]+[False]*(len(labels)-1),eager=True)[1] == set(su.TAB_NAMES.values())
    assert su.eager_mode('1') and not su.eager_mode('0')


def test_real_app_lazy_home_and_selected_edgelab(monkeypatch, tmp_path):
    from v54_testkit import run_app, markdown
    app = run_app(monkeypatch,tmp_path,eager_tabs=False)
    assert not app.exception
    assert 'Tonight’s board' in markdown(app)
    assert app.session_state['np_startup_active_tab'] == 'home'
    assert set(app.session_state['np_startup_render_tabs']) == {'home','storylines'}
    assert 'EV Intelligence · Best per game' not in markdown(app)
    assert any(t.label == '🧪 EdgeLab' for t in app.tabs)
    app.session_state[su.PRIMARY_TAB_KEY] = '🧪 EdgeLab'
    app.run()
    assert not app.exception
    assert app.session_state['np_startup_active_tab'] == 'edgelab'
    assert set(app.session_state['np_startup_render_tabs']) == {'home','edgelab'}
    assert 'EV Intelligence · Best per game' in markdown(app)


def test_no_saved_slate_snapshot_panel_renders_on_any_tab(monkeypatch, tmp_path):
    """The 'Saved slate · <date> / Snapshot: ...' startup panel must not appear on any tab."""
    from v54_testkit import run_app, markdown
    app = run_app(monkeypatch,tmp_path,eager_tabs=False)
    for lab in [None]+list(su.TAB_NAMES):
        if lab:
            app.session_state[su.PRIMARY_TAB_KEY] = lab
            app.run()
        assert not app.exception, lab
        md = markdown(app)
        for text in ('Saved slate', 'No saved slate', 'Live odds, goalies and injury information are refreshing',
                     'This schedule is not a current lineup'):
            assert text not in md, (lab, text)
    assert not hasattr(su, 'snapshot_html')
    # The panel was drawn at the start of every rerun and only cleared at the end, so it was
    # visible while each tab switch loaded. Guard the source so it cannot come back mid-run.
    src = (Path(__file__).resolve().parent / 'app.py').read_text()
    assert 'snapshot_html' not in src and '_np_startup_slot' not in src
