"""V7.3: every theme's bars and headers meet WCAG AA contrast (4.5:1)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

import v55_ui as v5

ROOT = Path(__file__).resolve().parent
AA = 4.5

# Solid surfaces each theme must paint with a matching foreground.
# Hero banners stay dark in every theme (by design); body bars follow the theme.
THEME_PAIRS = {
    'dark': {
        'bar': ('#05070f', '#f4f7ff'),
        'bar_muted': ('#05070f', '#97a3c2'),
        'hero': ('#070a16', '#f4f7ff'),
        'hero_sub': ('#070a16', '#c6cee3'),
        'hero_kicker': ('#070a16', '#38e1ff'),
        'sidebar': ('#05070f', '#f4f7ff'),
    },
    'light': {
        'bar': ('#eef2fa', '#0b1226'),
        'bar_muted': ('#eef2fa', '#4a5675'),
        'hero': ('#070a16', '#f4f7ff'),
        'hero_sub': ('#070a16', '#c6cee3'),
        'hero_kicker': ('#070a16', '#38e1ff'),
        'sidebar': ('#ffffff', '#0b1226'),
    },
    'contrast': {
        'bar': ('#000000', '#ffffff'),
        'bar_muted': ('#000000', '#e6e6e6'),
        'hero': ('#000000', '#ffffff'),
        'hero_sub': ('#000000', '#e6e6e6'),
        'hero_kicker': ('#000000', '#00f0ff'),
        'sidebar': ('#000000', '#ffffff'),
    },
}


def _lin(channel):
    c = channel / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color):
    h = hex_color.lstrip('#')
    if len(h) == 3:
        h = ''.join(ch * 2 for ch in h)
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast_ratio(fg, bg):
    lighter, darker = sorted((relative_luminance(fg), relative_luminance(bg)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _decls(block):
    out = {}
    for raw in block.split(';'):
        if ':' not in raw:
            continue
        prop, _, val = raw.strip().partition(':')
        prop, val = prop.strip().lower(), val.strip()
        if prop and val:
            out[prop] = val
    return out


def stapp_vars(css):
    """Last --token assignment on a .stApp or html:has(...) .stApp rule wins."""
    tokens = {}
    for m in re.finditer(r'(?:\.stApp|html:has\([^)]+\)\s+\.stApp)\s*\{([^{}]+)\}', css):
        for prop, val in _decls(m.group(1)).items():
            if prop.startswith('--'):
                tokens[prop] = val.split('!')[0].strip()
    return tokens


def last_rule_decls(css, needle, required=None):
    """Declarations of the last rule whose selector list contains `needle`.
    If `required` is set (a property name), only rules that declare it count."""
    found = None
    for m in re.finditer(r'([^{}]+)\{([^{}]+)\}', css):
        sel = m.group(1)
        if needle in sel:
            decls = _decls(m.group(2))
            if required is None or required in decls:
                found = decls
    return found or {}


def resolve(value, tokens, fallback=None):
    if not value:
        return fallback
    value = value.split('!')[0].strip()
    if value.lower() in ('transparent', 'none', 'inherit', 'currentcolor'):
        return fallback
    m = re.match(r'var\(\s*(--[\w-]+)\s*(?:,\s*([^)]+))?\s*\)', value)
    if m:
        return resolve(tokens.get(m.group(1), m.group(2) or ''), tokens, fallback)
    if re.fullmatch(r'#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})', value):
        if len(value) == 4:
            value = '#' + ''.join(ch * 2 for ch in value[1:])
        return value.lower()
    return fallback


@pytest.mark.parametrize('label,theme', list(v5.THEMES.items()))
def test_theme_token_pairs_meet_aa(label, theme):
    css = v5.design_css(theme)
    tokens = stapp_vars(css)
    pairs = THEME_PAIRS[theme]
    # Tokens the cascade actually exposes
    bg = resolve(tokens.get('--bar-bg') or tokens.get('--v5-bg'), tokens)
    fg = resolve(tokens.get('--bar-fg') or tokens.get('--v5-ink'), tokens)
    assert bg and fg, f'{label}: missing bar tokens {tokens.keys()}'
    assert contrast_ratio(fg, bg) >= AA, f'{label} bar {fg} on {bg} = {contrast_ratio(fg, bg):.2f}'
    for name, (exp_bg, exp_fg) in pairs.items():
        ratio = contrast_ratio(exp_fg, exp_bg)
        assert ratio >= AA, f'{label} {name}: {exp_fg} on {exp_bg} is {ratio:.2f}'
        assert contrast_ratio(exp_fg, exp_bg) >= 4.5


@pytest.mark.parametrize('theme', list(v5.THEMES.values()))
def test_header_and_bars_set_background_and_foreground(theme):
    css = v5.design_css(theme)
    tokens = stapp_vars(css)
    layer = (ROOT / 'assets' / 'v73_theme_contrast.css').read_text(encoding='utf-8')
    assert layer in css and css.rstrip().endswith(layer.rstrip())
    hdr_bg = (last_rule_decls(css, 'stHeader', required='background-color') or last_rule_decls(css, 'stHeader', required='background'))
    assert hdr_bg, f'{theme}: no stHeader background rule'
    assert 'transparent' not in (hdr_bg.get('background') or '') and 'transparent' not in (hdr_bg.get('background-color') or '')

    header = last_rule_decls(css, 'stHeader', required='background-color') or last_rule_decls(css, 'stHeader', required='background')
    # The combined header rule in the last layer sets both.
    bg = resolve(header.get('background-color') or header.get('background'), tokens)
    # color may live on a later companion rule; fall back to --bar-fg
    color_rule = last_rule_decls(css, '[data-testid="stHeader"] p') or last_rule_decls(css, 'stToolbar"] button')
    fg = resolve(header.get('color') or color_rule.get('color') or tokens.get('--bar-fg'), tokens)
    assert bg and fg, f'{theme} header missing pair: {header}'
    assert contrast_ratio(fg, bg) >= AA, f'{theme} header {fg} on {bg} = {contrast_ratio(fg, bg):.2f}'

    title = last_rule_decls(css, 'th-title', required='color')
    hero_fg = resolve(title.get('color') or tokens.get('--hero-fg'), tokens, '#f4f7ff')
    hero_bg = resolve(tokens.get('--hero-bg'), tokens, '#070a16' if theme != 'contrast' else '#000000')
    assert contrast_ratio(hero_fg, hero_bg) >= AA, f'{theme} tab hero title {hero_fg} on {hero_bg}'
    assert '!important' in (title.get('color') or ''), f'{theme} hero title must beat h2 !important'


@pytest.mark.parametrize('theme', list(v5.THEMES.values()))
def test_contrast_layer_covers_the_other_bars(theme):
    css = v5.design_css(theme)
    for needle in (
        'stSidebarHeader', 'stToolbar', 'role="tablist"', 'stExpander"] summary',
        'num-lp th', 'stDataFrame"] thead th', '.v55 .foot', '.v55 .sh h3', '.v55 .kp',
        'th-title', 'hero-kicker', 'stHeader"] svg',
    ):
        assert needle in css, f'{theme} missing contrast rule for {needle}'
    # Document color-scheme follows the app theme, not only Streamlit base / OS.
    if theme == 'light':
        assert 'color-scheme:light' in css
        assert 'data-theme=light' in css
    else:
        assert 'color-scheme:dark' in css


def test_light_hero_title_is_not_dark_on_dark():
    """Regression: Light theme used to force h2 to #0b1226 !important on the dark tab hero (1.06:1)."""
    css = v5.design_css('light')
    title = last_rule_decls(css, 'th-title', required='color')
    tokens = stapp_vars(css)
    fg = resolve(title.get('color'), tokens)
    assert fg and contrast_ratio(fg, '#070a16') >= AA
    assert contrast_ratio('#0b1226', '#070a16') < 2  # the old pair stays a fail, for the record


