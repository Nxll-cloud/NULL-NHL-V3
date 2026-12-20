"""V5.8 Numbers (numerology & gematria) presentation: clearer hierarchy, explicit number -> meaning mapping.

Presentation only. Every value comes unchanged from numerology_v48 / player_targets_v49 / numboard_v56 (same matches,
same threat score formula, same tiers and colours, same per-game grouping, sort and limit). Colour is never the only
cue: each tier also has an icon and a word, and each match chip says what it matched (DAY / ARENA / TEAM), which
number, and by which cipher.
"""
import pos_tag_v59 as _pos   # V5.9: position tag after names (display only)
import math
from datetime import date

import v55_ui as v5
import venue_v58 as vn
from numboard_v56 import TIERS, W_DAY, W_ARENA, W_TEAM, W_JERSEY, RAW_MAX

esc = v5.esc
TIER_ICON = {'blaze': '🔥', 'hot': '♨', 'warm': '▲', 'mild': '◆', 'cool': '○'}
TIER_RANGE = {'blaze': '5–6 pts', 'hot': '3–4 pts', 'warm': '2 pts', 'mild': '1 pt', 'cool': '0 pts'}
METHOD_FIELD = (('English', 'ordinal_root', 'ENG'), ('Reduction', 'reduction_root', 'RED'), ('Reverse', 'reverse_root', 'REV'))
CIPHERS = (('English ordinal', 'A=1 … Z=26', 'Add every letter, reduce to one digit'),
           ('Full reduction', 'each letter → 1–9', 'Reduce each letter first, then the sum'),
           ('Reverse ordinal', 'A=26 … Z=1', 'Alphabet backwards, reduced to one digit'))


def day_digits(day):
    d = date.fromisoformat(day) if isinstance(day, str) else day
    digits = [int(x) for x in d.strftime('%Y%m%d')]
    return digits, sum(digits)


def universal_day_label(day):
    """Numbers-tab display of tonight's Universal Day (month + day + yearSum chain)."""
    import daily_patterns_v60 as _dp
    return _dp.universal_day_label(day)


def tonight_strip(day, day_num, analyses, boards=None):
    """'Tonight's numbers': the day number big with its derivation, the three ciphers, and slate counts."""
    import daily_patterns_v60 as _dp
    label, deriv = _dp.universal_day_label(day), _dp.universal_day_derivation(day)
    games = len(analyses or [])
    arenas_hit = sum(1 for b in boards or [] if b.get('arena_hit'))
    day_players = sum(1 for b in boards or [] for p in b.get('all_players') or [] if p.get('day'))
    day_hits = sum(len(r['matches']) for r in analyses or [])
    cards = [f'''<div class="ntn hero"><span class="lbl">Universal day</span><strong class="big">{esc(label)}</strong>
<p>{esc(deriv)}</p><em>A player whose name reduces to <b>{esc(day_num)}</b> scores a <b>DAY</b> match</em></div>''']
    for name, rule, how in CIPHERS:
        cards.append(f'<div class="ntn"><span class="lbl">{esc(name)}</span><strong>{esc(rule)}</strong><p>{esc(how)}</p></div>')
    facts = (f'<div class="ntf"><span><b>{games}</b> games</span><span><b>{day_hits}</b> team/arena names equal {esc(day_num)}</span>'
             + (f'<span><b>{day_players}</b> players match the day</span><span><b>{arenas_hit}</b>/{games} arenas matched by a player</span>' if boards is not None else '')
             + '</div>')
    return f'<section class="sec ntn-wrap"><div class="sh"><h3>Tonight’s numbers</h3><p>{esc(day)} · entertainment only, not a scoring probability</p></div><div class="ntg">{"".join(cards)}</div>{facts}</section>'



