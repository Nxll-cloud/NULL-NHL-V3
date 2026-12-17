"""Regression tests for snapshot-first startup and its explicit eager rollback."""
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


def test_snapshot_is_date_scoped_escaped_and_never_claims_live_data():
    snap = {'day':'2026-12-17','updated_at':'2026-12-17T12:00:00Z','games':[
        {'Away':'<script>','Home':'PHI','Start (UTC)':'2026-12-18T00:00:00Z'}]}
    html = su.snapshot_html(snap,'2026-12-17')
    assert '&lt;script&gt; @ PHI' in html and '<script>' not in html
    assert '7:00 PM ET' in html and 'Live odds, goalies and injury information are refreshing' in html
    assert 'No saved slate' in su.snapshot_html(snap,'2026-12-18')
    assert 'No saved slate' in su.snapshot_html(None,'2026-12-17')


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
