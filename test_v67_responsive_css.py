"""Responsive readability layer (assets/responsive.css): sanitizer-safe, scoped below 1280px, loaded last."""
import re
from pathlib import Path

import v55_ui as v5

CSS = (Path(__file__).resolve().parent / 'assets' / 'responsive.css').read_text()


def _strip(css):
    return re.sub(r'/\*.*?\*/', '', css, flags=re.S)


def _blocks(css):
    """Top-level (prelude, body) pairs."""
    css, out, depth, start, pre = _strip(css), [], 0, 0, ''
    for i, ch in enumerate(css):
        if ch == '{':
            if depth == 0:
                pre, start = css[start:i].strip(), i + 1
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                out.append((pre, css[start:i])); start = i + 1
    return out


def test_sanitizer_safe_and_balanced():
    assert not re.search(r'<[/\w!]', CSS)
    assert CSS.count('{') == CSS.count('}')
    assert len(CSS.encode()) < 100_000


def test_loaded_last_in_design_css():
    css = v5.design_css('dark')
    assert 'V6.7 responsive readability layer' in css
    resp = (Path(__file__).resolve().parent / 'assets' / 'responsive.css').read_text()
    prem = (Path(__file__).resolve().parent / 'assets' / 'v60_premium.css').read_text()
    assert css.index(resp) > css.index(prem) > css.index('V5.8 mobile layer')
    assert v5.design_css('light').count('V6.7 responsive readability layer') == 1


def test_type_floor_and_stacking_live_in_media_queries():
    mq = [p for p, _ in _blocks(CSS) if p.startswith('@media')]
    assert any('max-width:1279.98px' in p for p in mq) and any('max-width:900px' in p for p in mq)
    # No breakpoint reaches desktop (1280px and wider) and nothing sets a desktop min-width.
    for p in mq:
        assert not re.search(r'min-width:\s*(12[89]\d|1[3-9]\d\d)', p)
    floor = ''.join(b for p, b in _blocks(CSS) if 'max-width:1279.98px' in p)
    for sel in ('.np-intel-badges .npb', '.npt-c', '.npt-rule', '.npt-ov', '.vs em',
                '[data-testid="stMarkdownContainer"] td', '[data-testid="stMarkdownContainer"] th',
                'stMultiSelectTagsContainer'):
        assert sel in floor, sel
    assert 'clamp(13px' in floor and 'clamp(14px' in floor
    assert 'flex-wrap:wrap' in CSS and 'repeat(auto-fill,minmax(min(100%,300px),1fr))' in CSS


def test_unscoped_rules_only_prevent_collisions():
    top = [(p, b) for p, b in _blocks(CSS) if not p.startswith('@media')]
    text = ' '.join(p for p, _ in top)
    for p, b in top:
        assert 'font-size' not in b, p      # no desktop font changes
    assert '.np-gk-line' in text and '.np-scroll' in text


def test_scroll_wrapper_has_sticky_first_column():
    assert '.np-scroll{' in CSS and 'overflow-x:auto' in CSS
    assert re.search(r'\.np-scroll th:first-child,\.np-scroll td:first-child\{position:sticky;left:0', CSS)
