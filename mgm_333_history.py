"""Read-only BetMGM +333 anytime-goal study from Paper Log closing observations."""
from collections import Counter
from datetime import date, timedelta
from html import escape
from statistics import median, mean
from zoneinfo import ZoneInfo

import paper_log_v63 as paper
from odds_range_history import _stamp

TARGET = 333
NEAR_LOW, NEAR_HIGH = 300, 365
DAYS = 30


def _quotes(record):
    """Only settled skaters with a provably pregame, explicitly identified BetMGM quote."""
    games = record.get('games') or {}
    for player in paper.expanded(record):
        if not player:
            continue
        game = games.get(player.get('gid')) or {}
        close = player.get('close') or {}
        result = player.get('res')
        at, start = _stamp(close.get('at')), _stamp(game.get('start'))
        if type(result) is not int or result not in (0, 1) or not game.get('final') or not at or not start or at >= start:
            continue
        # No inference from consensus/best price, unrelated books, or the book count.
        prices = {p for name, p in (close.get('book_prices') or {}).items()
                  if ''.join(c for c in name.casefold() if c.isalnum()) in ('betmgm', 'mgm')
                  and type(p) is int and (p >= 100 or p <= -100)}
        if len(prices) != 1:
            continue
        yield player, game, prices.pop(), result


def summarize(selected, records=None):
    """30 historical days strictly before selected; show selected settled traits separately."""
    selected = str(selected)
    end = date.fromisoformat(selected)
    start = str(end - timedelta(days=DAYS))
    if records is None:
        records = paper.load_range(start, selected)
    counts = {'exact': [0, 0], 'nearby': [0, 0]}
    seen, days, selected_players = set(), set(), []
    positions, matchups = Counter(), Counter()
    for rec in records:
        day = rec.get('day') or ''
        if not start <= day <= selected:
            continue
        for player, game, price, result in _quotes(rec):
            key = day, player['gid'], player['pid']
            if key in seen:
                continue
            seen.add(key)
            if day == selected:
                if price == TARGET:
                    selected_players.append(player['name'])
                    if pos := player.get('pos'):
                        positions[pos] += 1
                    if game.get('away') and game.get('home'):
                        matchups[f"{game['away']} @ {game['home']}"] += 1
                continue
            days.add(day)
            if price == TARGET:
                group = counts['exact']
            elif NEAR_LOW <= price <= NEAR_HIGH:
                group = counts['nearby']
            else:
                continue
            group[0] += result
            group[1] += 1
    return {'counts': counts, 'days': len(days), 'selected_players': sorted(selected_players),
            'positions': dict(positions), 'matchups': dict(matchups)}


def _pid(value):
    raw = str(value or '').split('.0', 1)[0] if str(value).endswith('.0') else str(value or '')
    return int(raw) if raw.isdecimal() and int(raw) > 0 else None


def board_market(quotes, games, day, rankings=(), now=None, first_quotes=None):
    """Use Odds' own consolidation. Keep markets separate; metadata needs an unambiguous NHL ID."""
    import odds_board_v61 as board
    import odds_scorers_v59 as oddsc

    all_games = list(games or []) or board.games_from_quotes(quotes)
    if not all_games and first_quotes is not None:
        all_games = board.games_from_quotes(first_quotes)
    index = oddsc.slate_index(all_games, rankings)
    jerseys = board.jersey_index(rankings)
    rows = []
    for market, frame in [(board.ANYTIME_GOAL, quotes), (board.FIRST_GOAL, first_quotes)]:
        canonical, _ = board.normalize(frame, all_games, day, now=now, market_filter=market)
        for q in board.build_rows(canonical, jerseys=jerseys):
            if not board.is_mgm_333(q):
                continue
            teams = (q['away'], q['home'])
            team = q.get('team_code')
            matches = [c for c in oddsc._people_for(index, q['label'], (team,) if team in teams else teams, has_team=True)
                       if c['team'] in teams]
            player = matches[0] if len(matches) == 1 else {}
            rows.append({'game': f'{teams[0]} @ {teams[1]}', 'player': q['label'], 'books': q['prices'],
                         'phase': q['state'], 'market': q['market'], 'team': player.get('team') or team,
                         'pid': player.get('pid'), 'position': player.get('position')})
    return {'rows': rows}, all_games