def test_broken_pairs_are_below_aa():
    assert contrast_ratio('#0b1226', '#0a0f1c') < 2
    assert contrast_ratio('#ffffff', '#ffffff') == pytest.approx(1.0)

def test_contrast_selected_tab_is_dark_on_white():
    """High contrast paints the selected tab as a white pill; type must stay black."""
    css = v5.design_css('contrast')
    rule = last_rule_decls(css, 'data-theme=contrast', required='color')
    # Last contrast-scoped color rule for the selected tab is in the final layer.
    found = last_rule_decls(css, '[role="tab"][aria-selected="true"]', required='color')
    fg = resolve(found.get('color'), stapp_vars(css), found.get('color'))
    assert fg in ('#000', '#000000'), found
    assert contrast_ratio('#000000', '#ffffff') >= AA


def test_slate_date_field_and_calendar_pair_native_control_colors():
    for theme in v5.THEMES.values():
        css = v5.design_css(theme)
        for selector in ('[data-testid="stDateInputField"]', '[data-testid="stDateInputCalendar"]'):
            paired = last_rule_decls(css, selector, 'border-color')
            assert paired['background'] == 'var(--control-bg)!important'
            assert paired['color'] == 'var(--control-ink)!important'
        assert '[role="spinbutton"]' in css


def test_tab_scroll_arrows_share_the_active_tab_bar_colors():
    css = v5.design_css('light')
    for target in ('stTabsScrollLeft', 'stTabsScrollRight'):
        rule = last_rule_decls(css, f'[data-testid="{target}"]', 'background')
        assert rule['color'] == 'var(--bar-fg)!important'
        assert 'var(--bar-bg)' in rule['background']
    assert '--tab-fade:to right' in css and '--tab-fade:to left' in css


@pytest.mark.parametrize('theme,background', [('light', '#f4f8ff'), ('contrast', '#000000')])
def test_tab_hero_and_chips_pair_their_own_theme_colors(theme, background):
    css = v5.design_css(theme)
    scope = f'.v55[data-theme="{theme}"] .th'
    colors = last_rule_decls(css, scope, '--hero-fg')
    for token in ('--hero-fg', '--hero-kicker', '--hero-muted'):
        fg = resolve(colors[token], {})
        assert contrast_ratio(fg, background) >= AA
    chips = last_rule_decls(css, scope + ' .cats .chip', 'background')
    assert contrast_ratio(resolve(chips['color'], {}), resolve(chips['background'], {})) >= AA
