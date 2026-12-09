"""Paper-only Numbers longshot card; freeze pregame inputs and grade after the slate."""
from datetime import date, datetime, timedelta, timezone
from statistics import median, quantiles
from pathlib import Path
import json

import accuracy_v58 as acc
import anytime_challenger as ac
import books_picks_v59 as bp
import daily_patterns_v60 as dp
import numerology_overlay_v62 as numbers
import paper_log_v63 as paper
import odds_scorers_v59 as odds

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


MIN_BOOKS = 3
MAX_SPREAD = .30


def market_summary(prices):
    """Price consensus on raw implied probabilities; comparison uses probability points."""
    prices = {k: a for k, v in prices.items() if k and (a := odds.parse_american(v)) is not None}
    if len(prices) < MIN_BOOKS:
        return None
    implied = {b: odds.implied(a) for b, a in prices.items()}
    middle = median(implied.values())
    q1, _, q3 = quantiles(implied.values(), n=4, method='inclusive')
    shortest = max(implied, key=implied.get)
    longest = min(implied, key=implied.get)
    return {'books': prices, 'raw': middle, 'fair': odds.no_vig(middle),
            'wide': q3 - q1 >= .05, 'spread': max(implied.values()) - min(implied.values()),
            'shortest': shortest, 'longest': longest,
            'consensus_price': round(100 * (1 - middle) / middle) if middle <= .5 else -round(100 * middle / (1 - middle))}


def live_quotes(day, snapshot, frame, now):
    """Existing source data only. Select the most recent fresh yes quote per book and NHL ID."""
    games = snapshot.get('games') or []
    if snapshot.get('day') != day:
        return {}
    idx = odds.slate_index(games, snapshot.get('rankings') or [])
    quotes = odds.quotes_from_odds_api(frame, idx)
    found, price_map = {}, {}
    for q in quotes:
        ts = ac._time(q.get('updated'))
        pid, team, game = str(q.get('pid') or ''), q.get('team'), q.get('game')
        ab = odds.parse_american(q.get('american'))
        book = odds.book_name(q.get('book'))
        if not pid or idx['game_of'].get(team) != game or not game or ab is None or not q.get('book'):
            continue
        if not ts or not now - timedelta(hours=2) <= ts <= now:
            continue
        old = found.get((pid, book))
        if old is None or ts > old:
            found[(pid, book)] = ts
            price_map.setdefault(pid, {})[book] = ab
    return price_map


def paper_quotes(log, now):
    """Use the existing pregame paper log (no new network requests)."""
    if not log or any(g.get('closed') for g in log.get('games', {}).values()):
        return {}
    names, out = log.get('books') or {}, {}
    for pid, row in (log.get('players') or {}).items():
        close = row[paper.P['close']]
        if not close:
            continue
        stamp = ac._time(log['scans'][close[0]][0])
        age = close[6] if len(close) > 6 else None
        if (not stamp or not now - timedelta(hours=2) <= stamp <= now
                or not isinstance(age, (int, float))
                or not 0 <= age + (now - stamp).total_seconds() / 60 <= 120):
            continue
        out[pid] = {names[code]: a for code, a in (log.get('book_prices') or {}).get(pid, {}).items()
                    if code in names}
    return out


def build(day, snapshot, model, prices, models, markets, now, *, preview=False, log=None):
    if not snapshot or not model or not prices or snapshot.get('day') != day or model.get('day') != day:
        return None
    start = ac._time(model.get('first_start'))
    updated = ac._time(snapshot.get('updated_at'))
    mf = ac._time(model.get('frozen_at'))
    if (not start or not updated or not mf or not max(updated, mf) <= now < start
            or not ac._valid(model, ('frozen_at', 'snapshot_at'), acc.verify)):
        return None
    weight, n = ac.weight_for(models, markets, model, {'frozen_at': now.isoformat()})
    if weight is None:
        return None
    nmap = numbers.matches(snapshot.get('rankings'), snapshot.get('games'), day, dp.load()[0])
    membership = {}
    for game in snapshot.get('games', ()):
        for team in (game.get('Away'), game.get('Home')):
            membership.setdefault(team, []).append(str(game['Game ID']))
    pool = []
    for pid, name, team, model_p, *_ in model.get('players', ()):
        key = str(pid)
        p = ac._p(model_p)
        if p is None or len(membership.get(team, ())) != 1:
            continue
        if log is not None:
            row = (log.get('players') or {}).get(key)
            if not row or row[paper.P['team']] != team:
                continue
        market = market_summary(prices.get(key, {}))
        if not market or market['raw'] > odds.implied(MIN_PRICE) or market['spread'] >= MAX_SPREAD:
            continue
        # Experimental rule: reduce market influence by half when the middle half spans >=5 pp.
        # The full range is still shown, while one rogue quote cannot move the median or the IQR alone in a deep market.
        w = weight / 2 if market['wide'] else weight
        pool.append({'pid': pid, 'name': name, 'team': team, 'game': membership[team][0],
                     'p': round((1 - w) * p + w * market['fair'], 5),
                     'tags': numbers.chips(nmap.get(key), ('gem', 'pattern', 'lp')), 'market': market})
    picks, baseline = select([r for r in pool if r['tags']]), select(pool)
    if not picks:
        return None
    return {'day': day, 'mode': 'consensus-v1', 'frozen_at': None if preview else now.isoformat(), 'start': start.isoformat(),
            'training_slates': n, 'market_weight': weight, 'picks': picks, 'baseline': baseline, 'results': None}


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
        log = paper.load(day)
        data = build(day, acc._load_snap(day, acc.SNAP_DIR), acc.load_entry(day),
                     paper_quotes(log, now), models, markets, now, log=log)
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