def slate_profile(odds, games, now, birth_countries=None, stories=(), numbers=None, *, logs=None, pp=None, ctx=None, include_started=False):
    """Current, upcoming game group. Use only identified players for source joins."""
    from situational_v58 import starter_for, starting_goalie_label

    game_rows = {f"{g.get('Away')} @ {g.get('Home')}": g for g in games}
    starts = {key: _stamp(g.get('Start (UTC)')) for key, g in game_rows.items()}
    birth_countries = birth_countries or {}
    numbers = numbers or {}
    story_by_pid = {}
    for story in stories:
        if (pid := _pid(story.get('pid'))) and story.get('source') and story.get('story'):
            note = f"{story['story']} ({story['source']})"
            story_by_pid.setdefault(pid, {})[note] = story.get('tag') or ''
    players, positions, countries, tags, symbolic = {}, Counter(), Counter(), Counter(), Counter()
    matchups, goalies, units = Counter(), Counter(), Counter()
    for row in (odds or {}).get('rows') or ():
        game, stamp = row.get('game'), _stamp(row.get('updated'))
        start = starts.get(game)
        started = bool(start and now >= start) or row.get('phase') in ('live', 'final')
        if not start or (started and not include_started):
            continue
        if stamp and (stamp > now or (not include_started and stamp >= start)):
            continue
        if (row.get('books') or {}).get('BetMGM') != TARGET or not row.get('player'):
            continue
        pid = _pid(row.get('pid'))
        key = game, pid or (row.get('team'), row['player'])
        if key in players:
            market = row.get('market')
            if market and market not in players[key]['Markets']:
                players[key]['Markets'].append(market)
            continue
        position = row.get('position') or ''
        position = 'D' if position.upper() in ('D', 'LD', 'RD', 'DEFENSE', 'DEFENSEMAN') else position
        country = birth_countries.get(pid) if pid else None
        notes = story_by_pid.get(pid, {}) if pid else {}
        if position:
            positions[position] += 1
        if country:
            countries[country] += 1
        tags.update({tag for tag in notes.values() if tag})
        num = numbers.get(pid) or {}
        chips = num.get('matches') or ()
        symbolic.update(set(chips))
        matchups[game] += 1
        g = game_rows[game]
        team = row.get('team')
        opponent = next((t for t in (g['Away'], g['Home']) if t != team), None) if team in (g['Away'], g['Home']) else None
        starter = starter_for(ctx, team, opponent) if opponent else None
        goalie = starting_goalie_label(starter) if starter else ''
        if goalie:
            goalies[(game, opponent, goalie)] += 1
        assignment = pp.assignment(g, team, pid) if pp and team and pid else None
        unit = f'Projected PP{assignment[0]}' if assignment else ''
        if unit:
            units[unit] += 1
        other = {book: price for book, price in (row.get('books') or {}).items() if book != 'BetMGM'
                 and type(price) is int and abs(price) >= 100}
        prices = list(other.values())
        probs = [100 / (100 + p) if p > 0 else -p / (100 - p) for p in prices]
        gap = f'{(max(probs) - min(probs)) * 100:.1f} pts across other books' if len(probs) > 1 else ''
        comparison = (f'{len(prices)} other book(s) · {prices.count(TARGET)} exact ties · '
                      f'{median(probs):.0%} median implied (before margin adjustment)' + (f' · {gap}' if gap else '')
                      if prices else 'No other book reported')
        game_day = start.astimezone(ZoneInfo('America/New_York')).date().isoformat()
        last = [x for x in (logs or {}).get(pid, ()) if x.get('date') and x.get('date') < game_day
                and type(x.get('shots')) is int][-5:]
        toi = [x['toi_seconds'] for x in last if type(x.get('toi_seconds')) is int]
        form = f"{sum(x['shots'] for x in last)} SOG in last {len(last)}" if last else ''
        if toi:
            form += f' · {mean(toi) / 60:.1f} min/game ({len(toi)} with TOI)'
        players[key] = {'Player': row['player'], 'Matchup': game, 'Pos': position or '—',
                        'Jersey': num.get('jersey', '—'), 'Life Path': num.get('life_path', '—'),
                        'Symbolic matches': ' · '.join(chips) or ('None' if num.get('known') else '—'),
                        'Birth country': country or '—', 'Sourced storylines': ' · '.join(notes) or '—',
                        'Books': comparison, 'Role': unit, 'Recent': form, 'Goalie': goalie,
                        'Markets': [row.get('market') or 'Anytime goal'], 'Started': started}
    return {'rows': list(players.values()), 'positions': dict(positions),
            'birth_countries': dict(countries), 'storyline_tags': dict(tags), 'symbolic_matches': dict(symbolic),
            'matchups': dict(matchups), 'units': dict(units),
            'goalies': {f'{label} · {game}': n for (game, _, label), n in goalies.items()}}


