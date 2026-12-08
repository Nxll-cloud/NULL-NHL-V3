"""Read-only Numbers + Odds overlay for Prediction Models.

Numbers rank is copied from the Numbers board; current prices neither change that
rank nor turn symbolic points into a probability. No additional data fetches.
"""
from collections import Counter
from datetime import datetime, timezone
from html import escape
from statistics import median

import numbers_v58_ui as numbers
import odds_board_v61 as board
import odds_scorers_v59 as odds

VISIBLE_SYSTEMS = ('model', 'np', 'books')


def _text(v):
    return '' if v is None else str(v).strip()


def _team(v):
    code = _text(v).upper()
    return odds.suffix_team_code(code) or code


def _pid(v):
    s = _text(v).removesuffix('.0')
    return s.lstrip('0') if s.isascii() and s.isdecimal() else ''


def _pair(game):
    return _team(game.get('away') or game.get('Away')), _team(game.get('home') or game.get('Home'))


def _pair_from_market(row):
    away, sep, home = _text(row.get('game')).partition('@')
    return (_team(away), _team(home)) if sep else ('', '')


def _market_rows(player, all_players, market, game, game_id, pair_is_unique):
    """Use NHL ID in this game first. Fall back only for un-ID'd rows when a
    name is unique on the same team and the row unambiguously belongs to the game."""
    pid, team, key = _pid(player.get('player_id')), _team(player.get('team')), odds.norm_name(player.get('player'))
    if not (pid and team and key):
        return []
    namesakes = {_pid(p.get('player_id')) or ('unknown', i) for i, p in enumerate(all_players)
                 if _team(p.get('team')) == team and odds.norm_name(p.get('player')) == key}
    found = []
    for row in market:
        row_id, row_team, row_game = _pid(row.get('pid')), _team(row.get('team')), _pid(row.get('game_id'))
        if row_team and row_team != team:
            continue
        row_pair = _pair_from_market(row)
        if row_game and game_id:
            if row_game != game_id or (all(row_pair) and row_pair != game):
                continue
        elif not pair_is_unique or row_pair != game:
            continue
        if row_id:
            if row_id == pid:
                found.append(row)
        elif row_team == team and namesakes == {pid} and odds.norm_name(row.get('player')) == key:
            # A jersey on a name-only quote must agree when both are available.
            jersey = odds.suffix_jersey(row.get('player'))
            if jersey is None or player.get('jersey') is None or str(jersey) == str(player['jersey']):
                found.append(row)
    return found


def _stamp(value):
    try:
        stamp = datetime.fromisoformat(_text(value).replace('Z', '+00:00'))
        return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def _market_prices(found):
    """Projected Scorers normally has one row per player. If it supplies two
    equally recent conflicting prices for one book, omit that book rather than
    invent a winner; distinct books and unambiguous current quotes are retained."""
    offers = {}
    for row in found:
        stamp = _stamp(row.get('updated'))
        for name, value in (row.get('books') or {}).items():
            price, book = board.american(value), board.book_name(name)
            if price is None or not book:
                continue
            seen = offers.get(book)
            if seen is None or stamp > seen[0]:
                offers[book] = (stamp, {price})
            elif stamp == seen[0]:
                seen[1].add(price)
    return {book: next(iter(values)) for book, (_, values) in offers.items() if len(values) == 1}


def build(boards, schedule, results, market_data):
    """One group per scheduled game; exact Numbers picks plus matched anytime odds."""
    by_pair = {}
    for b in boards or []:
        by_pair.setdefault(_pair(b.get('game') or {}), []).append(b)
    pairs = Counter(_pair(g) for g in schedule or [])
    market = (market_data or {}).get('rows') or []
    model_p = numbers.model_p_from_results(results)
    output = []
    for g in schedule or []:
        game = _pair(g)
        if not all(game):
            continue
        candidates = by_pair.get(game, [])
        # The Number boards don't carry a game ID. An unambiguous same-day pair
        # maps to the schedule ID; a repeated pair needs an exact start match.
        if len(candidates) > 1 or pairs[game] > 1:
            start = g.get('Start (UTC)') or g.get('start')
            candidates = [b for b in candidates if start and b['game'].get('start') == start]
        b = candidates[0] if len(candidates) == 1 else {}
        all_players = b.get('all_players') or b.get('players') or []
        # These are the exact same ranking function and tie-break inputs as Numbers.
        picks = numbers.top_picks_per_team([all_players], model_p)
        game_id = _pid(g.get('Game ID') or g.get('game_id'))
        targets = []
        for team in game:
            for i, p in enumerate(picks.get(team, []), 1):
                matches = _market_rows(p, all_players, market, game, game_id, pairs[game] == 1)
                prices = _market_prices(matches)
                values = [odds.no_vig(odds.implied(price)) for price in prices.values()]
                diff = board.interesting_candidate(prices)
                targets.append(dict(p, pick=i, prices=prices, consensus=median(values) if values else None,
                                    tight=board.is_tight_cluster(prices), discrepancy=diff))
        output.append({'away': game[0], 'home': game[1], 'game_id': game_id, 'targets': targets})
    return output


