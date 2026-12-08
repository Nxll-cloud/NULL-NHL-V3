"""Exercise the Storylines tab's responsive, collapsed multi-group filter."""
from types import SimpleNamespace

from streamlit.testing.v1 import AppTest


def test_storylines_group_dropdown_preserves_multigroup_search(monkeypatch):
    # Earlier full-app runs may evict and reload local modules.
    import storylines_v58 as sl

    rows = [
        sl.row(group, tag, {'name': player, 'team': 'BOS'}, story=story, detail='')
        for group, tag, player, story in [
            (sl.G_REV, 'REVENGE', 'Filter Revenge', 'Old club matchup'),
            (sl.G_FMR, 'FORMER', 'Filter Former', 'Previous club matchup'),
            (sl.G_BIO, 'BDAY', 'Filter Birthday', 'Birthday tonight'),
            (sl.G_VS, 'VS OPP', 'Filter History', 'Scoring streak'),
            (sl.G_NEWS, 'NEWS', 'Filter News', 'Latest roster news'),
        ]
    ]
    result = dict(rows=rows, feeds_ok=True, built_at='2026-12-07T20:00', n_players=5, sources={}, errors=[])
    job = SimpleNamespace(running=False, error=None, result=result, _t=SimpleNamespace(join=lambda **_: None))
    monkeypatch.setattr(sl, 'job_for', lambda *_, **__: job)
    app = AppTest.from_string("""
import pandas as pd
import streamlit as st
import scorers_tonight_v58 as sctn
import ui_theme_v53 as ui
import v55_ui as v5
from safe_section_v61 import safe_section
from tabs import run_tab

np_day = '2026-12-07'
_v56_games = [{'away': 'BOS', 'home': 'NSH'}]
INTEL_LABELS = ()
with st.tabs(['Storylines'])[0]:
    run_tab('storylines', globals())
""").run()

    def view():
        assert not app.exception
        return next(tab for tab in app.tabs if 'Storylines' in tab.label)

    def table():
        return next(elem.value for elem in view().markdown if 'class="sl-t"' in elem.value)

    tab = view()
    assert not tab.multiselect
    assert len(tab.get('popover')) == 1
    assert 'Filter Revenge' in table() and 'Filter Former' in table() and 'Filter News' in table()

    for i in (1, 3, 4):
        tab.checkbox(key=f'v58_sl_group_{i}').uncheck()
    app.run()
    assert 'Filter Revenge' in table() and 'Filter Birthday' in table()
    assert 'Filter Former' not in table() and 'Filter History' not in table() and 'Filter News' not in table()
    view().text_input(key='v58_sl_q').set_value('birthday').run()
    assert 'Filter Revenge' not in table() and 'Filter Birthday' in table()

    for i in (0, 2):
        view().checkbox(key=f'v58_sl_group_{i}').uncheck()
    app.run()
    assert any('Select at least one group' in elem.value for elem in view().info)
    view().button(key='v58_sl_reset_groups').click().run()
    assert all(view().checkbox(key=f'v58_sl_group_{i}').value for i in range(5))
    assert 'Filter Birthday' in table() and 'Filter Former' not in table()  # Search stays applied.
