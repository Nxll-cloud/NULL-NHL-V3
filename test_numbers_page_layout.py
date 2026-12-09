"""Exercise the real Numbers tab with an offline slate and Streamlit widgets."""
from streamlit.testing.v1 import AppTest

_SOURCE = """
import pandas as pd
import streamlit as st
import gem_match_v58 as gmx
import gematria_log_v59 as gemlog
import numbers_v58_ui as numv58
import numboard_v56 as numboard
import ui_theme_v53 as ui
import v55_ui as v5
import venue_v58 as vn
import feature_flags_v58 as np_flags
from numerology_v48 import analyze_game as num_analyze_game, gematria as num_gematria, universal_day as num_universal_day
from player_targets_v49 import slate_targets as num_slate_targets
from safe_section_v61 import safe_callback
from tabs import run_tab

np_day = '2026-11-09'
np_snapshot = dict(games=[{'Away':'EDM', 'Home':'LAK', 'Venue':'Example Arena', 'Start (UTC)':'2026-11-09T23:00:00Z'}])
_TEAM_NAMES = {'EDM':'Edmonton Oilers', 'LAK':'Los Angeles Kings'}
_v56_results = []
SEASON = 20262027
format_game_time = lambda *a: '7 PM'
v55_rosters_cached = lambda team: ({}, None)
v61_births_cached = lambda team, pids: {}
st.session_state['signals_day'] = np_day
st.session_state['signals_ranked'] = pd.DataFrame([
    {'Player':'Connor McDavid', 'Team':'EDM', 'Player ID':8478402, 'Jersey':97, 'V3.2 Adjusted Index':90},
    {'Player':'Leon Draisaitl', 'Team':'EDM', 'Player ID':8477934, 'Jersey':29, 'V3.2 Adjusted Index':80},
    {'Player':'Anze Kopitar', 'Team':'LAK', 'Player ID':8471685, 'Jersey':11, 'V3.2 Adjusted Index':89},
    {'Player':'Trevor Moore', 'Team':'LAK', 'Player ID':8479369, 'Jersey':12, 'V3.2 Adjusted Index':71},
])
run_tab('numbers', globals())
"""


def _app(monkeypatch):
    from datetime import date
    import daily_patterns_v60 as dp
    import feature_flags_v58 as np_flags
    import numbers_injury_v62 as injuries
    import v55_ui as v5

    monkeypatch.setattr(v5, 'html_mode', lambda *a: 'markdown')
    monkeypatch.setattr(dp, 'today_et', lambda: date(2026, 11, 9))
    monkeypatch.setattr(injuries, 'apply', lambda frame: frame)
    monkeypatch.setattr(np_flags, 'show_gem_history', lambda secrets: False)
    return AppTest.from_string(_SOURCE).run()


def _game_board(app):
    return next(m.value for m in app.markdown if '<div class="nbgrid ngrid">' in m.value)


def test_numbers_layout_hierarchy_and_collapsed_reference(monkeypatch):
    app = _app(monkeypatch)
    assert not app.exception
    elements = list(app)
    banner = next(e for e in app.markdown if 'Numerology &amp; Gematria' in e.value)
    universal = next(e for e in app.markdown if 'class="np-day"' in e.value)
    assert 'class="np-day-orb">3<' in universal.value and '11 + 9 + 10' in universal.value
    assert 'Also watch: 1, 9, 10, 11, 21, 30' in universal.value
    board = next(e for e in app.markdown if e.value == _game_board(app))
    daily = next(t for t in app.toggle if t.label == 'Daily pattern filter')
    assert elements.index(banner) < elements.index(universal) < elements.index(daily) < elements.index(board)
    assert not daily.value
    assert 'TOP PICK' in board.value and 'RUNNER-UP' in board.value
    assert 'How to read a row' not in board.value
    by_label = {e.label: e for e in app.expander}
    for label in ('Number Patterns', 'Daily Patterns', 'Life Path overlay & matches',
                  'Date & arena matches', 'How to read player rows'):
        assert elements.index(board) < elements.index(by_label[label])
        assert not by_label[label].proto.expanded


def test_lower_overlay_widgets_and_primary_views_still_interact(monkeypatch):
    app = _app(monkeypatch)
    assert not app.exception
    original = _game_board(app)
    assert not any('A row matches a selected pattern' in c.value for c in app.caption)
    label = lambda t: t.label == 'Daily pattern filter'
    next(t for t in app.toggle if label(t)).set_value(True).run()
    assert not app.exception and _game_board(app) != original
    assert any('Overlay ON' in c.value for c in app.caption)
    next(t for t in app.toggle if t.label.startswith('Show Life Path')).set_value(True).run()
    assert not app.exception and any('Life Path + 1 daily selected' in c.value for c in app.caption)
    next(t for t in app.toggle if t.label.startswith('Show Life Path')).set_value(False).run()
    next(t for t in app.toggle if label(t)).set_value(False).run()
    assert not app.exception and _game_board(app) == original
    app.selectbox(key='v48_view').set_value('Team Numbers').run()
    assert not app.exception and any('Edmonton Oilers' in e.value for e in app.markdown)
    app.selectbox(key='v48_view').set_value('By Game').run()
    assert not app.exception and _game_board(app) == original


def test_projected_pp_badge_does_not_change_numbers_picks(monkeypatch):
    import pp_lineups
    from datetime import datetime, timezone

    baseline = _game_board(_app(monkeypatch))
    game = {'Game ID': 2026020123, 'Away': 'EDM', 'Home': 'LAK', 'Start (UTC)': '2026-11-09T23:00:00Z'}
    projections = pp_lineups.Projections([game], [
        {'game_id': 2026020123, 'team': 'EDM', 'player_id': 8478402,
         'unit': 1, 'updated_at': '2026-11-09T15:00:00Z', 'source': 'Test lineup'},
    ], now=datetime(2026, 11, 9, 16, tzinfo=timezone.utc))
    monkeypatch.setattr(pp_lineups, 'load', lambda *a: projections)
    badges = _game_board(_app(monkeypatch))
    assert badges.count('Projected PP1') == 1
    assert 'Connor McDavid' in badges[:badges.index('Projected PP1')]
    assert [badges.count(m) for m in ('TOP PICK', 'RUNNER-UP')] == [
        baseline.count(m) for m in ('TOP PICK', 'RUNNER-UP')]
