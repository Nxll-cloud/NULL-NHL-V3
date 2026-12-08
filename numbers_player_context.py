"""Display-only facts on Numbers cards. Never rates or reorders a player."""
from collections import Counter, defaultdict
from html import escape

LABELS = (('HOMETOWN', 'Hometown'), ('MILESTONE', 'Milestone'), ('THREAT', 'Top matchup threat'))
CSS = """<style>
.v55.v58-num .npr-context{margin-top:5px;min-width:0;color:var(--mut);font-size:.82rem;line-height:1.4}
.v55.v58-num .npr-context summary{color:var(--ink);font-weight:700;cursor:pointer;overflow-wrap:anywhere;padding:4px 0}
.v55.v58-num .npr-context ul{padding:0 0 0 1rem;margin:0 0 4px;overflow-wrap:anywhere}
.v55.v58-num .npr-context li{padding:2px 0}
</style>"""


def _pid(value):
    pid = str(value or '').strip().removesuffix('.0')
    return int(pid) if pid.isascii() and pid.isdecimal() and int(pid) > 0 else None


def pair(game):
    return (str(game.get('away') or game.get('Away') or ''), str(game.get('home') or game.get('Home') or ''))


def build(games, story_rows, top_threats):
    """Index only certain facts from the selected slate, keyed by matchup, team, NHL ID."""
    pairs = Counter(pair(g) for g in games or [])
    match_teams = Counter(frozenset(p) for p in pairs.elements() if all(p))
    by_teams = {frozenset(p): p for p in pairs if all(p) and match_teams[frozenset(p)] == 1}
    facts = defaultdict(lambda: defaultdict(set))
    for row in story_rows or []:
        tag = row.get('tag')
        if tag not in ('HOMETOWN', 'MILESTONE'):
            continue
        team, opp, pid = row.get('team'), row.get('opp'), _pid(row.get('pid'))
        game = by_teams.get(frozenset((team, opp)))
        text = str(row.get('story') or '').strip()
        if game and pid and text:
            facts[(game, team, pid)][tag].add(text)
    for game, row in (top_threats or {}).items():
        if len(game) != 2 or by_teams.get(frozenset(game)) != game:
            continue
        pid, team = _pid(row.get('pid')), row.get('team')
        if not pid or team not in game:
            continue
        opp = game[1] if team == game[0] else game[0]
        goalie = str(row.get('goalie_name') or '').strip()
        status = str(row.get('goalie_status') or '').strip()
        if goalie and status in ('confirmed', 'probable', 'in net (PBP)'):
            against = f'{goalie} ({status if status != "in net (PBP)" else "in net"})'
        else:
            against = f'{opp} goaltending'
        basis = {'live next-goal %': 'live next-goal ranking',
                 'pregame prior': 'pregame ranking',
                 'pregame prior (game over)': 'pregame ranking (game over)'}.get(row.get('basis'), '')
        text = f'Matchup Center’s top threat vs {against}' + (f' · {basis}' if basis else '')
        facts[(game, team, pid)]['THREAT'].add(text)
    return {key: [(label, next(iter(kinds[tag]))) for tag, label in LABELS if len(kinds.get(tag, ())) == 1]
            for key, kinds in facts.items()}


def for_player(facts, game, player):
    return (facts or {}).get((pair(game), player.get('team'), _pid(player.get('player_id'))), ())


def html(items):
    if not items:
        return ''
    labels = ' · '.join(escape(label) for label, _ in items)
    rows = ''.join(f'<li>{escape(text)}</li>' for _, text in items)
    return f'<details class="npr-context"><summary>{labels}</summary><ul>{rows}</ul></details>'