def cached_slate_context(day, odds):
    """Reuse Storylines' existing NHL profiles and completed slate jobs; no new fetches."""
    import storylines_v58 as sl
    ids = {_pid(row.get('pid')) for row in (odds or {}).get('rows') or ()
           if (row.get('books') or {}).get('BetMGM') == TARGET} - {None}
    countries = {}
    for pid in ids:
        ok, landing = sl._STORE.get('landing', f'player/{pid}/landing')
        if ok and isinstance(landing, dict) and landing.get('birthCountry'):
            countries[pid] = landing['birthCountry']
    with sl._LOCK:
        jobs = [j for k, j in sl._JOBS.items() if k and k[0] == day and j.result]
        stories = (jobs[-1].result.get('rows') or []) if jobs else []
    return countries, stories


def numbers_context(rankings, games, day, registry=()):
    """Use the app's established match classifiers and already-loaded jersey and DOB."""
    import jersey_v61 as jersey
    import lifepath_v61 as life
    import numerology_overlay_v62 as overlay

    matches = overlay.matches(rankings, games, day, registry)
    return {
        pid: {'jersey': jersey.text(row.get('Jersey')), 'life_path': life.text(life.chain(row.get('Birth date'))),
              'matches': overlay.chips(matches.get(str(pid)), ('gem', 'pattern', 'lp')),
              'known': str(pid) in matches}
        for row in (rankings or ()) if (pid := _pid(row.get('Player ID')))
    }


def section_html(profile):
    """Responsive Predictions preview. Escapes all feed/roster text."""
    esc = lambda x: escape(str(x))
    shared = []
    for title, key in [('Positions', 'positions'), ('Birth countries', 'birth_countries'),
                       ('Same game', 'matchups'), ('Same opposing goalie', 'goalies'),
                       ('Power play', 'units'), ('Storylines', 'storyline_tags'), ('Numbers', 'symbolic_matches')]:
        items = [f'{label} ({n})' for label, n in sorted(profile[key].items()) if n > 1]
        if items:
            shared.append(f'<li><b>{title}:</b> {esc(" · ".join(items))}</li>')
    cards = []
    for row in profile['rows']:
        lines = [f'<small><b>Books ({esc(row["Markets"][0])}):</b> {esc(row["Books"])}</small>']
        hockey = ' · '.join(row[k] for k in ('Role', 'Recent', 'Goalie') if row[k])
        if hockey:
            lines.append(f'<small><b>On ice:</b> {esc(hockey)}</small>')
        lines.append(f'<small><b>Numbers:</b> Jersey {esc(row["Jersey"])} · Life Path {esc(row["Life Path"])}'
                     f' · Slate matches: {esc(row["Symbolic matches"])}</small>')
        if row['Sourced storylines'] != '—':
            lines.append(f'<small><b>Storyline:</b> {esc(row["Sourced storylines"])}</small>')
        cards.append(f'<details class="mgm333-player"><summary><b>{esc(row["Player"])}</b>'
                     f'<small>{esc(" · ".join(row[k] for k in ("Matchup", "Pos", "Birth country") if row[k] != "—"))}'
                     f' · {esc(", ".join(row["Markets"]))}{" · Started; board quote may be stale" if row["Started"] else ""}</small>'
                     f'</summary>{"".join(lines)}</details>')
    content = ('<ul>' + ''.join(shared) + '</ul>' if shared else '<p>No repeated traits in available data.</p>')
    if cards:
        content += '<div class="mgm333-grid">' + ''.join(cards) + '</div>'
        content += '<small>Shot totals are volume, not location. Missing data is left blank. These patterns do not change projections.</small>'
    else:
        content = '<p>No exact BetMGM +333 anytime or first-goal quotes on the current Odds board.</p>'
    return ("""<style>
    .mgm333 {overflow-wrap:anywhere;margin-top:12px}
    .mgm333-grid {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,17rem),1fr));gap:.65rem;margin:.65rem 0}
    .mgm333-player {min-width:0;border:1px solid currentColor;border-radius:.6rem;padding:.6rem .7rem}
    .mgm333-player small {display:block;line-height:1.45;margin-top:.25rem}
    </style><section class="pmc mgm333" aria-label="BetMGM +333 Slate Profile">
    <h3>BetMGM +333 · Slate Profile</h3>""" + content + '</section>')