def section_html(rec, games=()):
    """Home uses the regular parlay grid; full market data stays in the records."""
    import v55_ui as v5

    header = '<section class="sec npp npt"><div class="sh"><h3>Numbers Longshot Parlay'
    if not rec or rec.get('mode') != 'consensus-v1' or len(rec.get('picks', ())) != 4:
        return header + '</h3></div><div class="npp-empty"><b>No qualifying four-leg card yet</b></div></section>'

    game_by_id = {str(g.get('Game ID')): g for g in games}
    results = rec.get('results') or {}
    outcomes = {1: ('hit', '✓ Scored'), 0: ('dead', '✕ No goal'), 'void': ('pending', 'Did not play')}
    hits = misses = pending = 0
    cards = []
    for i, leg in enumerate(rec['picks'], 1):
        team = leg['team']
        game = game_by_id.get(str(leg['game']), {})
        home, away = game.get('Home'), game.get('Away')
        matchup = (f'{team} vs {away}' if team == home and away else
                   f'{team} @ {home}' if team == away and home else team)
        result = results.get(str(leg['pid']))
        state, label = outcomes.get(result, ('pending', '○ Pending'))
        hits += result == 1
        misses += result == 0
        pending += result is None
        tags = v5.chips([(tag, 'gem') for tag in leg['tags']])
        price = odds.price_label(leg['market']['consensus_price'])
        cards.append(f"""<article class="npp-leg npt-leg s-{state}" style="{v5.team_vars(team)}">
<div class="npp-top"><span class="npp-n">{i}</span>{v5.logo(team, 'npp-lg')}
<div class="npp-id"><b class="npp-name"><span class="npt-nm">{v5.esc(leg['name'])}</span></b><small>{v5.esc(matchup)}</small></div>
<span class="npp-st npt-st s-{state}">{label}</span></div>
<div class="npp-p"><span class="lbl">Chance to score</span><strong>{leg['p']:.1%}</strong></div>
<div class="cats">{v5.chip(f'Consensus {price}')}{tags}</div></article>""")

    state, label = ('pending', 'Live preview · not saved') if not rec.get('frozen_at') else (
        ('won', 'All 4 legs hit') if hits == 4 else ('busted', 'Parlay busted') if misses else
        ('pending', 'Settled') if results else ('pending', 'Saved'))
    counts = (f'<span class="npt-c c-hit">{hits} hit</span><span class="npt-c c-pend">{pending} pending</span>'
              f'<span class="npt-c c-dead">{misses} missed</span>')
    return (header + f' <span class="npp-ov npt-ov s-{state}">{label}</span></h3></div>'
            f'<div class="npp-sum npt-sum" title="Goal scoring includes overtime.">'
            f'<strong class="npt-hit">{hits} of 4 legs hit</strong><span class="npt-cs">{counts}</span></div>'
            f'<div class="npp-grid">{"".join(cards)}</div></section>')


def history(root=ROOT, through=None):
    """Display the same frozen tickets compared against no Numbers filter, never backfill."""
    entries = [r for p in sorted(root.glob('????-??-??.json'))
               if (through is None or p.stem <= through) and (r := load(p.stem, root)) and r.get('mode') == 'consensus-v1' and r.get('results')]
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
            f'Same consensus and price cutoff without the filter: {summary(entries, "baseline")}. '
            'Voids are excluded. This comparison does not establish an edge.')


if __name__ == '__main__':
    update()