def reference_patterns_html():
    """User-supplied reference display only; never an input to any cipher, match or rank."""
    style = """<style>
.num-pattern-ref{min-width:0;max-width:100%;box-sizing:border-box;overflow-wrap:anywhere;border:1px solid rgba(155,92,255,.3);background:linear-gradient(135deg,rgba(155,92,255,.09),rgba(0,229,255,.035))}
.num-pattern-ref .nprf-grid{display:grid;grid-template-columns:1.2fr 1.2fr 1fr;gap:12px;min-width:0}
.num-pattern-ref .nprf-group{min-width:0;padding:10px 12px;border:1px solid rgba(155,92,255,.18);border-radius:10px}
.num-pattern-ref h4{font-size:.78rem;letter-spacing:.07em;text-transform:uppercase;margin:0 0 6px;color:#c9b6ff}
.num-pattern-ref p,.num-pattern-ref ul{margin:0;line-height:1.6}.num-pattern-ref ul{list-style:none;padding:0}
.num-pattern-ref .nprf-additional{grid-column:1/-1}.num-pattern-ref .nprf-primary{border-color:rgba(0,229,255,.3)}.num-pattern-ref .nprf-primary p{font-size:1.12rem;font-weight:700;color:#d9caff}
.num-pattern-ref u{text-decoration-line:underline;text-decoration-thickness:2px;text-underline-offset:.22em}
.num-pattern-ref .nprf-note{font-size:.78rem;margin-top:10px;opacity:.8}
@media(max-width:1279.98px){.num-pattern-ref .nprf-primary p{font-size:clamp(14px,1.12rem,1.2rem)}.num-pattern-ref h4{font-size:clamp(13px,.78rem,14px)}}@media(max-width:900px){.num-pattern-ref .nprf-grid{grid-template-columns:1fr;gap:10px}}@media(max-width:600px){.num-pattern-ref .nprf-grid{grid-template-columns:1fr;gap:8px}.num-pattern-ref .nprf-group{padding:8px 10px}}
</style>"""
    return (style + '<section class="sec num-pattern-ref" aria-label="Number patterns reference">'
            '<div class="sh"><h3>Number patterns</h3><p>Reference only · underlined numbers mark the key sequence</p></div>'
            '<div class="nprf-grid">'
            '<div class="nprf-group nprf-primary"><h4>Primary pattern</h4><p>9, <u>91</u>, <u>92</u>, <u>93</u>, <u>19</u></p></div>'
            '<div class="nprf-group"><h4>Secondary patterns</h4><ul><li>2-21, 22, 20</li><li>7, 27, 37, 17</li><li>4, 43, 44, 49</li></ul></div>'
            '<div class="nprf-group"><h4>Honorary numbers</h4><p>81, 18, 11, 13</p></div>'
            '<div class="nprf-group nprf-additional"><h4>Additional pattern</h4><p>4, 10, 0, 9, 3, 6</p>'
            '<p class="nprf-note">Possible date mapping: October 9th, 36.</p>'
            '<p class="nprf-note">User-supplied possible mapping; reference only.</p></div></div>'
            '<p class="nprf-note">Display reference only. Existing cipher rules, matches, scores and sorting are unchanged.</p></section>')


JERSEY_LEGEND = ('<p class="nlg-k"><span class="mc j"><b>#21 ✓</b></span> JERSEY (new): the player’s raw sweater number '
                 '(not reduced) is one of the slate date’s daily pattern numbers · +{w} raw points, additive only (no jersey hit = '
                 'the same score as before) · score capped at 100, ties keep raw points, blaze covers 5–8 pts · joined from the public NHL roster by '
                 'Player ID · jersey matching is new and was not part of the historical Numbers backtest</p>')


def _has_jersey(boards):
    return any('jersey' in p for b in boards for p in (b.get('all_players') or b.get('players') or []))


def legend(jersey=False):
    items = ''.join(f'<li class="t-{n}" style="--c:{c}"><span class="ti">{TIER_ICON[n]}</span><b>{n.title()}</b><small>{TIER_RANGE[n]}</small></li>' for _, n, c in TIERS)
    return (f'<section class="nlg nleg-v58"><div class="nlg-h"><b>How to read a row</b><span>Score 0–100 = ({W_DAY}·DAY + {W_ARENA}·ARENA + {W_TEAM}·TEAM) ÷ {RAW_MAX} × 100 · '
            f'each counts once (0 or 1) when the player’s name number equals that target · ring fill = score · '
            f'Eng = the full name’s English total before reducing to one digit</span></div>'
            '<p class="nlg-k">The three ciphers are not independent: Reduction always gives the same digit as English, and '
            'Reverse mirrors English (the two digits always add up to 9, e.g. 7 and 2). So each name has one number, and it is counted once; '
            'the day match uses the English digit only (a Reverse digit equal to the day is a different English number).</p>'
            f'<ul class="nlg-t" aria-label="Threat tiers, warm = higher">{items}</ul>'
            '<p class="nlg-k"><span class="mc d">DAY</span> matches the universal day · <span class="mc a">ARENA</span> matches the game’s arena name · '
            '<span class="mc t">TEAM</span> matches his own team name · warm colours = higher score; every tier also has its icon and word</p>'
            '<p class="nlg-k"><span class="npk pk1">★ TOP PICK</span> each team’s highest score on the slate · <span class="npk pk2">☆ RUNNER-UP</span> its second · '
            'ties: score, then model chance, form, shot rate, English name total</p>'
            + (JERSEY_LEGEND.format(w=W_JERSEY) if jersey else '') + '</section>')


