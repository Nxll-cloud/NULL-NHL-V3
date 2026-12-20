"""V8.7 Numbers · click-to-expand last-5-games chart (shots on goal + goals) for the trimmed By Game cards.

Display only. Built on the server from the cached ``recent_sog`` game logs (date, opp, home_road, shots, goals) and the
season SOG/G rate; no new requests. The toggle is a native ``<details>``/``<summary>`` element, so it works inside
Streamlit's sanitised HTML (scripts and inline handlers are stripped there) on desktop and mobile.
"""
from __future__ import annotations

import base64
import html as _html
import math
from datetime import date

MON = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


def _e(v):
    return _html.escape('' if v is None else str(v), quote=True)


def _int(v):
    try:
        return max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def short_date(d):
    try:
        x = date.fromisoformat(str(d)[:10])
        return f'{MON[x.month - 1]} {x.day}'
    except (TypeError, ValueError):
        return str(d or '')


def _chart(games, season, mob):
    W, H = (340, 196) if mob else (700, 210)
    L, R, T, B = (22, 8, 34, 40) if mob else (30, 46, 36, 42)
    pw, ph = W - L - R, H - T - B
    shots = [_int(g.get('shots')) for g in games]
    top = max(4, math.ceil(max(shots + [season or 0, 1]) + 1))
    y = lambda v: T + ph - (v / top) * ph
    n = len(games)
    slot = pw / n
    bw = min(34 if mob else 56, slot * 0.52)
    label = f'Shots on goal and goals, last {n} games'
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" class="nx-svg{" nx-mob" if mob else " nx-desk"}" viewBox="0 0 {W} {H}" '
         f'width="{W}" height="{H}" role="img" aria-label="{label}" font-family="Inter, Segoe UI, Arial, sans-serif">']
    step = 2 if top > 6 else 1
    for t in range(0, top + 1, step):
        yy = y(t)
        o.append(f'<line x1="{L}" x2="{W - R}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="rgba(148,170,255,.10)" stroke-width="1"/>')
        o.append(f'<text x="{L - 5}" y="{yy + 3.5:.1f}" text-anchor="end" font-size="{10 if mob else 10.5}" fill="#6f7b9c">{t}</text>')
    for i, g in enumerate(games):
        cx = L + slot * i + slot / 2
        s, gl = _int(g.get('shots')), _int(g.get('goals'))
        road = str(g.get('home_road') or '').upper() == 'R'
        opp = _e(g.get('opp'))
        at_vs = '@' if road else 'vs '
        tip = f'{_e(short_date(g.get("date")))} · {"@" if road else "vs "}{opp}: {s} SOG, {gl} G'
        by = y(s)
        bh = max(0.0, y(0) - by)
        if bh > 0:
            stroke = ' stroke="#ff8fb8" stroke-width="1"' if gl else ''
            bar_fill, bar_op = ('#ff5c95', '.85') if gl else ('#38bdf8', '.62')
            o.append(f'<rect x="{cx - bw / 2:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="4" '
                     f'fill="{bar_fill}" fill-opacity="{bar_op}"{stroke}><title>{tip}</title></rect>')
        else:
            o.append(f'<rect x="{cx - bw / 2:.1f}" y="{y(0) - 2:.1f}" width="{bw:.1f}" height="2" rx="1" '
                     f'fill="rgba(148,170,255,.35)"><title>{_e(short_date(g.get("date")))} · {opp}: 0 SOG</title></rect>')
        ly = by - 6
        num_fill = '#ffd3e1' if gl else '#f4f7ff'
        opp_fill = '#7fdcf5' if road else '#c9d3ee'
        road_mark = '@' if road else ''
        if gl:
            pw2, ph2 = (30 if mob else 34), 15
            py = by - 6 - ph2 - 13
            o.append(f'<g><rect x="{cx - pw2 / 2:.1f}" y="{py:.1f}" width="{pw2}" height="{ph2}" rx="7.5" '
                     f'fill="rgba(255,61,127,.18)" stroke="rgba(255,92,149,.7)"/>'
                     f'<text x="{cx:.1f}" y="{py + 11:.1f}" text-anchor="middle" font-size="{9.5 if mob else 10}" '
                     f'font-weight="800" fill="#ffb3cc">⚽ {gl}G</text></g>')
            ly = py + ph2 + 11
        o.append(f'<text x="{cx:.1f}" y="{ly:.1f}" text-anchor="middle" font-size="{11.5 if mob else 12.5}" '
                 f'font-weight="800" fill="{num_fill}">{s}</text>')
        o.append(f'<text x="{cx:.1f}" y="{T + ph + 16}" text-anchor="middle" font-size="{10.5 if mob else 11}" fill="#97a3c2">'
                 f'{_e(short_date(g.get("date")))}</text>')
        o.append(f'<text x="{cx:.1f}" y="{T + ph + 30}" text-anchor="middle" font-size="{11 if mob else 11.5}" font-weight="700" '
                 f'fill="{opp_fill}">{road_mark}{opp}</text>')
    if season:
        sy = y(season)
        o.append(f'<line x1="{L}" x2="{W - R}" y1="{sy:.1f}" y2="{sy:.1f}" stroke="rgba(255,210,74,.75)" stroke-width="1.2" stroke-dasharray="5 4"/>')
        if mob:
            o.append(f'<text x="{W - R - 2}" y="{sy - 4:.1f}" text-anchor="end" font-size="10" font-weight="700" fill="#ffd24a">{season:.2f} avg</text>')
        else:
            o.append(f'<text x="{W - R + 5}" y="{sy + 3.5:.1f}" font-size="10.5" font-weight="700" fill="#ffd24a">{season:.2f}</text>'
                     f'<text x="{W - R + 5}" y="{sy + 15:.1f}" font-size="9.5" fill="#c9a93f">season avg</text>')
    o.append(f'<line x1="{L}" x2="{W - R}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="rgba(148,170,255,.35)" stroke-width="1"/>')
    o.append('</svg>')
    svg = ''.join(o)
    # Streamlit's st.html sanitiser strips inline <svg>, so ship the chart as a data-URI image (same as v55_ui.sparkline).
    b64 = base64.b64encode(svg.encode('utf-8')).decode('ascii')
    cls = 'nx-svg nx-mob' if mob else 'nx-svg nx-desk'
    return f'<img class="{cls}" src="data:image/svg+xml;base64,{b64}" alt="{_e(label)}" width="{W}" height="{H}" loading="lazy"/>'


