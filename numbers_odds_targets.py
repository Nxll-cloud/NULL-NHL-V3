"""Read-only Numbers + Odds overlay for Prediction Models.

Numbers picks are copied from the Numbers board. Existing Playbook anytime
estimates and the sportsbook estimate are shown separately. No new data fetches.
"""
from collections import Counter
from datetime import datetime, timezone
from html import escape
from math import isfinite
from statistics import median

import live_nextgoal_v56 as goal_model
import numbers_v58_ui as numbers
import odds_board_v61 as board
import odds_scorers_v59 as odds
import team_names   # V8.4: canonical team abbreviations

VISIBLE_SYSTEMS = ('model', 'np', 'books')


def _text(v):
    return '' if v is None else str(v).strip()


def _team(v):
    code = _text(v).upper()
    return team_names.canonical_abbr(code) or odds.suffix_team_code(code) or code   # V8.4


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


def _game_model(results, pair, game_id, pair_is_unique):
    """Full-game estimates from a single matching game and unambiguous player IDs."""
    matches = []
    for record in results or []:
        slate = (record or {}).get('slate') or {}
        slate_pair = _pair(slate)
        if slate_pair != pair:
            continue
        slate_id = _pid(slate.get('game_id') or slate.get('Game ID'))
        if (game_id and slate_id and game_id == slate_id) or (
                pair_is_unique and not (game_id and slate_id)):
            matches.append(record)
    if len(matches) != 1:
        return {}
    out = {}
    for r in (matches[0].get('result') or {}).get('players') or []:
        pid, team = _pid(r.get('pid')), _team(r.get('team'))
        try:
            rate = float(r.get('lam_game'))
        except (TypeError, ValueError):
            continue
        if pid and team in pair and isfinite(rate) and rate >= 0:
            key = (team, pid)
            situ = r.get('situ') or {}
            goalie, source = _text(situ.get('goalie')), _text(situ.get('goalie_source'))
            try:
                gm = float(situ.get('goalie_mult'))
            except (TypeError, ValueError):
                gm = None
            goalie_info = (goalie, source, gm) if goalie and gm is not None and isfinite(gm) and gm > 0 else None
            out.setdefault(key, set()).add((goal_model.p_anytime(rate), goalie_info))
    return {key: next(iter(values)) for key, values in out.items() if len(values) == 1}


def _tied_prices(prices):
    ties = {}
    for book, price in prices.items():
        ties.setdefault(price, []).append(book)
    return [(price, sorted(books)) for price, books in sorted(ties.items()) if len(books) >= 2]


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
        game_model = _game_model(results, game, game_id, pairs[game] == 1)
        targets = []
        for team in game:
            for i, p in enumerate(picks.get(team, []), 1):
                matches = _market_rows(p, all_players, market, game, game_id, pairs[game] == 1)
                prices = _market_prices(matches)
                values = [odds.no_vig(odds.implied(price)) for price in prices.values()]
                diff = board.interesting_candidate(prices)
                chance, goalie_info = game_model.get((team, _pid(p.get('player_id'))), (None, None))
                targets.append(dict(p, pick=i, prices=prices, consensus=median(values) if values else None,
                                    model_chance=chance, goalie_info=goalie_info, ties=_tied_prices(prices),
                                    tight=board.is_tight_cluster(prices), discrepancy=diff))
        targets.sort(key=lambda x: -(x['model_chance'] if x['model_chance'] is not None else -1.0))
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
.v55 .npo-list b{font-size:.98rem}
.v55 .npo-list .npo-chance{font-size:1.02rem;font-weight:800}
.v55 .npo-detail{margin-top:3px}
.v55 .npo-list .npo-detail summary{font-size:.8rem;font-weight:600;padding:3px 0}
.v55 .npo-flag{color:var(--warn,#ffb347);font-weight:700}
</style>"""


def section_html(games, source='', pp=None):
    e = lambda v: escape(_text(v))
    groups = []
    for game in games:
        rows = []
        for r in game['targets']:
            prices = r['prices']
            jersey = f' #{r["jersey"]}' if r.get('jersey') is not None else ''
            price_html = ' · '.join(f'{e(b)} {odds.price_label(p)}' for b, p in sorted(prices.items()))
            market = (f'Sportsbook consensus: {r["consensus"]:.1%} estimated · {len(prices)} books (rough margin adjustment)' if len(prices) >= 2
                      else f'{r["consensus"]:.1%} single-book reference (not consensus)' if prices
                      else 'Anytime odds unavailable')
            chance = r['model_chance']
            model = 'Playbook estimate unavailable' if chance is None else f'{chance:.1%} to score · Playbook estimate'
            goalie_info = r['goalie_info']
            matchup_note = 'Goalie adjustment unavailable'
            if goalie_info:
                goalie, source, gm = goalie_info
                tilt = 'Favorable' if gm > 1.005 else 'Tougher' if gm < .995 else 'Neutral'
                matchup_note = f'{tilt} goalie matchup: {goalie} ({source}) · {gm:.2f}× goal-rate factor'
            flags = []
            for price, books in r['ties']:
                flags.append(f'Tied at {odds.price_label(price)}: {e(", ".join(books))}')
            all_tied = len(r['ties']) == 1 and len(r['ties'][0][1]) == len(prices)
            if r['tight'] and not all_tied:
                flags.append('Tight across books')
            if r['discrepancy']:
                d = r['discrepancy']
                flags.append(f'Discrepancy: {100*d["gap"]:.1f} percentage points · '
                             f'{e(d["short_book"])} {odds.price_label(d["short_price"])} vs '
                             f'{e(d["long_book"])} {odds.price_label(d["long_price"])}'
                             f'{" · check line" if d["check_line"] else ""}')
            flag_html = ''.join(f'<small class="npo-flag">{flag}</small>' for flag in flags)
            pp_tag = pp.badge(game, r.get("team"), r.get("player_id")) if pp else ""
            rows.append(f'<li><b>{e(r["player"])}{e(jersey)}</b>{pp_tag}'
                        f'<span class="npo-chance">{e(model)}</span>'
                        f'<details class="npo-detail"><summary>Why this pick? Odds &amp; matchup</summary>'
                        f'<small>{e(matchup_note)}</small>'
                        f'<small>{e(market)}</small>{f"<small>{price_html}</small>" if price_html else ""}{flag_html}'
                        f'<small>{e(r["team"])} · {"Top pick" if r["pick"] == 1 else "Runner-up"} · '
                        f'{e(r["threat_raw"])} Numbers pts</small></details></li>')
        na = '<p>No Numbers targets available for this game.</p>'
        matchup = f'{e(game["away"])} @ {e(game["home"])}'
        groups.append(f'<details class="npo-game"{" open" if len(games) == 1 else ""}><summary>{matchup}</summary>'
                      + (f'<ul class="npo-list">{"".join(rows)}</ul>' if rows else na) + '</details>')
    data = f'<div class="npo-wrap">{"".join(groups)}</div>' if groups else '<p>No scheduled games available.</p>'
    src = f' Current odds source: {e(source)}.' if source else ''
    return (f'{CSS}<section class="pmc npo" aria-label="Numbers + Odds targets"><h3>Numbers + Odds targets</h3>'
            f'<p class="pmk">Numbers top picks and runners-up, sorted by the Playbook’s full-game chance of at least one goal.'
            f'{src} Numbers points are symbolic, not scoring probabilities. The goalie matchup is already included when available. Expand a player for sportsbook consensus, prices and matchup details. Book agreement does not change the Playbook estimate.</p>'
            f'{data}</section>')