def _numbers(p, labels):
    vals = []
    for label, field, _ in METHOD_FIELD:
        if label in labels:
            v = (p.get('values') or {}).get(field)
            if v is not None and v not in vals:
                vals.append(v)
    return '/'.join(str(v) for v in vals)


def match_chips(p):
    out = []
    for key, cls, word in (('day', 'd', 'DAY'), ('arena_matches', 'a', 'ARENA'), ('team_matches', 't', 'TEAM')):
        labels = p.get(key) or []
        if labels:
            how = ' · '.join(l[:3].upper() for l in labels)
            out.append(f'<span class="mc {cls}" title="{word} match by {esc(", ".join(labels))}"><b>{word} {esc(_numbers(p, labels))}</b><i>{esc(how)}</i></span>')
    if p.get('jersey_hit') and p.get('jersey') is not None:   # t201: raw jersey in the date's pattern numbers
        out.append(f'<span class="mc j" title="JERSEY match: raw sweater number {esc(p["jersey"])} is one of the day’s pattern numbers"><b>#{esc(p["jersey"])} ✓</b><i>JERSEY</i></span>')
    return ''.join(out) or '<span class="mc none">no matches</span>'


# ---------------------------------------------------------------- V5.8 per-team TOP PICK / RUNNER-UP
PICK_LABEL = {1: ('★', 'TOP PICK', 'pk1'), 2: ('☆', 'RUNNER-UP', 'pk2')}


def _pkey(p):
    pid = str(p.get('player_id') or '').strip()
    return ('id', pid) if pid and pid not in ('None', 'nan') else ('name', str(p.get('player') or '').casefold())


def _norm_pid(pid):
    """8483493 / '8483493' / 8483493.0 -> '8483493' (the model_p_from_results key); anything else -> str()."""
    try:
        return str(int(float(pid)))
    except (TypeError, ValueError):
        return str(pid)


