"""Numbers tab tablet/phone typography: media queries, 14px minimum, desktop 1280px+ unchanged."""
import re
from pathlib import Path

import numbers_v58_ui as nv
import lifepath_v61 as lp
import ui_theme_v53 as ui
import v55_ui as v5

HERE = Path(__file__).resolve().parent
MOB = HERE / 'assets' / 'mobile.css'


def _top_level_at_rules(css):
    body = re.sub(r'/\*.*?\*/', '', css, flags=re.S).strip()
    depth, top, i = 0, [], 0
    while i < len(body):
        if depth == 0 and body[i] not in ' \n\t':
            top.append(body[i:i + 6])
            j = body.index('{', i)
            depth, i = 1, j + 1
            continue
        depth += body[i] == '{'
        depth -= body[i] == '}'
        i += 1
    return top


def test_mobile_css_has_tablet_numbers_layer_and_stays_sanitizer_safe():
    mob = MOB.read_text()
    assert '<' not in mob
    assert 'max-width:1279.98px' in mob and 'max-width:900px' in mob
    assert 'desktop at 1280px and wider is untouched' in mob
    assert '.v58-num .npr-name' in mob and 'clamp(14px' in mob
    assert '.v58-num .npr-s strong' in mob
    assert 'overflow-x:auto' in mob and 'position:sticky' in mob and 'left:0' in mob
    assert '.v58-num .ngrid' in mob and 'minmax(min(100%,420px),1fr)' in mob
    assert 'grid-template-columns:1fr' in mob
    assert 'min-height:44px' in mob
    # No desktop-min-width rules, and no breakpoint at or above 1280px.
    assert 'min-width:1280' not in mob
    widths = [float(x) for x in re.findall(r'max-width:\s*([0-9.]+)px', mob)]
    assert widths and max(widths) < 1280
    top = _top_level_at_rules(mob)
    assert top and all(t == '@media' for t in top), top
    css = v5.design_css('dark')
    assert 'max-width:1279.98px' in css and '.v58-num .npr-name' in css and 'clamp(14px' in css


def test_injected_numbers_styles_cover_tablets():
    assert 'max-width:1279.98px' in ui.CSS
    assert 'clamp(14px' in ui.CSS and '.np-trow-info b' in ui.CSS
    assert 'max-width:1279.98px' in nv.reference_patterns_html()
    assert 'max-width:900px' in nv.reference_patterns_html()
    assert '@media(max-width:600px)' in nv.reference_patterns_html()
    daily = nv.daily_patterns_html([])
    assert 'max-width:1279.98px' in daily and 'clamp(14px' in daily
    assert '@media(max-width:600px)' in lp.TABLE_STYLE and 'overflow-x:hidden' in lp.TABLE_STYLE
    assert 'max-width:1279.98px' in lp.TABLE_STYLE and 'overflow-x:auto' in lp.TABLE_STYLE
    assert 'font-size:14px' in lp.TABLE_STYLE
