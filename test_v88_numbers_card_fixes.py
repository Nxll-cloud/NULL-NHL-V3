"""V8.8 Numbers By Game card fixes: compact Effort tier pill, visible ENG/RED/REV, chart survives Streamlit's SVG stripping,
and the EdgeLab EV Intelligence stylesheet is not dropped by the st.html sanitiser."""
import re
from pathlib import Path

import numbers_chart_v87 as nx
import numbers_v58_ui as ui
import recent_sog as rs
import ev_intelligence_v76 as ev

HERE = Path(__file__).resolve().parent
CSS = (HERE / 'assets' / 'v58.css').read_text()


def G(*shots, goals=None):
    goals = goals or [0] * len(shots)
    return [{'date': f'2026-12-{6 + i:02d}', 'opp': 'BOS', 'home_road': 'H', 'shots': s, 'goals': g}
            for i, (s, g) in enumerate(zip(shots, goals))]


def _p(pid='1'):
    return {'player': 'Test Player', 'player_id': pid, 'team': 'OTT', 'tier': 'hot', 'colour': '#ff7a1a', 'threat': 50,
            'values': {'ordinal_root': 3, 'reduction_root': 3, 'reverse_root': 6}, 'day': [], 'arena_matches': [],
            'team_matches': [], 'matches': 0, 'form': 1.0}


def _pill(h):
    m = re.search(r'<span class="npr-empill em-(\w+)"[^>]*><span class="em-pill">(.*?)</span></span>', h)
    return m.groups() if m else None


def test_effort_pill_tiers_and_thresholds():
    cases = [
        (G(3, 3, 3, 3, 3), 2.5, 'heat', '🔥 Heating Up'),        # +20% and +0.5
        (G(3, 3, 3, 3, 3), 2.6, 'steady', '● Steady'),           # +15%: under +20%
        (G(2, 2, 2, 2, 2), 1.7, 'steady', '● Steady'),           # +17.6% but only +0.3 SOG/G
        (G(2, 2, 2, 2, 2), 2.5, 'cool', '❄ Cooling Off'),        # -20% and -0.5
        (G(2, 2, 2, 2, 2), 2.3, 'steady', '● Steady'),           # -13%
        (G(1, 1), 2.0, 'none', 'No trend'),                      # too few games
        (None, None, 'none', 'No trend'),
    ]
    for games, season, tier, label in cases:
        h = ui.player_row(_p(), recent_sog=games, season_sog=season, show_recent=True)
        assert _pill(h) == (tier, label), (games, season, _pill(h))
        assert rs.compute_effort_meter(games, season)['tier'] == tier
        score = h[h.index('<div class="npr-s">'):]
        assert 'npr-empill' in score                              # pill sits in the score / tier block
        assert 'npr-effort' not in h and 'em-gauge' not in h and 'npr-sog' not in h


def test_effort_pill_absent_when_recent_feature_off():
    assert 'npr-empill' not in ui.player_row(_p())


def test_eng_roots_present_and_not_hidden_by_css():
    h = ui.player_row(_p(), recent_sog=G(1, 2, 3), season_sog=2.0, show_recent=True)
    assert h.count('ENG 3 · RED 3 · REV 6') == 2                   # desktop copy + mobile copy
    assert 'class="npr-roots-d"' in h and 'npr-roots-m' in h
    # the name must not claim the whole line (that pushed team · ENG/RED/REV onto a hidden/second line)
    assert '.v55.v58-num .ngb .npr.npr-trim .npr-nl .npr-name{flex:0 1 auto' in CSS
    wide = CSS[CSS.index('@container numbers-card (min-width:640px)'):]
    wide = wide[:wide.index('\n}')]
    assert 'npr-roots-d' not in wide or 'display:none' not in wide.split('npr-roots-d')[1][:80]
    narrow = CSS[CSS.index('@container numbers-card (max-width:639.98px){'):]
    assert '.npr-roots-m{display:inline' in narrow
    # later V8.8 rules must not force the desktop copy visible on narrow cards (would duplicate it)
    tail = CSS[CSS.index('V8.8 Numbers card fixes'):]
    assert not re.search(r'npr-roots-d\{[^}]*display', tail)


def test_chart_is_data_uri_image_not_inline_svg():
    h = ui.player_row(_p(), recent_sog=G(5, 2, 3, 4, 3, goals=[1, 0, 0, 2, 0]), season_sog=2.22, show_recent=True)
    assert '<svg' not in h                                        # st.html strips inline <svg>
    assert h.count('<img class="nx-svg') == 2
    for svg in nx.decode_chart_images(h):
        assert svg.count('<rect') >= 5 and '⚽ 1G' in svg and '⚽ 2G' in svg
        assert 'stroke-dasharray' in svg and 'Dec 6' in svg and 'BOS' in svg
    assert 'details.npx[open]~.nx-panel{display:block}' in CSS
    assert 'img.nx-svg' in CSS


def test_ev_intelligence_css_survives_sanitizer():
    inner = re.sub(r'</?style>', '', ev.CSS)
    assert not re.search(r'<[\w/!]', inner), 'EV CSS contains a "<" sequence that st.html drops'
    assert '.ev-metrics' in ev.CSS
    assert 'id="ev-pid-' in (HERE / 'ev_intelligence_v76.py').read_text()
