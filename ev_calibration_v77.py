"""Offline, research-only daily calibration of one-sided anytime-goal implied probabilities.

Read <=30 prior Eastern slate files, one at a time. No network, sportsbook requests,
third-party dependencies, per-user fitting, or writes to production EV settings.
A candidate is fit per sportsbook on earlier days, then tested on later unseen dates
against the hard 0.86 comparator. Never changes the live scanner's settings.
"""
from __future__ import annotations

import argparse
import base64
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo
import zlib

ROOT = Path(__file__).resolve().parent
PAPER_ROOT = ROOT / 'snapshots' / 'paper'
REPORT_PATH = ROOT / 'snapshots' / 'ev_calibration' / 'latest.json'
SCHEMA = 1
BASELINE_FACTOR = 0.86  # fixed research comparator; not read by the live scanner
WINDOW_DAYS = 30
HOLDOUT_DAYS = 7
START_HOUR_ET = 6
DEFER_UNTIL_HOUR_ET = 10
MAX_AGE_MIN = 60
MAX_INPUT_BYTES = 100 * 1024
MAX_META_BYTES = 2_000_000
MAX_REPORT_BYTES = 40 * 1024
MAX_BOOKS = 24
MIN_TRAIN, MIN_VALID = 200, 100
MIN_TRAIN_DAYS, MIN_VALID_DAYS = 5, 3
MIN_CLASS = 10
PRIOR_OBSERVATIONS = 100
MIN_FACTOR, MAX_FACTOR = 0.50, 1.00
MIN_BRIER_GAIN, MIN_LOG_GAIN = 0.0005, 0.001
ET = ZoneInfo('America/New_York')


def _stamp(value):
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except (TypeError, ValueError):
        return None


def _odds(value):
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) < 100:
        return None
    return 100 / (value + 100) if value > 0 else -value / (-value + 100)


def _read_json(path, max_bytes):
    with path.open('rb') as f:
        raw = f.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f'{path.name}: file exceeds size limit')
    return json.loads(raw)


def read_paper(day, root=PAPER_ROOT):
    path = Path(root) / f'{day.isoformat()}.json'
    if not path.exists():
        return None
    rec = _read_json(path, MAX_INPUT_BYTES)
    if (not isinstance(rec, dict) or rec.get('schema') != 1 or rec.get('day') != day.isoformat()
            or not isinstance(rec.get('games'), dict) or not isinstance(rec.get('players'), dict)
            or not isinstance(rec.get('scans'), list)):
        raise ValueError(f'{path.name}: invalid paper schema')
    if rec.get('demo'):
        raise ValueError(f'{path.name}: demo paper record')
    packed = rec.get('ev_prices_z1')
    if packed:
        decoder = zlib.decompressobj()
        raw = decoder.decompress(base64.b64decode(packed, validate=True), MAX_META_BYTES + 1)
        if len(raw) > MAX_META_BYTES or not decoder.eof or decoder.unused_data:
            raise ValueError(f'{path.name}: invalid/oversized EV metadata')
        rec['ev_prices'] = json.loads(raw)
    if 'ev_prices' in rec and not isinstance(rec['ev_prices'], dict):
        raise ValueError(f'{path.name}: invalid EV metadata')
    return rec


def _fresh_quotes(rec, pid, row, start, exclusions):
    close = row[6]
    if not isinstance(close, list) or len(close) < 8:
        exclusions['missing_close'] += 1
        return []
    scan_i = close[0]
    scans = rec['scans']
    if type(scan_i) is not int or not 0 <= scan_i < len(scans) or not isinstance(scans[scan_i], list) or not scans[scan_i]:
        exclusions['invalid_scan'] += 1
        return []
    at = _stamp(scans[scan_i][0])
    if not at or at >= start:
        exclusions['not_pregame'] += 1
        return []
    books = rec.get('books') or {}
    meta = (rec.get('ev_prices') or {}).get(pid)
    if meta:
        if not isinstance(meta, dict):
            exclusions['invalid_quote'] += 1
            return []
        result = []
        for code, q in sorted(meta.items()):
            book = books.get(code, code)
            if not isinstance(book, str) or not book or len(book) > 80 or not isinstance(q, list) or len(q) != 3:
                exclusions['invalid_quote'] += 1
                continue
            # Paired odds already have their own de-vig method. Never train a one-sided haircut on them.
            if q[1] is not None:
                exclusions['paired_quote'] += 1
                continue
            pp, ts = _odds(q[0]), _stamp(q[2])
            if pp is None:
                exclusions['invalid_quote'] += 1
                continue
            if not ts or ts > at or (at - ts).total_seconds() > MAX_AGE_MIN * 60:
                exclusions['stale_or_unverified'] += 1
                continue
            result.append((book, pp, 'exact'))
        return result
    # Legacy multi-book rows have a row-wide age, not the timestamp of an individual offer.
    # Legacy one-book age is rounded down to minutes. Require a conservative upper bound <=60.
    if close[4] != 1:
        exclusions['legacy_multibook_unverified'] += 1
        return []
    age, flags = close[6], close[7]
    if type(age) is not int or not 0 <= age < MAX_AGE_MIN or not isinstance(flags, str) or 's' in flags:
        exclusions['stale_or_unverified'] += 1
        return []
    book, p = books.get(close[3], close[3]), _odds(close[2])
    if not isinstance(book, str) or not book or len(book) > 80 or p is None:
        exclusions['invalid_quote'] += 1
        return []
    return [(book, p, 'legacy_one_book')]


