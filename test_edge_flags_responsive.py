"""Edge Flags card keeps odds and context visible independent of viewport width."""
from pathlib import Path

import v55_ui as ui
import v56_ui as cards


def test_responsive_card_keeps_all_labeled_metrics_and_wraps_long_names():
    row = {'name': 'A Long & Unbroken-Surname', 'team': 'TBL', 'rank': 1, 'pid': 8476453,
           'model_p': 0.232, 'american': 700, 'implied': 0.125, 'edge': 0.107, 'settled': False}
    flag = {'top': row, 'flagged': True, 'other_flags': [dict(row, name='Other Player')]}
    html = cards.edge_card({'away': 'CBJ', 'home': 'TBL'}, flag, [row], '20262027', 'Pregame')
    assert '<div class="efplayer">' in html and 'Long &amp; Unbroken-Surname' in html
    assert '<dl class="efmetrics">' in html
    for label, value in (
        ('Model chance', '23.2%'), ('Opening odds', '+700'), ('Implied chance', '12.5%'), ('Edge', '+10.7 pts')
    ):
        assert f'<dt>{label}</dt>' in html and f'>{value}</dd>' in html
    assert 'Other Player +10.7 pts' in html
    assert 'ngs' not in html  # mobile Next Goal styles hide that class


def test_edge_flags_css_reflows_cards_and_does_not_hide_metrics():
    css = ui.design_css()
    assert 'minmax(min(100%,29rem),1fr)' in css
    assert 'container:ef-card / inline-size' in css
    assert '@container ef-card (max-width:34rem)' in css
    assert '.v55 .efmetrics{grid-template-columns:repeat(2,minmax(0,1fr))}' in css
    assert '.efr .ngs:nth-of-type' not in css
    assert '.efmetric dt{color:var(--mut);font:600 13px/1.3' in css


def test_edge_flags_app_tab_uses_wrapping_controls_and_readable_table(monkeypatch, tmp_path):
    from v54_testkit import run_app, markdown

    app = run_app(monkeypatch, tmp_path)
    assert not app.exception
    tab = next(t for t in app.tabs if t.label == '🚩 Edge Flags')
    assert 'efmetrics' in markdown(tab)
    assert tab.slider(key='v56_ef_min').label == 'Minimum edge (pts)'
    assert tab.selectbox(key='v56_ef_top').label == 'Shooters per game'
    assert tab.toggle(key='v56_ef_sort').value is True
    assert any(exp.label == 'All shooters and odds' for exp in tab.expander)
    assert all('pid' not in element.value.columns for element in tab.dataframe)
    source = Path('tabs/edgeflags.py').read_text()
    assert 'horizontal=True, wrap=True' in source