def decode_chart_images(fragment):
    """Test helper: the SVG markup carried by the chart <img> data URIs in a fragment."""
    import re
    return [base64.b64decode(m).decode('utf-8') for m in re.findall(r'<img class="nx-svg[^"]*" src="data:image/svg\+xml;base64,([^"]+)"', fragment)]


def panel_html(games, season_sog):
    """The expandable panel body: summary header + SVG chart (desktop and mobile variants) + legend, or the fallback."""
    games = [g for g in (games or []) if isinstance(g, dict)]
    if not games:
        return ('<div class="nx-hd"><span class="nx-t">Last 5 games</span></div>'
                '<p class="nx-na">Recent shots unavailable — no game log to chart yet.</p>')
    season = _num(season_sog)
    if season is not None and season <= 0:
        season = None
    sog = sum(_int(g.get('shots')) for g in games)
    goals = sum(_int(g.get('goals')) for g in games)
    avg = sog / len(games)
    summ = (f'<b>{sog} SOG</b> · <b>{goals} G</b> · <b>{avg:.2f} SOG/G</b>'
            + (f' vs <b>{season:.2f}</b> season' if season else ''))
    legend = ('<div class="nx-legend"><span><i style="background:rgba(56,189,248,.7)"></i>Shots on goal</span>'
              '<span><i style="background:#ff5c95"></i>Game with a goal (⚽ nG)</span>'
              '<span><i class="nx-lg-avg"></i>Season average</span><span>@ = road game · oldest → newest</span></div>')
    return (f'<div class="nx-hd"><span class="nx-t">Last {len(games)} games</span><span class="nx-sum">{summ}</span></div>'
            + _chart(games, season, False) + _chart(games, season, True) + legend)