def observations(rec, exclusions):
    """Yield a unique player-game/book outcome on one-sided fresh pregame quotes."""
    games, players = rec['games'], rec['players']
    team_game = {}
    ambiguous = set()
    for gid, game in games.items():
        if not isinstance(game, dict):
            continue
        for team in (game.get('away'), game.get('home')):
            if not team:
                continue
            if team in team_game:
                ambiguous.add(team)
            team_game[team] = gid
    # Earlier settlement code emitted a 'void' only when a dressed roster had been obtained.
    # A legacy game containing a void is thus evidence that participation was checked.
    legacy_verified = {team_game[r[1]] for r in players.values()
                       if isinstance(r, list) and len(r) >= 8 and r[7] == 'void'
                       and r[1] in team_game and r[1] not in ambiguous}
    for pid, row in players.items():
        if not isinstance(pid, str) or not pid.isdigit() or not isinstance(row, list) or len(row) < 8:
            exclusions['invalid_player'] += 1
            continue
        if row[7] == 'void':
            exclusions['void_player'] += 1
            continue
        if type(row[7]) is not int or row[7] not in (0, 1):
            exclusions['unsettled_player'] += 1
            continue
        gid = team_game.get(row[1])
        game = games.get(gid) or {}
        start = _stamp(game.get('start'))
        if row[1] in ambiguous or not game.get('closed') or not game.get('final') or not start:
            exclusions['unsettled_or_ambiguous_game'] += 1
            continue
        part = game.get('participation_verified')
        if not (part is True or (part is None and gid in legacy_verified)):
            exclusions['participation_unverified'] += 1
            continue
        seen = set()
        for book, p, source in _fresh_quotes(rec, pid, row, start, exclusions):
            if book in seen:
                continue
            seen.add(book)
            yield book, (rec['day'], gid, pid, p, row[7], source)


def _stats(rows):
    return {'n': len(rows), 'hits': sum(r[4] for r in rows), 'days': len({r[0] for r in rows}),
            'games': len({(r[0], r[1]) for r in rows}),
            'exact_quotes': sum(r[5] == 'exact' for r in rows),
            'legacy_one_book': sum(r[5] == 'legacy_one_book' for r in rows)}


def _enough(stats, n, days):
    return (stats['n'] >= n and stats['days'] >= days
            and stats['hits'] >= MIN_CLASS and stats['n'] - stats['hits'] >= MIN_CLASS)


def fit_factor(rows):
    """Fit training only, shrink toward fixed factor; no inflation of implied probabilities."""
    implied_sum = sum(r[3] for r in rows)
    prior_weight = PRIOR_OBSERVATIONS * implied_sum / len(rows)
    factor = (sum(r[4] for r in rows) + BASELINE_FACTOR * prior_weight) / (implied_sum + prior_weight)
    return min(MAX_FACTOR, max(MIN_FACTOR, factor))


def metrics(rows, factor):
    n = len(rows)
    if not n:
        return None
    probs = [(min(1 - 1e-9, max(1e-9, r[3] * factor)), r[4]) for r in rows]
    return {'brier': sum((p-y)**2 for p, y in probs) / n,
            'log_loss': -sum(y*math.log(p) + (1-y)*math.log1p(-p) for p, y in probs) / n,
            'predicted_rate': sum(p for p, _ in probs) / n,
            'actual_rate': sum(y for _, y in probs) / n}


def _profile(book, train, holdout):
    tr, va = _stats(train), _stats(holdout)
    out = {'book': book, 'train': tr, 'holdout': va, 'status': 'insufficient_data',
           'candidate_factor': None, 'baseline_metrics': metrics(holdout, BASELINE_FACTOR),
           'candidate_metrics': None}
    if not (_enough(tr, MIN_TRAIN, MIN_TRAIN_DAYS) and _enough(va, MIN_VALID, MIN_VALID_DAYS)):
        return out
    factor = fit_factor(train)  # no access to validation outcomes
    candidate = metrics(holdout, factor)
    baseline = out['baseline_metrics']
    supported = (baseline['brier'] - candidate['brier'] >= MIN_BRIER_GAIN
                 and baseline['log_loss'] - candidate['log_loss'] >= MIN_LOG_GAIN)
    out.update(status='supported_research_only' if supported else 'not_supported',
               candidate_factor=factor, candidate_metrics=candidate)
    return out


