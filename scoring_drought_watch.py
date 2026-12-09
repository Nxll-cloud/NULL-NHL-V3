"""Display-only watchlist: goal drought with sustained shots, not a probability."""
from collections import Counter
from html import escape
from statistics import mean

import odds_scorers_v59 as names
import twogoal_v74 as tg

MIN_DROUGHT, WINDOW, MIN_SHOTS, PER_GAME = 5, 5, 13, 3


def build(rows, logs, games):
    """Use only ranked slate players and their cached, strictly pre-slate NHL game logs."""
    pairs = [(str(g.get('Away') or g.get('away') or ''), str(g.get('Home') or g.get('home') or ''))
             for g in games or []]
    pairs = [(away, home) for away, home in pairs if away and home]
    team_counts = Counter(t for pair in pairs for t in pair)
    out, seen = [], set()
    for row in rows or []:
        pid, team = tg._pid(row.get('Player ID')), str(row.get('Team') or '')
        if not pid or team_counts[team] != 1 or pid in seen:
            continue
        seen.add(pid)
        raw = (logs or {}).get(pid) or []
        if len(raw) < MIN_DROUGHT:
            continue
        drought = 0
        for game in reversed(raw):
            if game['goals']:
                break
            drought += 1
        if drought < MIN_DROUGHT:
            continue
        shots = sum(game['shots'] for game in raw[-WINDOW:])
        if shots < MIN_SHOTS:
            continue
        last_goal = raw[-drought - 1]['date'] if drought < len(raw) else ''
        label = names.book_player_name(row.get('Player'), jersey=row.get('Jersey'), player_id=pid,
                                       position=row.get('Position'))
        if not label:
            continue
        out.append({'player': names.display_name(label), 'team': team, 'drought': drought,
                    'shots': shots, 'season_sog': mean(game['shots'] for game in raw), 'last_goal': last_goal})
    out.sort(key=lambda p: (-p['shots'], -p['drought'], p['player']))
    return [(away, home, [p for p in out if p['team'] in (away, home)][:PER_GAME])
            for away, home in pairs if any(p['team'] in (away, home) for p in out)]


CSS = """<style>
.v55 .sdw {margin-top:12px;overflow-wrap:anywhere}
.v55 .sdw-grid {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,15rem),1fr));gap:10px}
.v55 .sdw-game {border:1px solid var(--line,#38445f);padding:9px 11px;border-radius:10px;min-width:0}
.v55 .sdw-game b,.v55 .sdw-game small {display:block}
.v55 .sdw-game ul {list-style:none;margin:0;padding:0}
.v55 .sdw-game li {border-top:1px solid var(--line,#38445f);padding:7px 0}
.v55 .sdw-game small {line-height:1.45;font-size:.82rem;white-space:normal}
</style>"""


def section_html(groups, available, pool_size):
    cards = []
    for away, home, rows in groups:
        lines = []
        for p in rows:
            drought = f'{p["drought"]} games without a goal' if p['last_goal'] else f'{p["drought"]}+ games without a goal'
            date = f' · Last goal {escape(p["last_goal"])}' if p['last_goal'] else ''
            lines.append(f'<li><b>{escape(p["player"])} · {escape(p["team"])}</b>'
                         f'<small>{drought} · {p["shots"]} shots on goal in last five</small>'
                         f'<small>Season: {p["season_sog"]:.1f} shots/game{date}</small></li>')
        cards.append(f'<div class="sdw-game"><strong>{escape(away)} @ {escape(home)}</strong><ul>{"".join(lines)}</ul></div>')
    body = f'<div class="sdw-grid">{"".join(cards)}</div>' if cards else (
        '<p>No player with available logs met both thresholds.</p>' if available else '<p>Pregame game logs unavailable.</p>')
    return (f'{CSS}<section class="pmc sdw" aria-label="Scoring Drought Watch"><h3>Scoring Drought Watch</h3>'
            f'<p class="pmk">At least {MIN_DROUGHT} appearances without a goal and {MIN_SHOTS}+ shots on goal in the last {WINDOW}. '
            f'Game logs available for {available}/{pool_size} skaters in the shot/role shortlist. '
            f'Shots are evidence of volume, not shot quality. A drought does not increase the scoring probability.</p>{body}</section>')

def compact_html(groups, available):
    """Descriptive volume beside the three prediction views. Keep all qualifying players accessible."""
    rows = [p for _, _, players in groups for p in players]
    rows.sort(key=lambda p: (-p['shots'], -p['drought'], p['player']))
    def row(p):
        return (f'<div class="pmr sdw-row"><span class="nm"><b>{escape(p["player"])}</b>'
                f'<small>{escape(p["team"])}</small></span>'
                f'<span class="st">{p["drought"]} games · {p["shots"]} SOG</span></div>')
    preview = ''.join(row(p) for p in rows[:3])
    if not preview:
        preview = '<p class="pmk">' + ('No players met the thresholds.' if available else 'Recent shot logs unavailable.') + '</p>'
    tail = ''.join(row(p) for p in rows[3:])
    more = f'<details><summary>See all {len(rows)} players</summary>{tail}</details>' if tail else ''
    return ('<style>.v55 .pmr.sdw-row{grid-template-columns:minmax(0,1fr) auto}'
            '.v55 .pmr.sdw-row .st{white-space:normal}</style>'
            '<div class="pmc pm-drought" style="--pc:var(--warn)"><h3>Scoring Drought Watch</h3>'
            '<p class="pmk">Games without a goal · shots on goal in last five</p>'
            + preview + more + '</div>')
