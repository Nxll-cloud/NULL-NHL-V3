"""Experimental first goal forecast, separate from sportsbook quotes and anytime rankings."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import hashlib
from html import escape
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import accuracy_v58 as accuracy
import live_nextgoal_v56 as nextgoal

ROOT = accuracy.SNAP_DIR / 'first_goal_forecast'
METHOD = 'Playbook first goal v1 · independent constant goal-rate baseline'
_TOP = 3


def _json(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def _hash(forecast):
    return hashlib.sha256(_json(forecast).encode()).hexdigest()


def _utc(value):
    try:
        t = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return t.astimezone(timezone.utc) if t.tzinfo is not None else None
    except ValueError:
        return None


def _games(games):
    for game in games or ():
        gid, away, home = str(game.get('Game ID')), game.get('Away'), game.get('Home')
        start = _utc(game.get('Start (UTC)'))
        if gid.isascii() and gid.isdecimal() and int(gid) and start and away and home and away != home:
            yield gid, str(away), str(home), start, game.get('Status')


def _positive_id(value):
    return value if type(value) is int and value > 0 else None


def freeze(day, entry, games, now=None):
    """Derive one immutable slate forecast strictly before the earliest scheduled start."""
    now = now or datetime.now(timezone.utc)
    if (not entry or entry.get('day') != day or entry.get('results') or entry.get('final')
            or entry.get('source') != 'workflow' or accuracy.verify(entry) is not True):
        return None
    schedule = list(_games(games))
    ids = [g[0] for g in schedule]
    if (not ids or len(set(ids)) != len(ids) or set(ids) != {str(x) for x in entry.get('games') or ()}
            or any(status not in {'FUT', 'PRE'} for _, _, _, _, status in schedule)):
        return None
    cutoff = min(g[3] for g in schedule)
    captured, snapshot = _utc(entry.get('frozen_at')), _utc(entry.get('snapshot_at'))
    if (not captured or not snapshot or _utc(entry.get('first_start')) != cutoff
            or not max(captured, snapshot) <= now < cutoff):
        return None
    rates, seen = {}, Counter()
    for player in entry.get('players') or ():
        if not isinstance(player, (tuple, list)) or len(player) < 4:
            continue
        pid, name, team, p = player[:4]
        if not (_positive_id(pid) and isinstance(name, str) and name.strip() and isinstance(team, str)
                and type(p) in (int, float) and 0 < p < 1):
            continue
        seen[pid] += 1
        rates.setdefault(team, []).append((pid, name, team, -math.log1p(-p)))
    team_games = Counter(t for _, a, b, _, _ in schedule for t in (a, b))
    forecasts = {}
    for gid, away, home, start, _ in schedule:
        a, b = ([p for p in rates.get(team, []) if seen[p[0]] == 1] for team in (away, home))
        if not a or not b or any(team_games[team] != 1 for team in (away, home)):
            continue
        candidates = sorted(a + b, key=lambda p: (-p[3], p[0]))
        total = math.fsum(p[3] for p in candidates)
        factor = -math.expm1(-total) / total
        forecasts[gid] = {'away': away, 'home': home, 'start': start.isoformat(),
                          'picks': [[pid, name, team, round(rate * factor, 7)]
                                    for pid, name, team, rate in candidates]}
    if not forecasts:
        return None
    forecast = {'schema': 1, 'method': METHOD, 'day': day, 'frozen_at': now.isoformat(),
                'parent_hash': entry['content_hash'], 'games': forecasts}
    return {'forecast': forecast, 'forecast_hash': _hash(forecast), 'results': {}}


def official_result(payload, gid, forecast_game):
    """Settle only final, matching NHL play-by-play, verified against its scoreboard."""
    if (not isinstance(payload, dict) or str(payload.get('id')) != str(gid)
            or payload.get('gameState') not in accuracy.FINAL
            or payload.get('partial') or payload.get('hasMore') or payload.get('snapshotComplete') is False
            or not isinstance(payload.get('plays'), list)):
        return None
    goal_plays = [p for p in payload['plays'] if p.get('typeDescKey') == 'goal'
                  and (p.get('periodDescriptor') or {}).get('periodType') != 'SO']
    # No missing time or scorer may silently make a later goal look first.
    if any(not _positive_id(p.get('eventId')) or not _positive_id((p.get('details') or {}).get('scoringPlayerId'))
           or not _positive_id((p.get('periodDescriptor') or {}).get('number'))
           or not re.fullmatch(r'[0-9]{1,2}:[0-5][0-9]', str(p.get('timeInPeriod'))) for p in goal_plays):
        return None
    game = nextgoal.parse_pbp(payload)
    if (game['away'], game['home']) != (forecast_game['away'], forecast_game['home']) or not nextgoal.goal_totals_match(game):
        return None
    goals = [p for p in game['events'] if p['kind'] == 'goal']
    if not goals:
        return {'status': 'no_goal'}
    first = goals[0]  # parse_pbp sorts by period, elapsed time, then official sort order.
    if len(goals) > 1 and tuple(first[k] for k in ('period', 'secs', 'order')) == tuple(goals[1][k] for k in ('period', 'secs', 'order')):
        return None
    roster = game['roster'].get(first['shooter']) or {}
    return {'status': 'first_goal', 'pid': first['shooter'], 'name': roster.get('name') or '',
            'team': first['team'], 'period': first['period'], 'time': f"{first['secs'] // 60}:{first['secs'] % 60:02d}"}


def _path(day, root):
    return Path(root) / f'{date.fromisoformat(day).isoformat()}.json'


def load(day, root=ROOT):
    try:
        rec = json.loads(_path(day, root).read_text(encoding='utf-8'))
        f = rec['forecast']
        return rec if f['day'] == day and f['schema'] == 1 and _hash(f) == rec['forecast_hash'] else None
    except (KeyError, OSError, TypeError, ValueError):
        return None


def load_all(root=ROOT):
    return [e for p in sorted(Path(root).glob('????-??-??.json')) if (e := load(p.stem, root)) is not None]


def _save(record, root):
    """Atomic file write. Existing frozen bytes may never be replaced by a different forecast."""
    day = record['forecast']['day']
    path = _path(day, root)
    prior = load(day, root)
    if path.exists() and (not prior or prior['forecast_hash'] != record['forecast_hash']):
        raise ValueError('Cannot overwrite a frozen first-goal forecast')
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as tmp:
        tmp.write(_json(record))
    try:
        if prior:
            os.replace(tmp.name, path)
        else:
            os.link(tmp.name, path)  # initial publication must not race another freeze
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def update(now=None, getter=None, root=ROOT, acc_root=accuracy.LOG_DIR, snap_root=accuracy.SNAP_DIR):
    """Precompute entry point. Older slates are never re-created; score only recorded forecasts."""
    if getter is None:
        import requests
        getter = requests.get
    now = now or datetime.now(timezone.utc)
    day = accuracy.eastern_today(now).isoformat()
    snapshot = accuracy._load_snap(day, snap_root) or {}
    if not _path(day, root).exists():
        rec = freeze(day, accuracy.load_entry(day, acc_root), snapshot.get('games'), now)
        if rec:
            _save(rec, root)
    cutoff = accuracy.eastern_today(now) - timedelta(days=7)
    for record in load_all(root):
        f = record['forecast']
        if date.fromisoformat(f['day']) < cutoff:
            continue
        pending = {gid: g for gid, g in f['games'].items()
                   if gid not in record['results'] and now >= _utc(g['start']) + timedelta(hours=2)}
        if not pending:
            continue

        def fetch(gid):
            try:
                p = accuracy._get(getter, f'gamecenter/{gid}/play-by-play')
                result = official_result(p, gid, pending[gid])
                return (gid, result)
            except (KeyError, TypeError, ValueError, OSError):
                return (gid, None)

        with ThreadPoolExecutor(max_workers=min(6, len(pending))) as pool:
            results = {gid: item for gid, item in pool.map(fetch, pending) if item is not None}
        if results:
            record['results'].update(results)
            _save(record, root)


def track_record(history):
    totals = {'scored_games': 0, 'top1': 0, 'top3': 0, 'outside': 0, 'no_goal': 0}
    for record in history:
        for gid, outcome in record['results'].items():
            if gid not in record['forecast']['games']:
                continue
            if outcome['status'] == 'no_goal':
                totals['no_goal'] += 1
            elif outcome['status'] == 'first_goal':
                picks = [r[0] for r in record['forecast']['games'][gid]['picks']]
                pid = outcome['pid']
                totals['scored_games'] += 1
                totals['top1'] += pid in picks[:1]
                totals['top3'] += pid in picks[:_TOP]
                totals['outside'] += pid not in picks
    return totals


_CSS = """<style>
.v55 .fgpred-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,17rem),1fr));gap:9px}
.v55 .fgpred-game{min-width:0;padding:11px;border:1px solid var(--line);border-radius:12px}
.v55 .fgpred-game h4,.v55 .fgpred-game p{margin:0 0 6px;overflow-wrap:anywhere}
.v55 .fgpred-row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px;color:var(--ink);overflow-wrap:anywhere;padding:3px 0}
.v55 .fgpred-source,.v55 .fgpred-result{margin:7px 0;overflow-wrap:anywhere}
</style>"""


def section_html(day, record=None, history=(), *, games=()):
    """Read-only cards for the selected slate; model, actual outcome and record are distinct."""
    recorded = (record or {}).get('forecast') or {}
    saved = recorded.get('games') or {} if recorded.get('day') == day else {}
    results = (record or {}).get('results') or {} if saved else {}
    targets = [(gid, g['away'], g['home']) for gid, g in saved.items()]
    seen = set(saved)
    targets.extend((gid, a, h) for gid, a, h, *_ in _games(games) if gid not in seen)
    cards = []
    for gid, away, home in targets:
        title = escape(f'{away} @ {home}')
        if gid not in saved:
            body = '<p>No verified pregame forecast was recorded for this game.</p>'
        else:
            picks = saved[gid]['picks']
            body = ''.join(f'<div class="fgpred-row"><b>{escape(name)} ({escape(team)})</b><strong>{p:.1%}</strong></div>'
                           for _, name, team, p in picks[:_TOP])
            if len(picks) > _TOP:
                all_other = ''.join(f'<div class="fgpred-row"><span>{escape(name)} ({escape(team)})</span><strong>{p:.1%}</strong></div>'
                                    for _, name, team, p in picks[_TOP:])
                body += f'<details><summary>More modeled skaters</summary>{all_other}</details>'
            actual = results.get(gid)
            label = 'Official first scorer pending'
            if actual and actual['status'] == 'no_goal':
                label = 'Official result: no regulation or overtime goal'
            elif actual:
                pid = actual['pid']
                name = actual['name'] or next((n for p, n, _, _ in picks if p == pid), f'NHL player {pid}')
                label = f'Official first scorer: {name} ({actual["team"]}) · P{actual["period"]} {actual["time"]} elapsed'
            body += f'<p class="fgpred-result"><b>{escape(label)}</b></p>'
        cards.append(f'<article class="fgpred-game"><h4>{title}</h4>{body}</article>')
    if not cards:
        cards.append('<p>No games with a schedule or saved forecast for the selected date.</p>')
    stats = track_record(history)
    count = stats['scored_games']
    summary = (f'Top pick hit {stats["top1"]}/{count}; top three hit {stats["top3"]}/{count}. '
               f'First scorer outside the modeled roster: {stats["outside"]}/{count}. '
               f'No-goal games: {stats["no_goal"]}.' if count else 'No settled games with a first goal scored yet.')
    return (f'{_CSS}<section class="sec fgpred"><h3>First Goal Predictions</h3>'
            '<p class="fgpred-source">Experimental Playbook forecast, not sportsbook odds. Pre-game estimates use the '
            'modeled skaters’ scoring rates and assume those rates stay constant. Accuracy is not yet established.</p>'
            f'<div class="fgpred-grid">{"".join(cards)}</div>'
            f'<p class="fgpred-source"><b>Track record</b> · {summary}</p></section>')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['update'])
    parser.parse_args()
    update()
