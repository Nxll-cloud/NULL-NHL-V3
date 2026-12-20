"""V8.7 Numbers · EV Intelligence + Matchup Top Threat badges on the trimmed By Game cards. Display only.

EV Intelligence: a player qualifies when his NHL player ID is on the EV Intelligence board (ev_intelligence_v76 rows,
qualified or research-only watch rows) and his model chance band from ``ev_intelligence_v76.likelihood_band`` is
'high' (model >= 0.30) or 'moderate' (0.20 <= model < 0.30). 'low' (< 0.20) and unlisted players get no badge.
The board is read WITHOUT writing EV locks: upcoming games use ``build_board`` (same inputs as the EdgeLab tab);
started games use the already-saved locked card (``ev_lock_v82._read_day``) when one exists.

Matchup Top Threat: the per-game pick in ``_mc_numbers_top`` (tabs/matchup.py: ``matchup_display.game_top_threat`` over
``mc_goalies_v56.game_view``). Matched by NHL player ID. When the Matchup Center tab did not run this rerun (lazy tabs),
the same inputs are recomputed here with cached loaders.

Matching is strictly by NHL player ID; names are never used. Every failure returns no badges (fail open).
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from html import escape


def pid_key(v):
    try:
        s = str(v).strip()
        if s.endswith('.0'):
            s = s[:-2]
        return str(int(s)) if s.isascii() and s.isdecimal() and int(s) > 0 else ''
    except (TypeError, ValueError, OverflowError):
        return ''


def ev_badge_map(cards):
    """{pid: 'high' | 'moderate'} for EV Intelligence rows whose model band is high or moderate."""
    import ev_intelligence_v76 as ev
    out = {}
    order = {'moderate': 1, 'high': 2}
    for c in cards or []:
        if not isinstance(c, dict) or c.get('lock_unavailable'):
            continue
        for r in list(c.get('qualified') or []) + list(c.get('watch') or []):
            if not isinstance(r, dict):
                continue
            pid = ev.valid_pid(r.get('pid'))
            p = ev.probability(r.get('model'))
            if not pid or p is None:
                continue
            band = ev.likelihood_band(p)[0]
            if band not in order:
                continue
            if pid not in out or order[band] > order[out[pid]]:
                out[pid] = band
    return out


def ev_cards_readonly(games, market, paper, frozen, now, day):
    """EV cards as the EdgeLab tab shows them, without writing lock files."""
    import ev_intelligence_v76 as ev
    import ev_lock_v82 as lock
    now = now or datetime.now(timezone.utc)
    live = ev.build_board(games, market, paper, frozen, now)
    stored = {}
    try:
        stored = lock._read_day(str(day)) or {}
    except Exception:
        stored = {}
    by_key = {(c.get('game'), c.get('start')): c for c in live}
    out = []
    for g in sorted(games or [], key=lambda g: str(g.get('Start (UTC)') or '')):
        start = ev.stamp(g.get('Start (UTC)'))
        away, home = g.get('Away'), g.get('Home')
        if not start or not away or not home:
            continue
        phase = str(g.get('Status') or '').upper()
        started = now >= start or bool(phase and phase not in ev.PREGAME)
        if not started:
            card = by_key.get((f'{away} @ {home}', start))
            if card is not None:
                out.append(card)
            continue
        entry = stored.get(str(g.get('Game ID')))
        if entry and entry.get('locked') and entry.get('card'):
            try:
                out.append(lock._load_card(entry['card']))
            except Exception:
                pass
    return out


def top_threat_index(top):
    """{(away, home): (team, pid)} from ``_mc_numbers_top``."""
    out = {}
    for game, row in (top or {}).items():
        try:
            if len(game) != 2 or not isinstance(row, dict):
                continue
        except TypeError:
            continue
        pid = pid_key(row.get('pid'))
        if pid and row.get('team'):
            out[(str(game[0]), str(game[1]))] = (str(row.get('team')), pid)
    return out


def is_top_threat(index, game, player):
    game = game or {}
    key = (str(game.get('away') or game.get('Away') or ''), str(game.get('home') or game.get('Home') or ''))
    hit = (index or {}).get(key)
    pid = pid_key((player or {}).get('player_id'))
    return bool(hit and pid and hit[1] == pid and hit[0] == str((player or {}).get('team') or ''))


def ev_badge_html(pid, band):
    pid = pid_key(pid)
    if not pid or band not in ('high', 'moderate'):
        return ''
    label = 'High' if band == 'high' else 'Mod'
    word = 'High' if band == 'high' else 'Moderate'
    return (f'<a class="ev-jump ev-{band}" href="#ev-pid-{pid}" data-evjump="ev-pid-{pid}" data-tab="EdgeLab" '
            f'title="In EV Intelligence · {word} model scoring chance · open this player’s EV Intelligence row">'
            f'EV · {label} <span aria-hidden="true">↗</span></a>')


def threat_badge_html():
    tip = ('Matchup Center’s top threat for this game: the single highest-ranked available shooter across the '
           'game’s two goalie pools.')
    return (f'<span class="mt-badge" title="{escape(tip, quote=True)}">'
            '<span class="mt-ico" aria-hidden="true">◎</span>Top Threat</span>')


def badges_for(pid, ev_map, threat):
    return ev_badge_html(pid, (ev_map or {}).get(pid_key(pid))) + (threat_badge_html() if threat else '')


def compute_numbers_top(g):
    """Same ``_mc_numbers_top`` mapping tabs/matchup.py builds, from the app globals ``g`` (cached loaders only)."""
    from collections import Counter
    import venue_v58 as vn
    import matchup_center_v54 as mc
    import mc_goalies_v56 as mcg
    import matchup_display as mc_ui
    import injury_filter as injf
    import storylines_v58 as slx
    out = {}
    games = vn.fill(mc.slate_games(g.get('np_games')), g.get('_v56_scores'))
    if not games:
        return out
    try:
        payload = slx.espn_fetch('injuries')
        inj_names = slx.injured_players(payload) | slx.out_players(payload)
    except Exception:
        inj_names = set()
    injured = g.get('_np_injured')

    def eligible(p):
        if injf.is_record_injured(p, injured):
            return False
        name = slx.norm(p.get('Player') or p.get('player') or p.get('name') or p.get('Goalie'))
        team = str(p.get('Team') or p.get('team') or '').upper()
        return (name, team) not in inj_names and (name, '') not in inj_names

    teams = tuple(sorted({t for x in games for t in (x['away'], x['home'])}))
    season = g.get('SEASON')
    goalies, _ = g['goalies_cached'](teams, season)
    h2h_all = g['v56_h2h_cached'](tuple((x['away'], x['home']) for x in games), g.get('np_day'), season)
    by_key = g.get('_v56_by_key') or {}
    counts = Counter((x['away'], x['home']) for x in games)
    for x in games:
        r = by_key.get(x['key'])
        if r is None:
            continue
        view = mcg.game_view(x, r['result'], r['game'], (g.get('_v5_st') or {}).get(x['key'], {}), goalies,
                             h2h_all.get((x['away'], x['home'])), priors=g.get('_v56_priors'), situ=g.get('_v56_situ'),
                             eligible=eligible)
        res = r['result']
        view['highlight_unavailable'] = bool(res.get('feed_warning') or (
            res.get('candidates_active') is False and res.get('phase') not in ('final', 'shootout')))
        pair = (x['away'], x['home'])
        pick = mc_ui.game_top_threat(view)
        if pick and counts[pair] == 1:
            opp = pair[1] if pick['team'] == pair[0] else pair[0]
            facing = (view.get('goalies') or {}).get(opp) or {}
            out[pair] = {**pick, 'game_key': x['key'], 'opponent': opp, 'basis': view.get('basis'),
                         'goalie_name': facing.get('name'), 'goalie_status': facing.get('status')}
    return out


def collect(g):
    """{'ev': {pid: band}, 'threat': index} for the Numbers By Game cards. Never raises."""
    ev_map, threat = {}, {}
    try:
        import injury_filter as injf
        import paper_log_v63 as paper_log
        import accuracy_v58 as acc
        day = str(g.get('np_day'))
        paper = injf.filter_paper_log(paper_log.load(day), g.get('_np_injured'))
        frozen = injf.filter_accuracy_entry(acc.load_entry(day), g.get('_np_injured'))
        games = (g.get('np_snapshot') or {}).get('games') or g.get('_games_num') or []
        cards = ev_cards_readonly(games, g.get('_np_odds_scorers') or {}, paper, frozen,
                                  datetime.now(timezone.utc), day)
        ev_map = ev_badge_map(cards)
    except Exception:
        ev_map = {}
    try:
        top = g.get('_mc_numbers_top')
        if top is None:
            top = compute_numbers_top(g)
        threat = top_threat_index(top)
    except Exception:
        threat = {}
    return {'ev': ev_map, 'threat': threat}