CSS = """<style>
.v55 .pm:has(> .npo){grid-template-columns:repeat(3,minmax(0,1fr))}
.v55 .pm > .npo{min-width:0;overflow-wrap:anywhere;grid-column:1/-1;order:1}
@media(max-width:950px){.v55 .pm:has(> .npo){grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:650px){.v55 .pm:has(> .npo){grid-template-columns:minmax(0,1fr)}}
.v55 .npo-wrap{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,16rem),1fr));gap:10px}
.v55 .npo-game{min-width:0;border:1px solid var(--line,#38445f);border-radius:10px;padding:8px 10px}
.v55 .npo-game summary{cursor:pointer;font-weight:700;padding:5px 0}
.v55 .npo-list{list-style:none;margin:0;padding:0}
.v55 .npo-list li{border-top:1px solid var(--line,#38445f);padding:9px 0}
.v55 .npo-list span,.v55 .npo-list small{display:block;font-size:.82rem;line-height:1.5;white-space:normal}
.v55 .npo-list b{font-size:.93rem}
.v55 .npo-flag{color:var(--warn,#ffb347);font-weight:700}
</style>"""


def section_html(games, source=''):
    e = lambda v: escape(_text(v))
    groups = []
    for game in games:
        rows = []
        for r in game['targets']:
            prices = r['prices']
            jersey = f' #{r["jersey"]}' if r.get('jersey') is not None else ''
            price_html = ' · '.join(f'{e(b)} {odds.price_label(p)}' for b, p in sorted(prices.items()))
            market = (f'{len(prices)} books · {r["consensus"]:.1%} estimated no-vig consensus' if len(prices) >= 2
                      else f'1 book · {r["consensus"]:.1%} single-book reference (not consensus)' if prices
                      else 'Anytime odds unavailable')
            flags = ''
            if r['tight']:
                flags = '<small class="npo-flag">Tight across books</small>'
            elif r['discrepancy']:
                d = r['discrepancy']
                flags = (f'<small class="npo-flag">Discrepancy · {d["gap"]:.1%} implied-chance gap'
                         f'{" · check line" if d["check_line"] else ""}</small>')
            rows.append(f'<li><b>{e(r["player"])}{e(jersey)}</b>'
                        f'<span>{e(r["team"])} · {"Top pick" if r["pick"] == 1 else "Runner-up"} · '
                        f'{e(r["threat_raw"])} Numbers pts</span>'
                        f'<small>{e(market)}</small>{f"<small>{price_html}</small>" if price_html else ""}{flags}</li>')
        na = '<p>No Numbers targets available for this game.</p>'
        matchup = f'{e(game["away"])} @ {e(game["home"])}'
        groups.append(f'<details class="npo-game"{" open" if len(games) == 1 else ""}><summary>{matchup}</summary>'
                      + (f'<ul class="npo-list">{"".join(rows)}</ul>' if rows else na) + '</details>')
    data = f'<div class="npo-wrap">{"".join(groups)}</div>' if groups else '<p>No scheduled games available.</p>'
    src = f' Current odds source: {e(source)}.' if source else ''
    return (f'{CSS}<section class="pmc npo" aria-label="Numbers + Odds targets"><h3>Numbers + Odds targets</h3>'
            f'<p class="pmk">Top pick and runner-up per team on the Numbers board, with anytime-goal odds alongside.'
            f'{src} Numbers points are symbolic, not scoring probabilities; tight prices and discrepancies describe book agreement only.</p>'
            f'{data}</section>')
