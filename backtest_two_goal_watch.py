"""Offline pregame 2+ goal benchmark using the Playbook's frozen accuracy archives.

This does NOT replay the live Two-Goal Watch heuristic: its game logs, PP ranks,
starter context and pregame ordering are not frozen together. These results are
reference baselines, not a claim that we improved the live watchlist.
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime
from pathlib import Path


def stamp(raw):
    try:
        d = datetime.fromisoformat(str(raw).replace('Z', '+00:00'))
        return d if d.tzinfo is not None else None
    except ValueError:
        return None


def poisson_two_from_anytime(prob):
    """P(G>=2) if G is Poisson and prob == P(G>=1). Not a calibrated forecast."""
    lam = -math.log1p(-prob)
    return 1 - math.exp(-lam) * (1 + lam)


def read_slate(entry):
    results = entry.get('results') or {}
    games = entry.get('games') or []
    frozen, start, shot = (stamp(entry.get(k)) for k in ('frozen_at', 'first_start', 'snapshot_at'))
    if (not entry.get('final') or entry.get('compacted') or not games
            or len(games) != len(set(games)) or len(games) != results.get('n_games')
            or not frozen or not start or not shot or max(frozen, shot) >= start):
        return None
    raw = entry.get('players') or []
    if not raw or len(raw) != entry.get('n_players'):
        return None
    try:
        seen = set()
        goals = {int(r[0]): int(r[3]) for r in results['scorers']}
        rows = []
        for pid, _, _, probability, _, stats_rank, *_ in raw:
            pid, probability = int(pid), float(probability)
            if pid in seen or not 0 < probability < 1:
                return None
            seen.add(pid)
            rows.append((pid, probability, int(stats_rank) if stats_rank else 10**9,
                         goals.get(pid, 0) >= 2))
        return {'day': entry['day'], 'games': len(games), 'rows': rows}
    except (TypeError, ValueError, KeyError, IndexError):
        return None


def summarize(slates, top=10):
    model_hits = np_hits = available = candidates = multi = 0
    brier_total = mean_prediction = 0.0
    slate_deltas = []
    for slate in slates:
        rows = slate['rows']
        m = sorted(rows, key=lambda r: (-r[1], r[0]))[:top]
        n = sorted(rows, key=lambda r: (r[2], r[0]))[:top]
        mh, nh = sum(r[3] for r in m), sum(r[3] for r in n)
        model_hits += mh
        np_hits += nh
        available += len(m)
        slate_deltas.append(mh - nh)
        for _, p1, _, y in rows:
            p2 = poisson_two_from_anytime(p1)
            brier_total += (p2 - y)**2
            mean_prediction += p2
            candidates += 1
            multi += y
    return {
        'nights': len(slates), 'games': sum(s['games'] for s in slates),
        'top_slots': available, 'model_top_hits': model_hits, 'np_top_hits': np_hits,
        'model_more_hits_nights': sum(d > 0 for d in slate_deltas),
        'np_more_hits_nights': sum(d < 0 for d in slate_deltas),
        'candidate_rows': candidates, 'multi_goal_rows': multi,
        'observed_2plus_rate': multi / candidates if candidates else None,
        'poisson_expected_2plus_rate': mean_prediction / candidates if candidates else None,
        'poisson_brier': brier_total / candidates if candidates else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, default=Path(__file__).resolve().parent / 'snapshots' / 'accuracy')
    parser.add_argument('--holdout', type=int, default=14, help='number of most recent eligible slates (default: 14)')
    args = parser.parse_args()
    if args.holdout < 1:
        parser.error('--holdout must be at least one')
    eligible, skipped = [], []
    for path in sorted(args.archive.glob('????-??-??.json')):
        try:
            slate = read_slate(json.loads(path.read_text()))
        except (OSError, ValueError):
            slate = None
        (eligible if slate else skipped).append(slate or path.stem)
    if len(eligible) <= args.holdout:
        parser.error('not enough eligible slates for an earlier and a held-out period')
    report = {}
    for k, slates in [('earlier', eligible[:-args.holdout]), ('holdout', eligible[-args.holdout:])]:
        report[k] = {'first_day': slates[0]['day'], 'last_day': slates[-1]['day'], **summarize(slates)}
    print(json.dumps({**report, 'skipped': skipped}, indent=2))


if __name__ == '__main__':
    main()
