"""Descriptive anytime-goal hit rates from settled, pregame Paper Logs."""
from datetime import date, datetime, timedelta

import paper_log_v63 as paper

BANDS = ('Below +150', '+150 to +249', '+250 to +399', '+400 to +599', '+600 and up')


def _stamp(value):
    try:
        result = datetime.fromisoformat(value)
        return result if result.tzinfo is not None else None
    except (TypeError, ValueError):
        return None


def _band(price):
    if type(price) is not int or -100 < price < 100:
        return None
    return sum(price >= bound for bound in (150, 250, 400, 600))


def summarize(before, records=None):
    """Use up to 30 calendar days strictly before the selected slate. Count one settled, priced player per date."""
    cutoff = date.fromisoformat(before)
    start = str(cutoff - timedelta(days=30))
    if records is None:
        records = paper.load_range(start, str(cutoff - timedelta(days=1)))
    totals = [[0, 0] for _ in BANDS]
    dates, games, books, seen, multibook_days = set(), set(), set(), set(), set()
    for rec in records:
        day = rec.get('day') or ''
        if not start <= day < before:
            continue
        for player in paper.expanded(rec):
            gid = player.get('gid')
            game = (rec.get('games') or {}).get(gid) or {}
            obs = player.get('close') or {}
            result = player.get('res')
            key = day, player['pid']
            idx = _band(obs.get('best_odds'))
            seen_at, starts_at = _stamp(obs.get('at')), _stamp(game.get('start'))
            if (key in seen or type(result) is not int or result not in (0, 1) or idx is None
                or not game.get('final') or not seen_at or not starts_at or seen_at >= starts_at or not obs.get('book')):
                continue
            seen.add(key)
            dates.add(day)
            games.add((day, gid))
            books.update(obs.get('book_prices') or (obs['book'],))
            if len(obs.get('book_prices') or {}) > 1:
                multibook_days.add(day)
            totals[idx][0] += result
            totals[idx][1] += 1
    return {'rows': [{'Odds range': label, 'Scored / played': f'{hits} / {n}',
                      'Scored %': f'{hits / n:.0%}' if n else '—'} for label, (hits, n) in zip(BANDS, totals)],
            'n': len(seen), 'games': len(games), 'dates': sorted(dates), 'books': sorted(books), 'multibook_slates': len(multibook_days)}


def market_outlook(odds, games, now, limit=10):
    """An untrained anytime-goal baseline from available pregame book prices, not a live or historical adjustment."""
    starts = {}
    for game in games:
        away, home = game.get('Away'), game.get('Home')
        starts[f'{away} @ {home}'] = _stamp(game.get('Start (UTC)'))
    picks = {}
    for row in (odds or {}).get('rows') or ():
        game, pid = row.get('game'), row.get('pid')
        start = starts.get(game)
        stamp = _stamp(row.get('updated'))
        phase = row.get('phase')
        if not pid or not start or now >= start or (stamp and (stamp >= start or stamp > now)) or phase in ('live','final'):
            continue
        books = {name: price for name, price in (row.get('books') or {}).items() if _band(price) is not None}
        chance = row.get('consensus')
        if not books or not isinstance(chance, (int,float)) or not 0 < chance <= 1:
            continue
        freq = max(list(books.values()).count(v) for v in set(books.values()))
        agreement = 'One book' if len(books) == 1 else f'{freq}/{len(books)} exact match' if freq > 1 else 'No exact tie'
        key = (game, str(pid))
        previous = picks.get(key)
        if previous is None or len(books) > previous[1]:
            picks[key] = (chance,len(books),row['player'],game,agreement)
    return [{'Player': name, 'Matchup': game, 'Market chance': f'{p:.0%}', 'Books': n, 'Price agreement': agreement}
            for p,n,name,game,agreement in sorted(picks.values(), key=lambda v: (-v[0],-v[1],v[2]))[:limit]]