def _num(v):
    """Finite float or None (missing / blank / NaN -> None, which ranks lowest)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def pick_order(p, model_p=None):
    """Deterministic rank key (lower sorts first): threat score (raw points), then model chance, then form index
    ('form' = V3.2 Adjusted Index), then shot rate ('shot_rate' = Shots/G L5, L10 fallback), then the raw English name
    total ('eng_total'), and only then the player id as a final deterministic key. Never alphabetical. Any value missing
    for a player ranks lowest at that stage. Model chance etc. only break ties inside equal points."""
    mp = (model_p or {}).get(_norm_pid(p.get('player_id'))) if model_p else None
    low = float('-inf')

    def stage(v):
        v = _num(v)
        return -(v if v is not None else low)
    form = p.get('form') if p.get('form_known', True) else None
    return (-int(p.get('threat_raw', 0)), stage(mp), stage(form), stage(p.get('shot_rate')), stage(p.get('eng_total')),
            _norm_pid(p.get('player_id') or ''))


def model_p_from_results(results):
    """{str(pid): pregame model chance} for the TOP PICK tie-break, from the next-goal model's player records
    (``lstate.slate_results`` -> result['players'], the same records Home's parlay / Long Shot use: ``pid`` + ``lam_game``).
    Only ever a tie-break inside equal gematria points; never part of any Numbers score or hit rate.
    (Ranking rows have 'Player ID' and no 'lam_game', so building this from them gave {'None': 0.0} and every tie
    fell to alphabetical order.)"""
    from live_nextgoal_v56 import p_anytime
    out = {}
    for r in results or []:
        res = (r or {}).get('result') or {}
        for rec in res.get('players') or []:
            pid, lam = rec.get('pid'), rec.get('lam_game')
            if pid in (None, '') or lam is None:
                continue
            try:
                key, p = _norm_pid(pid), p_anytime(lam)
            except (TypeError, ValueError):
                continue
            if key not in out or p > out[key]:
                out[key] = p
    return out


def top_picks_per_team(lists, model_p=None, n=2):
    """Every numerology list shown on the page (iterables of scored player dicts) -> {team: [rank-1, rank-2, ...]}.
    Players are deduped by playerId (name fallback), keeping the highest threat if lists disagree; up to ``n`` per team;
    a team with a single player gets no runner-up."""
    best = {}
    for lst in lists or []:
        for p in lst or []:
            if not p.get('team'):
                continue
            k = _pkey(p)
            if k not in best or pick_order(p, model_p) < pick_order(best[k], model_p):
                best[k] = p
    teams = {}
    for p in best.values():
        teams.setdefault(p['team'], []).append(p)
    return {t: sorted(ps, key=lambda p: pick_order(p, model_p))[:n] for t, ps in sorted(teams.items())}


def pick_ranks(picks):
    """{team: [p1, p2]} -> {player key: 1|2}."""
    return {_pkey(p): i for ps in (picks or {}).values() for i, p in enumerate(ps, 1)}


def pin_board(players, all_players, ranks, pin=True):
    """Keep the board's order but put each team's TOP PICK then RUNNER-UP in that team's first row slots.
    Picks cut off by the 'Players per game' limit are added back. pin=False keeps the order (badge only)."""
    shown = list(players)
    have = {_pkey(p) for p in shown}
    for p in all_players or []:
        if ranks.get(_pkey(p)) and _pkey(p) not in have:
            shown.append(p)
            have.add(_pkey(p))
    if not pin:
        return shown
    out = list(shown)
    for team in dict.fromkeys(p.get('team') for p in shown):
        slots = [i for i, p in enumerate(shown) if p.get('team') == team]
        rows = [shown[i] for i in slots]
        rows.sort(key=lambda p: ranks.get(_pkey(p), 9))   # stable: non-picks keep their order
        for i, p in zip(slots, rows):
            out[i] = p
    return out


def pick_badge(rank):
    if rank not in PICK_LABEL:
        return ''
    icon, text, cls = PICK_LABEL[rank]
    return f'<span class="npk {cls}" title="{text.title()} for this team (threat, then model chance, form, shot rate, English total)">{icon} {text}</span>'



# Optional exact-match DISPLAY overlay. These literal values never feed scoring or ciphers.
FOLLOW_PATTERN = (4, 10, 0, 9, 3, 6)
OVERLAY_RULE = ('Exact match of the player’s already-computed English root (values.ordinal_root) to '
                '4, 10, 0, 9, 3, 6. No Reverse matches, digit transforms or date mapping. '
                '10 is kept literally, not reduced to 1; a normal name root is 1–9. '
                'An explicit 0 can match; missing/unknown values cannot.')
OVERLAY_STYLE = ('<style>.v58-num .npr-overlay{display:block;margin-top:4px;color:#c9b6ff;'
                 'font-size:.76rem;overflow-wrap:anywhere}.v58-num .npr-overlay-summary{'
                 'font-size:.85rem;color:#c9b6ff;margin:6px 0}</style>')


def overlay_key(day):
    return 'v60_number_overlay:' + str(day)


def overlay_match(p):
    """English-only equality on the existing computed field; never coerce unknown to zero."""
    value = (p.get('values') or {}).get('ordinal_root')
    if value is None or isinstance(value, bool):
        return None
    number = _num(value)
    if number is None or not number.is_integer() or number not in FOLLOW_PATTERN:
        return None
    return f'English root = {int(number)}'


def _board_ranks(boards, model_p=None):
    return pick_ranks(top_picks_per_team([b.get('all_players') or b['players'] for b in boards], model_p))


def _shown_players(board, ranks, pin=True):
    return pin_board(board['players'], board.get('all_players'), ranks, pin) if ranks else board['players']


def _overlay_reason(p, overlay):
    """overlay True = original root-only 4,10,0,9,3,6 API; a list of registry entries = daily union (root OR total)."""
    if overlay is True:
        return overlay_match(p)
    import daily_patterns_v60 as _dp
    return _dp.reason(p, overlay)


def _lp_reason(p, lifepath):
    import lifepath_v61 as _lp
    return _lp.reason(p, lifepath)


def _row_reason(p, overlay, lifepath=None):
    """t210: union of the daily/legacy overlay reason and the independent Life Path overlay reason (None = no match)."""
    parts = [r for r in ((_overlay_reason(p, overlay) if overlay else None), (_lp_reason(p, lifepath) if lifepath else None)) if r]
    return '; '.join(parts) or None


def overlay_counts(boards, model_p=None, pin=True, patterns=None, lifepath=None):
    """Count the SAME already-selected displayed rows (after limits/pinning), not a fresh candidate pool."""
    ranks = _board_ranks(boards, model_p)
    rows = [p for b in boards for p in _shown_players(b, ranks, pin)]
    if lifepath:   # t210: Life Path overlay on (alone or with daily patterns): union of both
        pats = list(patterns) if patterns else None
        return len(rows), sum(_row_reason(p, pats, lifepath) is not None for p in rows)
    if patterns is not None:
        return len(rows), (sum(_overlay_reason(p, list(patterns)) is not None for p in rows) if patterns else 0)
    return len(rows), sum(overlay_match(p) is not None for p in rows)


def _jersey_tag(p):
    import jersey_v61 as _jy
    return _jy.tag(p)


def _lp_tag(p):
    import lifepath_v61 as _lp
    return _lp.tag(p)


import numbers_player_context as _cards_context


def _recent_html(recent_sog, season_sog, show_recent):
    """V8.5 strip + meter kept for compatibility; V8.7 By Game cards no longer show them on the card face."""
    if not show_recent and recent_sog is None:
        return ''
    try:
        import recent_sog as _rs
        return _rs.row_html(recent_sog, season_sog)
    except Exception:
        return ''


def _effort_pill(recent_sog, season_sog):
    """Compact Effort Meter tier pill (tier only: no gauge, sparkline or SOG strip) shown beside the score/tier label."""
    try:
        import recent_sog as _rs
        m = _rs.compute_effort_meter(recent_sog, season_sog)
        icon = (esc(m['icon']) + ' ') if m['icon'] else ''
        tip = 'Effort Meter: last-5 shots per game vs season shots per game (display only)'
        if m['tier'] != 'none' and m.get('pct') is not None:
            pct = m['pct'] * 100
            tip = f"Effort Meter: last 5 avg {m['l5_avg']:.2f} vs season {m['season']:.2f} SOG/G ({'+' if pct >= 0 else '−'}{abs(pct):.0f}%)"
        return (f'<span class="npr-empill em-{m["tier"]}" title="{esc(tip)}">'
                f'<span class="em-pill">{icon}{esc(m["label"])}</span></span>')
    except Exception:
        return ''


def _chart_panel(recent_sog, season_sog):
    try:
        import numbers_chart_v87 as _nx
        return _nx.panel_html(recent_sog, season_sog)
    except Exception:
        return ('<div class="nx-hd"><span class="nx-t">Last 5 games</span></div>'
                '<p class="nx-na">Recent shots unavailable — no game log to chart yet.</p>')


def player_row(p, rank=None, pos_tag='', overlay_reason=None, life_path=False, player_context=(), pp_badge="",
            recent_sog=None, season_sog=None, show_recent=False, badges=''):
    """V8.7 trimmed By Game card: the name is a native <details>/<summary> toggle that opens the last-5 chart.
    The always-visible Last 5 SOG strip and Effort Meter are no longer rendered on the card face."""
    import lifepath_v61 as _lp
    v = p.get('values') or {}
    roots = ' · '.join(f'{short} {v.get(field, "—")}' for _, field, short in METHOD_FIELD)
    pk = f' {PICK_LABEL[rank][2]}' if rank in PICK_LABEL else ''
    roots_html = f'<small class="npr-roots">{esc(p["team"])} · <span class="tn">{esc(roots)}</span></small>'
    name = (f'<span class="npr-name">{esc(p["player"])}<span class="nx-chev" aria-hidden="true">▸</span></span>')
    extra = (pp_badge + (f'<small class="npr-overlay">Overlay match · {esc(overlay_reason)}</small>' if overlay_reason else '')
             + _cards_context.html(player_context))
    chart_on = bool(show_recent) or recent_sog is not None
    summary_tail = roots_html.replace('class="npr-roots"', 'class="npr-roots-d"')
    badges_d = f'<span class="npr-badges npr-badges-d">{badges}</span>' if badges else ''
    badges_m = f'<span class="npr-badges npr-badges-m">{badges}</span>' if badges else ''
    if chart_on:
        head = (f'<details class="npx"><summary class="npx-sum" title="Show last 5 games: shots and goals">'
                f'<span class="npr-nl">{name}{_jersey_tag(p)}{pos_tag}{pick_badge(rank)}{summary_tail}</span></summary>'
                '</details>'
                + f'<div class="nx-panel">{_chart_panel(recent_sog, season_sog)}</div>' + badges_d)
    else:
        head = (f'<span class="npr-nl"><b class="npr-name">{esc(p["player"])}</b>{_jersey_tag(p)}{pos_tag}{pick_badge(rank)}</span>'
                f'{roots_html}')
    meta = (f'<div class="npr-meta">{_lp.column_html(p)}'
            + roots_html.replace('class="npr-roots"', 'class="npr-roots npr-roots-m"')
            + f'<div class="npr-m">{match_chips(p)}</div>{badges_m}</div>')
    return (f'<li class="npr t-{p["tier"]}{pk} npr-trim" style="--c:{p["colour"]}"><span class="npr-ring" style="--to:{p["threat"] * 3.6:.0f}deg" title="Threat {p["threat"]}/100">'
            f'<span>{TIER_ICON.get(p["tier"], "")}</span></span>'
            f'<div class="npr-id">{head}{extra}</div>'
            + ('' if chart_on else _lp.column_html(p))
            + (meta if chart_on else f'<div class="npr-m">{match_chips(p)}</div>')
            + f'<div class="npr-s"><strong class="tn">{p["threat"]}</strong><small>{TIER_ICON.get(p["tier"], "")} {p["tier"]}'
            + (f' · Eng {int(p["eng_total"])}' if p.get('eng_total') is not None else '') + '</small>'
            + (_effort_pill(recent_sog, season_sog) if chart_on else '') + '</div></li>')


def _recent_args(recent, p):
    """V8.5: kwargs for player_row. recent=None -> feature off (row unchanged); else {'games': {pid: [...]|None}, 'season': {pid: rate}}."""
    if recent is None:
        return {}
    pid = _norm_pid(p.get('player_id'))
    return {'show_recent': True, 'recent_sog': (recent.get('games') or {}).get(pid),
            'season_sog': (recent.get('season') or {}).get(pid)}


def displayed_players(boards, model_p=None, pin=True, overlay=False, lifepath=None):
    """V8.5: the player records the By Game boards actually render (same selection as game_board), for prefetching."""
    ranks = _board_ranks(boards, model_p)
    out = []
    for board in boards or []:
        players = _shown_players(board, ranks, pin)
        if lifepath:
            players = [q for q in players if _row_reason(q, overlay, lifepath) is not None]
        elif overlay:
            players = [q for q in players if _overlay_reason(q, overlay) is not None]
        out.extend(players)
    return out


def _badge_html(badges, g, p):
    """V8.7: EV Intelligence + Matchup Top Threat badges for one row; '' when badges is None or nothing qualifies."""
    if not badges:
        return ''
    try:
        import numbers_badges_v87 as _nb
        pid = _nb.pid_key(p.get('player_id'))
        return _nb.badges_for(pid, badges.get('ev'), _nb.is_top_threat(badges.get('threat'), g, p))
    except Exception:
        return ''


def game_board(board, day_num, ranks=None, pin=True, pmap=None, overlay=False, lifepath=None, player_context=None, pp=None,
               recent=None, badges=None):
    g = board['game']
    a, h = g['away'], g['home']
    when = v5.et_time(g.get('start')) if g.get('start') else ''
    arena = esc(vn.clean(g.get('arena')), '')
    root = esc(board.get('arena_root'), '—')
    if not arena:   # V5.8: older snapshots without a venue: no arena chip (never 'None', never a guessed arena)
        arena_html = ''
    elif board['arena_hit']:
        n = len(board['arena_players'])
        arena_html = (f'<span class="nga hit" title="Matches: {esc(", ".join(board["arena_players"]))}">🏟 {arena} <b>= {root}</b>'
                      f'<em>✓ arena match · {n} player{"s" if n != 1 else ""}</em></span>')
    else:
        arena_html = f'<span class="nga">🏟 {arena} <b>= {root}</b><em>no arena match</em></span>'
    ranks = ranks or {}
    players = _shown_players(board, ranks, pin)
    pp_tag = lambda p: pp.badge(g, p.get("team"), p.get("player_id")) if pp else ""
    baseline_count = len(players)
    if lifepath:   # t210: Life Path overlay (independent toggle): union with any daily/legacy overlay
        players = [p for p in players if _row_reason(p, overlay, lifepath) is not None]
        rows = ''.join(player_row(p, ranks.get(_pkey(p)), _pos.tag_for(pmap, p.get('player_id'), p.get('team'), p.get('player'), p) if pmap is not None else '',
                                  _row_reason(p, overlay, lifepath), life_path=True,
                                  player_context=_cards_context.for_player(player_context, g, p), pp_badge=pp_tag(p), badges=_badge_html(badges, g, p), **_recent_args(recent, p)) for p in players)
        overlay = overlay or lifepath   # truthy: empty-state and summary text use the overlay wording
    else:
        if overlay:
            players = [p for p in players if _overlay_reason(p, overlay) is not None]
        rows = ''.join(player_row(p, ranks.get(_pkey(p)), _pos.tag_for(pmap, p.get('player_id'), p.get('team'), p.get('player'), p) if pmap is not None else '',
                                  _overlay_reason(p, overlay) if overlay else None,
                                  player_context=_cards_context.for_player(player_context, g, p), pp_badge=pp_tag(p), badges=_badge_html(badges, g, p), **_recent_args(recent, p)) for p in players)
    rows = rows or ('<li class="npr none">0 overlay matches in the current selection.</li>' if overlay else '<li class="npr none">No ranked players.</li>')
    effect = (f'<p class="npr-overlay-summary">Overlay ON · {len(players)} of {baseline_count} current selections shown</p>' if overlay else '')
    return (f'<section class="sec ngb{" ahit" if board["arena_hit"] else ""}"><header class="ngb-h">{v5.logo(a, "tl")}<h4>{esc(a)} <span>@</span> {esc(h)}</h4>{v5.logo(h, "tl")}'
            f'<span class="ngb-c" title="Players with a threat score above 0">⚑ {board["badge"]} threat{"s" if board["badge"] != 1 else ""}</span></header>'
            f'<div class="ngb-m">{f"<span>🕒 {esc(when)}</span>" if when else ""}<span>Day <b>{esc(day_num)}</b></span>{arena_html}</div>'
            f'{effect}<ol class="ngb-l">{rows}</ol></section>')


def boards_html(boards, day_num, model_p=None, pin=True, pmap=None, overlay=False, lifepath=None, *, show_legend=True, player_context=None, pp=None,
                recent=None, badges=None):
    """Legend + every game board. Each team's TOP PICK / RUNNER-UP comes from all lists on the page (every board).
    overlay: False/[] = baseline; True = original 4,10,0,9,3,6 root rule; list of daily registry entries = union filter.
    Every player row includes a compact Life Path column (display only; ranking and badges are unchanged)."""
    if isinstance(overlay, tuple):
        overlay = list(overlay)
    ranks = _board_ranks(boards, model_p)
    head = LP_STYLE + (OVERLAY_STYLE if (overlay or lifepath) else '')
    if show_legend:
        head += legend(_has_jersey(boards))
    if player_context:
        head += _cards_context.CSS
    if lifepath:   # t210: Life Path overlay on: filter + attribution; the Life Path column is always present
        return (head + '<div class="nbgrid ngrid">'
                + ''.join(game_board(b, day_num, ranks, pin, pmap, overlay, lifepath, player_context, pp, recent, badges) for b in boards) + '</div>')
    return head + '<div class="nbgrid ngrid">' + ''.join(game_board(b, day_num, ranks, pin, pmap, overlay, player_context=player_context, pp=pp, recent=recent, badges=badges) for b in boards) + '</div>'


LP_STYLE = ('<style>.npr-lp{color:#d9caff;font-weight:700;font-size:.74em;margin-left:6px;white-space:nowrap;'
            'font-variant-numeric:tabular-nums}.npr-lp.none{color:#94a3b8;font-weight:600}'
            '.v58-num .npr-lpcol{display:flex;flex-direction:column;align-items:flex-end;justify-content:center;'
            'gap:1px;min-width:2.6em;color:#d9caff;white-space:nowrap;font-variant-numeric:tabular-nums;line-height:1.15}'
            '.v58-num .npr-lpcol-lbl{font-size:.62rem;letter-spacing:.06em;text-transform:uppercase;color:var(--mut);font-weight:700}'
            '.v58-num .npr-lpcol-n{font-weight:800;font-size:.9rem}'
            '.v58-num .npr-lpcol.none,.v58-num .npr-lpcol.none .npr-lpcol-n{color:#94a3b8;font-weight:600}'
            '@media(max-width:1279.98px){.v58-num .npr-lpcol,.v58-num .npr-lpcol-n{font-size:max(14px,.9rem);white-space:nowrap}}'
            '</style>')


DAILY_STYLE = ('<style>.num-daily{min-width:0;max-width:100%;box-sizing:border-box;overflow-wrap:anywhere;'
               'border:1px solid rgba(155,92,255,.3);background:linear-gradient(135deg,rgba(155,92,255,.09),rgba(0,229,255,.035))}'
               '.num-daily .ndp-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:12px;min-width:0}'
               '.num-daily .ndp-item{min-width:0;padding:10px 12px;border:1px solid rgba(155,92,255,.18);border-radius:10px}'
               '.num-daily h4{font-size:.78rem;letter-spacing:.07em;text-transform:uppercase;margin:0 0 6px;color:#c9b6ff}'
               '.num-daily .ndp-nums{font-size:1.05rem;font-weight:700;color:#d9caff;margin:0}'
               '.num-daily dl{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;margin:8px 0 0;font-size:.82rem}'
               '.num-daily dt{opacity:.8}.num-daily dd{margin:0;font-weight:600}'
               '.num-daily .ndp-note{font-size:.78rem;margin:8px 0 0;opacity:.8}'
               '@media(max-width:1279.98px){.num-daily .ndp-nums{font-size:clamp(14px,1.05rem,1.2rem)}.num-daily dl{font-size:clamp(14px,.85rem,15px)}}'
               '@media(max-width:900px){.num-daily .ndp-grid{grid-template-columns:1fr}}</style>')


def daily_patterns_html(entries, warnings=()):
    """Visible registry list (date, literal numbers, optional literal note / breakdown). Display only."""
    import daily_patterns_v60 as _dp
    items = []
    for e in entries:
        nums = ', '.join(str(n) for n in e['numbers'])
        rootable = [n for n in e['numbers'] if 1 <= n <= 9]
        other = [n for n in e['numbers'] if not 1 <= n <= 9]
        bd = ''.join(f'<dt>{esc(a)}</dt><dd>{esc(b)}</dd>' for a, b in e['breakdown'])
        items.append(f'<div class="ndp-item"><h4>{esc(e["label"])} · {esc(e["date"])}</h4><p class="ndp-nums">{esc(nums)}</p>'
                     + (f'<dl aria-label="Date breakdown ({"auto-computed" if e.get("source") == "auto" else "user-supplied"})">{bd}</dl>' if bd else '')
                     + (f'<p class="ndp-note">{esc(e["note"])}</p>' if e.get('note') else '')
                     + (f'<p class="ndp-note">{esc(_dp.FORMULA)}</p>' if e.get('source') == 'auto' else '')
                     + f'<p class="ndp-note">Can match a 1–9 English root: {esc(", ".join(map(str, rootable)) or "none")}'
                     + (f' · full-total only: {esc(", ".join(map(str, other)))}' if other else '') + '</p></div>')
    body = ''.join(items) or '<p>No daily patterns registered.</p>'
    warn = ''.join(f'<p class="ndp-note">⚠ {esc(w)}</p>' for w in warnings)
    return (DAILY_STYLE + '<section class="sec num-daily" aria-label="Daily number patterns">'
            '<div class="sh"><h3>Daily patterns</h3><p>One pattern per day (saved entry, else auto-computed) · can be applied as a By Game filter</p></div>'
            f'<div class="ndp-grid">{body}</div>{warn}<p class="ndp-note">{esc(_dp.NOT_TESTED)}</p></section>')