def build_report(as_of, root=PAPER_ROOT, previous=None):
    """30 earlier calendar days: first 23 for training, most recent 7 as time-separated holdout."""
    first, split = as_of - timedelta(days=WINDOW_DAYS), as_of - timedelta(days=HOLDOUT_DAYS)
    groups = defaultdict(lambda: ([], []))
    exclusions = Counter()
    source_days = []
    for offset in range(WINDOW_DAYS):
        day = first + timedelta(days=offset)
        rec = read_paper(day, root)
        if rec is None:
            continue
        source_days.append(day.isoformat())
        for book, r in observations(rec, exclusions):
            if book not in groups and len(groups) >= MAX_BOOKS:
                exclusions['book_limit'] += 1
                continue
            groups[book][int(day >= split)].append(r)
    profiles = [_profile(book, *groups[book]) for book in sorted(groups, key=lambda b: (b != 'DraftKings', b))]
    previous = previous or {}
    last_supported = dict(previous.get('last_supported') or {})
    for p in profiles:
        if p['status'] == 'supported_research_only':
            last_supported[p['book']] = {'as_of': as_of.isoformat(), 'factor': p['candidate_factor'],
                                         'train_n': p['train']['n'], 'holdout_n': p['holdout']['n'],
                                         'baseline_metrics': p['baseline_metrics'], 'candidate_metrics': p['candidate_metrics']}
    # Keep bounded prior successful research summaries, not an unbounded archive.
    last_supported = dict(sorted(last_supported.items(), key=lambda x: (x[1]['as_of'], x[0]), reverse=True)[:MAX_BOOKS])
    return {'schema': SCHEMA, 'as_of': as_of.isoformat(), 'mode': 'research_only',
            'baseline_factor': BASELINE_FACTOR, 'training_start': first.isoformat(),
            'training_end': (split - timedelta(days=1)).isoformat(), 'holdout_start': split.isoformat(),
            'holdout_end': (as_of - timedelta(days=1)).isoformat(), 'source_slates': len(source_days),
            'source_dates': source_days, 'profiles': profiles, 'exclusions': dict(sorted(exclusions.items())),
            'last_supported': last_supported, 'gates': {'train_n': MIN_TRAIN, 'holdout_n': MIN_VALID,
                'train_days': MIN_TRAIN_DAYS, 'holdout_days': MIN_VALID_DAYS, 'min_class': MIN_CLASS,
                'max_age_min': MAX_AGE_MIN, 'min_brier_gain': MIN_BRIER_GAIN, 'min_log_loss_gain': MIN_LOG_GAIN},
            'status': ('supported_research_only' if any(p['status']=='supported_research_only' for p in profiles)
                       else 'not_supported' if any(p['status']=='not_supported' for p in profiles) else 'insufficient_data')}


def read_report(path=REPORT_PATH):
    path = Path(path)
    if not path.exists():
        return None
    obj = _read_json(path, MAX_REPORT_BYTES)
    if (not isinstance(obj, dict) or obj.get('schema') != SCHEMA or obj.get('mode') != 'research_only'
            or not isinstance(obj.get('profiles'), list) or not isinstance(obj.get('last_supported'), dict)
            or obj.get('baseline_factor') != BASELINE_FACTOR):
        raise ValueError('invalid research report')
    date.fromisoformat(obj['as_of'])
    return obj


def _publish(report, path):
    raw = json.dumps(report, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
    if len(raw) > MAX_REPORT_BYTES:
        raise ValueError('research report exceeds byte cap')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.ev-cal-', delete=False) as out:
            temp = Path(out.name)
            out.write(raw)
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def update(now=None, root=PAPER_ROOT, path=REPORT_PATH):
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(ET)
    if local.hour < START_HOUR_ET:
        return 'before daily window'
    prev = read_report(path)
    today = local.date()
    if prev and date.fromisoformat(prev['as_of']) >= today:
        return 'already evaluated today'
    # Let the existing paper-settlement step finish yesterday's games before reading them.
    # After 10 ET, defer no further: incomplete games remain excluded and counted.
    yesterday = read_paper(today - timedelta(days=1), root)
    if local.hour < DEFER_UNTIL_HOUR_ET and yesterday and any(
            not g.get('final') for g in yesterday['games'].values() if isinstance(g, dict)):
        return 'waiting for prior slate settlement'
    report = build_report(today, root, prev)
    _publish(report, path)
    return report['status']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['update'])
    args = parser.parse_args()
    print('EV calibration research:', update())
