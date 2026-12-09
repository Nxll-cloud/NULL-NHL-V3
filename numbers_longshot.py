"""Paper-only Numbers longshot card; freeze pregame inputs and grade after the slate."""
from datetime import date, datetime, timedelta, timezone
from html import escape
from math import prod
from pathlib import Path
import json

import accuracy_v58 as acc
import anytime_challenger as ac
import books_picks_v59 as bp
import daily_patterns_v60 as dp
import numerology_overlay_v62 as numbers
import paper_log_v63 as paper

ROOT = acc.SNAP_DIR / 'numbers_longshot'
MIN_PRICE = 300
START_DAY = '2026-12-09'


def load(day, root=ROOT):
    try:
        if date.fromisoformat(day).isoformat() != day:
            return None
        rec = json.loads((root / (day + '.json')).read_text())
        return rec if rec.get('day') == day else None
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def select(pool):
    """Raise game diversity first. Take at most one player per team, ranked by p."""
    chosen, teams, games = [], set(), set()
    ranked = sorted(pool, key=lambda x: (-x['p'], x['pid']))
    for distinct in (True, False):
        for r in ranked:
            if r['team'] in teams or (distinct and r['game'] in games):
                continue
            chosen.append(r)
            teams.add(r['team'])
            games.add(r['game'])
            if len(chosen) == 4:
                return sorted(chosen, key=lambda x: (-x["p"], x["pid"]))
    return []


def build(day, snapshot, model, market, log, models, markets, now):
    if not all((snapshot, model, market, log)) or any(x.get('day') != day for x in (snapshot, model, market, log)):
        return None
    start = ac._time(model.get('first_start'))
    updated = ac._time(snapshot.get('updated_at'))
    if not start or not updated or not updated <= now < start or any(g.get('closed') for g in log.get('games', {}).values()):
        return None
    ranked = ac.forecast(model, market, models, markets)
    if not ranked:
        return None
    # All inputs actually existed when the card was selected.
    if any(not t or t > now for t in [ac._time(model.get('frozen_at')), ac._time(market.get('frozen_at')),
                                     ac._time(market.get('odds_updated'))]):
        return None
    nmap = numbers.matches(snapshot.get('rankings'), snapshot.get('games'), day, dp.load()[0])
    membership = {}
    for game in snapshot.get('games', ()):
        for team in (game.get('Away'), game.get('Home')):
            membership.setdefault(team, []).append(str(game['Game ID']))
    by_book = {}
    players = log.get('players') or {}
    for pid, name, team, p in ranked['rows']:
        key = str(pid)
        row = players.get(key)
        if not row or row[paper.P['team']] != team or len(membership.get(team, ())) != 1:
            continue
        last = row[paper.P['close']]
        if not last:
            continue
        scan = ac._time(log['scans'][last[0]][0])
        if not scan or scan > now or now - scan > timedelta(hours=12):
            continue
        tags = numbers.chips(nmap.get(key), ('gem', 'pattern', 'lp'))
        r = {'pid': pid, 'name': name, 'team': team, 'game': membership[team][0],
             'p': round(p, 5), 'tags': tags, 'scan': scan.isoformat()}
        for code, odds in (log.get('book_prices') or {}).get(key, {}).items():
            if code in log.get('books', {}) and isinstance(odds, (int, float)) and odds >= MIN_PRICE:
                by_book.setdefault(code, []).append(dict(r, odds=int(odds)))
    alternatives = {}
    for code, pool in by_book.items():
        picks = select([r for r in pool if r['tags']])
        if picks:
            alternatives[code] = picks
    if not alternatives:
        return None
    code = min(alternatives, key=lambda k: (-len({x['game'] for x in alternatives[k]}),
                                             -prod(x['p'] for x in alternatives[k]), k))
    return {'day': day, 'frozen_at': now.isoformat(), 'start': start.isoformat(),
            'book': log['books'][code], 'model_market_source': ranked['source'], 'picks': alternatives[code],
            'baseline': select(by_book[code]), 'results': None}


