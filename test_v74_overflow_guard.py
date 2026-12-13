"""Overflow guard layer (assets/overflow_guard.css): fixture-only CSS checks, no network."""
import re
from pathlib import Path

import v55_ui as v5

CSS = (Path(__file__).resolve().parent / 'assets' / 'overflow_guard.css').read_text()
CONTRAST_MARK = (Path(__file__).resolve().parent / 'assets' / 'v73_theme_contrast.css').read_text().strip()[:60]
BODY = re.sub(r'/\*.*?\*/', '', CSS, flags=re.S)


def _rule(selector):
    """Declaration text of the first top-level or nested rule whose selector list contains `selector`."""
    for m in re.finditer(r'([^{}]+)\{([^{}]*)\}', BODY):
        if selector in [s.strip() for s in m.group(1).split(',')]:
            return m.group(2)
    raise AssertionError(selector)


def test_sanitizer_safe_and_balanced():
    assert not re.search(r'<[/\w!]', CSS)
    assert '>' not in BODY            # no child combinators: st.html / DOMPurify safe
    assert BODY.count('{') == BODY.count('}')


def test_loaded_before_contrast_layer_in_every_theme():
    for theme in ('dark', 'light', 'contrast'):
        css = v5.design_css(theme)
        assert css.count('V7.4 overflow guard') == 1
        assert css.index('V7.4 overflow guard') > css.index('V6.7 responsive readability layer')
        assert css.index('V7.4 overflow guard') < css.index(CONTRAST_MARK)   # contrast layer stays last


def test_page_cannot_scroll_sideways():
    assert 'overflow-x:clip' in _rule('.stApp')
    assert 'overflow-x:hidden' in _rule('[data-testid="stMain"]')


def test_versus_hero_tracks_can_shrink_and_stack_on_tablet():
    assert 'minmax(0,1fr) auto minmax(0,1fr)' in _rule('.v55 .versus')
    assert 'min-width:0' in _rule('.v55 .side') and 'min-width:0' in _rule('.v55 .side h2')
    tablet = re.search(r'@media \(min-width:761px\) and \(max-width:1180px\)\{(.*?)\n\}', BODY, re.S).group(1)
    assert 'flex-direction:column' in tablet and 'flex-direction:column-reverse' in tablet
    assert 'clamp(1.6rem' in tablet


def test_names_break_only_when_a_word_cannot_fit():
    assert 'overflow-wrap:break-word' in _rule('.v55 .fbody h1')
    assert 'overflow-wrap:anywhere' not in BODY
    pm = _rule('.v55 .pm-layout .pm-compact .pmr .nm b')
    assert 'min-width:0' in pm and 'overflow-wrap:break-word' in pm


def test_top_target_name_scales_on_phones_without_dropping_below_readable():
    phone = re.search(r'@media \(max-width:560px\)\{(.*?)\n\}', BODY, re.S).group(1)
    m = re.search(r'font-size:clamp\(([\d.]+)rem,', phone)
    assert m and float(m.group(1)) * 16 >= 24   # display name, far above the 13px floor


def test_no_text_below_the_13px_floor_is_introduced():
    for px in re.findall(r'font-size:\s*(\d+)px', BODY):
        assert int(px) >= 13


def test_live_venue_and_odds_name_are_not_ellipsised_on_phone():
    assert 'white-space:normal' in _rule('.v55 .ngt small.vn')
    assert 'text-overflow:clip' in _rule('.v55 .ngt small.vn')
    phone = re.search(r'@media \(max-width:600px\)\{(.*?)\n\}', BODY, re.S).group(1)
    assert '.v61-obd .obd-l{flex-wrap:wrap}' in phone
    assert 'white-space:normal' in phone and 'text-overflow:clip' in phone
