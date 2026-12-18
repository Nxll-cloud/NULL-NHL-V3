"""Lock each EV Intelligence game table at puck drop (task: lock EV tables at game start).

Before a game starts its table keeps updating as before. Whenever the EdgeLab page renders, the
latest pregame table of every game that has not started is saved. Once a game starts, its table
is shown frozen exactly as last saved before the start: later odds, injury or live changes never
touch it. If nothing was saved while the game was pregame, the saved Paper Log inputs from the
last commit made before the start are used (the displayed table is rebuilt from those inputs).
If no pregame capture exists, the game shows an explicit unavailable card; picks are never invented.

Storage: in-process memory plus a local file per slate day
(.ev_locks/<day>.json, git-ignored). The file survives Streamlit restarts on the same machine but
not a Streamlit Cloud redeploy. After a redeploy, games that were saved only locally fall back to
the committed pregame Paper Log inputs, or to the unavailable card.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import tempfile
import threading
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import ev_intelligence_v76 as ev

HERE = Path(__file__).resolve().parent
LOCK_DIR = Path(os.environ.get('PLAYBOOK_EV_LOCK_DIR') or HERE / '.ev_locks')
PAPER_DIR = Path(os.environ.get('PLAYBOOK_PAPER_DIR') or HERE / 'snapshots' / 'paper')
VERSION = 1

_MEM: dict = {}
_GIT: dict = {}
_GUARD = threading.Lock()


def _dump_card(card):
    c = dict(card)
    if isinstance(c.get('start'), datetime):
        c['start'] = c['start'].isoformat()
    return c


def _load_card(c):
    c = dict(c)
    s = c.get('start')
    if isinstance(s, str):
        c['start'] = ev.stamp(s) or datetime.fromisoformat(s)
    return c


def _path(day, lock_dir=None):
    return Path(lock_dir or LOCK_DIR) / (str(day) + '.json')


def _read_day(day, lock_dir=None):
    """Merge of the in-memory and on-disk records; a locked entry always wins over a pregame one."""
    out = {}
    try:
        raw = json.loads(_path(day, lock_dir).read_text(encoding='utf-8'))
        if isinstance(raw, dict) and raw.get('version') == VERSION and isinstance(raw.get('games'), dict):
            out.update({k: v for k, v in raw['games'].items() if isinstance(v, dict)})
    except (OSError, ValueError):
        pass
    for k, v in (_MEM.get(str(day)) or {}).items():
        if v.get('locked') or k not in out or not out[k].get('locked'):
            out[k] = v
    return out


def _write_day(day, games, lock_dir=None):
    _MEM[str(day)] = dict(games)
    try:
        p = _path(day, lock_dir)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix('.' + str(os.getpid()) + '.tmp')
        tmp.write_text(json.dumps({'version': VERSION, 'day': str(day), 'games': games},
                                  separators=(',', ':'), default=str), encoding='utf-8')
        os.replace(tmp, p)
    except (OSError, TypeError, ValueError):
        pass  # memory still holds the lock for this process


def _decode_paper_file(path, day):
    try:
        r = json.loads(Path(path).read_text(encoding='utf-8'))
        if not isinstance(r, dict) or r.get('day') != day:
            return None
        for field in ('book_prices', 'ev_prices'):
            packed = r.pop(field + '_z1', None)
            if packed:
                r[field] = json.loads(zlib.decompress(base64.b64decode(packed, validate=True)))
        return r
    except Exception:
        return None


def saved_pregame_paper(day, start, paper_dir=None, repo=None):
    """Paper Log inputs as committed before ``start`` (latest such commit), or None."""
    paper_dir = Path(paper_dir or PAPER_DIR)
    repo = Path(repo or HERE)
    rel = os.path.relpath(paper_dir / (str(day) + '.json'), repo)
    key = (str(day), str(start), rel)
    if key in _GIT:
        return _GIT[key]
    result = None
    try:
        log = subprocess.run(['git', '-C', str(repo), 'log', '--format=%H %cI', '--', rel],
                             capture_output=True, text=True, timeout=20)
        for line in log.stdout.split('\n'):
            if not line.strip():
                continue
            h, t = line.split()
            when = datetime.fromisoformat(t)
            if when >= start:
                continue
            blob = subprocess.run(['git', '-C', str(repo), 'show', h + ':' + rel],
                                  capture_output=True, timeout=20)
            if blob.returncode != 0:
                continue
            with tempfile.TemporaryDirectory() as td:
                f = Path(td) / 'p.json'
                f.write_bytes(blob.stdout)
                rec = _decode_paper_file(f, str(day))
            if rec is not None:
                result = (rec, when)
                break
    except Exception:
        result = None
    _GIT[key] = result
    return result


def _reconstruct(game, start, day, frozen, paper_dir, repo):
    saved = saved_pregame_paper(day, start, paper_dir, repo)
    if not saved:
        return None
    rec, when = saved
    gid = str(game.get('Game ID'))
    g = dict((rec.get('games') or {}).get(gid) or {})
    if not g:
        return None
    g['closed'] = False
    g['final'] = False
    rec = dict(rec, games=dict(rec.get('games') or {}, **{gid: g}))
    cards = ev.build_board([dict(game, Status='FUT')], {}, rec, frozen, start - timedelta(seconds=1))
    if not cards:
        return None
    return dict(cards[0], locked=True, lock_source='saved', lock_at=when.isoformat())


def apply_locks(games, market, paper, frozen, now, day, *, cards=None, lock_dir=None,
                paper_dir=None, repo=None, allow_saved=True):
    """Return the full slate's EV cards: live pregame cards plus locked cards for started games."""
    now = now or datetime.now(timezone.utc)
    day = str(day)
    if cards is None:
        cards = ev.build_board(games, market, paper, frozen, now)
    pregame_by_gid = {}
    for c in cards:
        pregame_by_gid.setdefault((c['game'], c['start']), c)
    with _GUARD:
        stored = _read_day(day, lock_dir)
        changed = False
        out = []
        for g in sorted(games or [], key=lambda g: str(g.get('Start (UTC)') or '')):
            start = ev.stamp(g.get('Start (UTC)'))
            gid = str(g.get('Game ID'))
            away, home = g.get('Away'), g.get('Home')
            if not start or not away or not home:
                continue
            phase = str(g.get('Status') or '').upper()
            started = now >= start or bool(phase and phase not in ev.PREGAME)
            match = away + ' @ ' + home
            entry = stored.get(gid)
            if not started:
                card = pregame_by_gid.get((match, start))
                if card is None:
                    continue
                if not (entry and entry.get('locked')):
                    stored[gid] = {'locked': False, 'start': start.isoformat(), 'saved_at': now.isoformat(),
                                   'card': _dump_card(card)}
                    changed = True
                out.append(card)
                continue
            if entry and entry.get('locked'):
                out.append(_load_card(entry['card']) if entry.get('card') else _unavailable(match, start))
                continue
            locked = None
            if entry and entry.get('card') and not entry.get('locked'):
                saved_at = ev.stamp(entry.get('saved_at'))
                if saved_at is None or saved_at < start:
                    locked = dict(_load_card(entry['card']), locked=True, lock_source='captured',
                                  lock_at=entry.get('saved_at'))
            if locked is None and allow_saved:
                try:
                    locked = _reconstruct(g, start, day, frozen, paper_dir, repo)
                except Exception:
                    locked = None
            if locked is None:
                locked = _unavailable(match, start)
            stored[gid] = {'locked': True, 'start': start.isoformat(), 'saved_at': now.isoformat(),
                           'source': locked.get('lock_source', 'unavailable'),
                           'card': None if locked.get('lock_unavailable') else _dump_card(locked)}
            changed = True
            out.append(locked)
        if changed:
            _write_day(day, stored, lock_dir)
    return out


def _unavailable(match, start):
    return {'game': match, 'start': start, 'qualified': [], 'watch': [], 'models': 0, 'priced': 0,
            'rejected_vig': 0, 'injury_verified': True, 'has_injury_report': True, 'injured_excluded': 0,
            'locked': True, 'lock_unavailable': True, 'lock_source': 'unavailable'}