def settle(rec, log, model):
    if rec.get('results') is not None or not log or not model or not model.get('final'):
        return rec
    official = (model.get('results') or {}).get('strict_games') or {}
    legs = {str(x['pid']): x for group in ('picks', 'baseline') for x in rec[group]}
    outcomes = {}
    for pid, leg in legs.items():
        game = official.get(leg['game']) or {}
        row = (log.get('players') or {}).get(pid)
        if not game.get('final') or not game.get('verified') or not row:
            return rec
        result = row[paper.P['res']]
        if result not in (0, 1, 'void') or (result == 1) != (int(pid) in game['scorers']):
            return rec
        outcomes[pid] = result
    return dict(rec, results=outcomes)


def update(root=ROOT, now=None):
    now = now or datetime.now(timezone.utc)
    day = acc.eastern_today(now).isoformat()
    if day >= START_DAY and not load(day, root):
        models, markets = acc.load_all(), bp.load_all()
        data = build(day, acc._load_snap(day, acc.SNAP_DIR), acc.load_entry(day), bp.load(day),
                     paper.load(day), models, markets, now)
        if data:
            root.mkdir(parents=True, exist_ok=True)
            (root / (day + '.json')).write_text(json.dumps(data, ensure_ascii=False, allow_nan=False))
    for path in sorted(root.glob('????-??-??.json')):
        data = load(path.stem, root)
        if data and not data.get('results'):
            settled = settle(data, paper.load(path.stem), acc.load_entry(path.stem))
            if settled != data:
                path.write_text(json.dumps(settled, ensure_ascii=False, allow_nan=False))
        if path.stem < (now.date() - timedelta(days=90)).isoformat():
            path.unlink()


def home_html(rec):
    header = '<section class="sec"><div class="sh"><h3>Numbers Longshot Parlay</h3></div>'
    if not rec:
        return header + '<p>No saved four-leg card for this slate. It needs four Numbers matches from different teams at +300 or longer at one book.</p></section>'
    out = []
    for leg in rec['picks']:
        tag = escape(' · '.join(leg['tags']))
        who = escape(f"{leg['name']} · {leg['team']}")
        result = (rec.get('results') or {}).get(str(leg['pid']))
        state = {1: ' · Scored', 0: ' · No goal', 'void': ' · Did not play'}.get(result, '')
        out.append(f'<li><b>{who}</b> · +{leg["odds"]} · {leg["p"]:.0%}{state}<br><small>{tag}</small></li>')
    games = len({leg['game'] for leg in rec['picks']})
    return (header + f'<p>{escape(rec["book"])} · paper only · {games} games · at least one goal (OT counts)</p>'
            + '<ol>' + ''.join(out) + '</ol>'
            + '<p>Percentages estimate each player’s scoring chance. Numbers matches filter the list without boosting those chances. '
              'Saved individual prices do not confirm a combined quote or ticket.</p></section>')


def history(root=ROOT, through=None):
    """Display the same frozen tickets compared against no Numbers filter, never backfill."""
    entries = [r for p in sorted(root.glob('????-??-??.json'))
               if (through is None or p.stem <= through) and (r := load(p.stem, root)) and r.get('results')]
    def summary(rows, group):
        hits = legs = wins = cards = 0
        for row in rows:
            vals = [row['results'][str(x['pid'])] for x in row[group]]
            hits += vals.count(1)
            legs += sum(v != 'void' for v in vals)
            cards += 'void' not in vals
            wins += vals == [1, 1, 1, 1]
        return f'{hits}/{legs} legs · {wins}/{cards} complete four-leg hits'
    if not entries:
        return 'No graded Numbers Longshot cards yet.'
    return (f'{len(entries)} settled slates. Numbers filter: {summary(entries, "picks")}. '
            f'Same book and price cutoff without the filter: {summary(entries, "baseline")}. '
            'Voids are excluded. This comparison does not establish an edge.')


if __name__ == '__main__':
    update()
