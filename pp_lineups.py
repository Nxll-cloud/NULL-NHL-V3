"""Display-only pregame PP projections, tied to an NHL game, team and player ID."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path
import json


def _id(value):
    value = str(value or '').removesuffix('.0')
    return int(value) if value.isascii() and value.isdecimal() and int(value) else None


def _dt(value):
    try:
        t = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return t.astimezone(timezone.utc) if t.tzinfo is not None else None
    except (TypeError, ValueError):
        return None


def _key(game):
    return _id(game.get('game_id') or game.get('Game ID'))


def _pair(game):
    return game.get('away') or game.get('Away'), game.get('home') or game.get('Home')


def _start(game):
    return _dt(game.get('start') or game.get('Start (UTC)'))


class Projections:
    def __init__(self, schedule=(), records=(), now=None):
        self.now = now or datetime.now(timezone.utc)
        self.games = {gid: g for g in schedule or [] if isinstance(g, dict) and (gid := _key(g))}
        pairs = Counter(_pair(g) for g in self.games.values())
        self.by_pair = {_pair(g): gid for gid, g in self.games.items() if pairs[_pair(g)] == 1}
        self.labels, seen = {}, set()
        for row in records if isinstance(records, list) else ():
            if not isinstance(row, dict):
                continue
            gid, team, pid = _id(row.get('game_id')), row.get('team'), _id(row.get('player_id'))
            unit, stamp = row.get('unit'), _dt(row.get('updated_at'))
            game = self.games.get(gid)
            start = _start(game) if game else None
            if (not game or not pid or not isinstance(team, str) or team not in _pair(game)
                    or type(unit) is not int or unit not in (1, 2) or not start or not stamp
                    or not start - timedelta(hours=36) <= stamp <= min(start, self.now)
                    or not isinstance(row.get('source'), str) or not row['source'].strip()):
                continue
            key = gid, team, pid
            if key in seen:
                self.labels.pop(key, None)
                continue
            seen.add(key)
            self.labels[key] = unit, stamp, row['source']

    def assignment(self, game, team, pid):
        gid = _key(game)
        if gid is None:
            gid = self.by_pair.get(_pair(game))
            if gid and _start(game) and _start(game) != _start(self.games[gid]):
                return None
        elif _pair(game) != (None, None) and _pair(game) != _pair(self.games.get(gid, {})):
            return None
        return self.labels.get((gid, team, _id(pid)))

    def badge(self, game, team, pid):
        found = self.assignment(game, team, pid)
        if not found:
            return ''
        unit, stamp, source = found
        note = escape(f'Projected power-play unit {unit} · {source} · {stamp:%b %d %H:%M} UTC', quote=True)
        return f'<span class="np-ppunit" title="{note}" aria-label="{note}">Projected PP{unit}</span>'


def load(day, games, directory=None, now=None):
    """Read only the chosen slate. A missing or bad feed leaves the badges blank."""
    try:
        day = date.fromisoformat(str(day)).isoformat()
        path = Path(directory or Path(__file__).with_name('snapshots') / 'power_play') / (day + '.json')
        data = json.loads(path.read_text(encoding='utf-8'))
        rows = data.get('players', []) if isinstance(data, dict) and data.get('day') == day else []
    except (OSError, ValueError):
        rows = []
    return Projections(games, rows, now)
