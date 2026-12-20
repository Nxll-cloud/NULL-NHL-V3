"""Pregame anytime goal EV research, reusing existing cached prices and saved predictions.

No API requests, live model fitting, stakes, or placement. A fixed 14% historical probability
haircut (0.86 multiplier) is NOT measured sportsbook vig. Paired prices use actual overround.
Model EV is net expected return per unit, conditional on the unvalidated model probability.
"""
from __future__ import annotations

from datetime import datetime, timezone
from html import escape
from statistics import median
import math

from odds_scorers_v59 import implied, decimal, parse_american, price_label, FAIR_FACTOR

HISTORICAL_FACTOR = FAIR_FACTOR
MAX_MEASURED_VIG = 0.14  # fixed screening policy, not an empirically optimal overround
MIN_EV = 0.05
MAX_AGE_MIN = 60
MAX_INJURY_AGE_MIN = 120  # flag pending after the scan gap plus grace; don't hide picks
TOP_PER_GAME = 3
HIGH_GOAL_CHANCE = 0.30
MODERATE_GOAL_CHANCE = 0.20
PREGAME = {'FUT', 'PRE', 'PREGAME', 'SCHEDULED'}


def stamp(value):
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except (TypeError, ValueError):
        return None


def probability(value):
    try:
        p = float(value)
        return p if not isinstance(value, bool) and math.isfinite(p) and 0 < p < 1 else None
    except (TypeError, ValueError):
        return None


def valid_pid(value):
    try:
        v = float(value)
        return str(int(v)) if math.isfinite(v) and v > 0 and v.is_integer() else ''
    except (TypeError, ValueError):
        return ''


def market_fair(yes, no=None):
    p, q = implied(yes), implied(no)
    if p is None:
        return None, None, 'Unavailable'
    if q is not None and p + q >= 1 - 1e-9:
        return p / (p + q), max(0.0, p + q - 1), 'Paired'
    return p * HISTORICAL_FACTOR, None, '14% historical adjustment'


def ev(p, odds):
    d = decimal(odds)
    return p * d - 1 if probability(p) is not None and d is not None else None


def quote_from_paper(paper, pid, row):
    """Current saved pregame snapshot only. Legacy rows don't fabricate per-book timestamps."""
    close = row[6] if len(row) > 6 else None
    if not close or len(close) < 8:
        return {}
    meta = (paper.get('ev_prices') or {}).get(pid) or {}
    books = paper.get('books') or {}
    if meta:
        return {books.get(b, b): {'yes': q[0], 'no': q[1], 'updated': q[2]}
                for b, q in meta.items() if isinstance(q, list) and len(q) == 3}
    code, price, age, flags = close[3], close[2], close[6], close[7] or ''
    scans = paper.get('scans') or []
    # Legacy one-book quote can recover the timestamp to minute resolution. Multi-book age
    # is a row-wide maximum timestamp, not the offered book's, so leave it unverified.
    updated = ''
    try:
        from datetime import timedelta
        at = stamp(scans[close[0]][0])
        if at and close[4] == 1 and isinstance(age, int) and age >= 0 and 's' not in flags:
            updated = (at - timedelta(minutes=age + 1)).isoformat()
    except (IndexError, TypeError, ValueError):
        pass
    return {books.get(code, code): {'yes': price, 'no': None, 'updated': updated}} if code else {}


def injury_report(paper, now):
    """Return (last verified exclusions or None, recent successful check).

    Keep the last verified list through a failed or delayed refresh. Never treat
    a missing or malformed report as a verified empty list.
    """
    check = (paper or {}).get('injury_check')
    if not isinstance(check, dict):
        return None, False
    checked = stamp(check.get('at'))
    rows = check.get('excluded')
    if not checked or checked > now or not isinstance(rows, list):
        return None, False
    if any(not isinstance(row, (list, tuple)) or len(row) != 2 or not all(isinstance(v, str) and v for v in row) for row in rows):
        return None, False
    recent = ((paper or {}).get('injury_filter') == 'ok'
              and (now - checked).total_seconds() <= MAX_INJURY_AGE_MIN * 60)
    return {tuple(row) for row in rows}, recent


def injury_exclusions(paper, now):
    return injury_report(paper, now)[0]


def is_excluded(name, team, exclusions):
    if not name or not team:
        return True
    if not exclusions:
        return False
    from storylines_v58 import norm
    return (norm(name), str(team).upper()) in exclusions


def filter_market(odds, paper, now):
    """Also apply the same saved injury check to EdgeLab's odds-only scoring shortlist."""
    exclusions = injury_exclusions(paper, now)
    return dict(odds or {}, rows=[row for row in (odds or {}).get('rows') or []
                                 if not is_excluded(row.get('player'), row.get('team'), exclusions)])


def build_board(games, market, paper=None, frozen=None, now=None, *, top=TOP_PER_GAME):
    """Return one card per upcoming game, including an explicit empty state. Selected-slate data only."""
    now = now or datetime.now(timezone.utc)
    paper, frozen = paper or {}, frozen or {}
    exclusions, injury_verified = injury_report(paper, now)
    if market and market.get('demo'):
        market = {}
    paper_games = paper.get('games') or {}
    paper_players = paper.get('players') or {}
    accuracy_players = {valid_pid(r[0]): r for r in (frozen.get('players') or [])
                        if isinstance(r, (list, tuple)) and len(r) > 3 and valid_pid(r[0])}
    frozen_at = stamp(frozen.get('frozen_at'))
    frozen_games = {str(g) for g in (frozen.get('games') or [])}
    quote_rows = {}
    for q in (market or {}).get('rows') or ():
        pid = valid_pid(q.get('pid'))
        if pid and q.get('game') and q.get('team') and str(q.get('phase') or '').lower() not in ('live', 'final'):
            key = (q['game'], pid, q['team'])
            # Reject ambiguous duplicate matched rows, never choose a name-only match.
            quote_rows[key] = q if key not in quote_rows else None
    cards = []
    for g in sorted(games or [], key=lambda g: str(g.get('Start (UTC)') or '')):
        start = stamp(g.get('Start (UTC)'))
        phase = str(g.get('Status') or '').upper()
        gid, away, home = str(g.get('Game ID')), g.get('Away'), g.get('Home')
        if not start or now >= start or (phase and phase not in PREGAME) or not away or not home:
            continue
        match = f'{away} @ {home}'
        pg = paper_games.get(gid) or {}
        if pg.get('closed') or pg.get('final'):
            continue
        ps = stamp(pg.get('scanned_at'))
        use_paper = bool(pg and ps and ps <= now and ps < start and pg.get('away') == away and pg.get('home') == home)
        models = []
        if use_paper:
            # A scanned game uses only its saved roster; do not reintroduce filtered injuries.
            for pid, r in paper_players.items():
                if len(r) >= 8 and r[1] in (away, home) and r[7] is None and probability(r[3]) is not None:
                    models.append((valid_pid(pid), r[0], r[1], float(r[3]), 'EdgeLab engine', r))
        elif frozen_at and frozen_at <= now and frozen_at < start and gid in frozen_games and not frozen.get('demo'):
            for pid, r in accuracy_players.items():
                if r[2] in (away, home) and probability(r[3]) is not None:
                    models.append((pid, r[1], r[2], float(r[3]), 'Frozen stats model', None))
        qualified, watch = [], []
        priced, rejected_vig, injured_excluded = 0, 0, 0
        for pid, name, team, p, model_source, pr in models:
            if not pid:
                continue
            if is_excluded(name, team, exclusions):
                injured_excluded += 1
                continue
            q = quote_rows.get((match, pid, team)) or {}
            quotes = q.get('ev_quotes') or {}
            if not quotes and pr is not None:
                quotes = quote_from_paper(paper, pid, pr)
            if not quotes:
                continue
            priced += 1
            options = []
            for book, qo in quotes.items():
                if not book or not isinstance(qo, dict):
                    continue
                yes = parse_american(qo.get('yes'))
                fair, vig, method = market_fair(yes, qo.get('no'))
                value = ev(p, yes)
                if value is None or fair is None:
                    continue
                if vig is not None and vig > MAX_MEASURED_VIG + 1e-9:
                    rejected_vig += 1
                    continue
                updated = stamp(qo.get('updated'))
                fresh = bool(updated and updated <= now and updated < start
                             and (now - updated).total_seconds() <= MAX_AGE_MIN * 60)
                options.append({'book': book, 'odds': yes, 'no': parse_american(qo.get('no')),
                                'fair': fair, 'vig': vig, 'method': method, 'ev': value, 'fresh': fresh})
            if not options:
                continue
            fresh = [o for o in options if o['fresh']]
            pool = fresh or options
            best = max(pool, key=lambda o: o['ev'])
            if best['ev'] < MIN_EV - 1e-9:
                continue
            # Include the offered market only when no independent reference exists.
            reference = [o['fair'] for o in pool if o['book'] != best['book']]
            market_p = median(reference or [best['fair']])
            item = dict(best, pid=pid, name=name, team=team, model=p, market=market_p,
                        model_source=model_source, books=len(pool), independent_reference=bool(reference),
                        injury_ok=injury_verified)
            (qualified if best['fresh'] and use_paper else watch).append(item)
        sort = lambda r: (-r['ev'], -r['model'], str(r['name']))
        cards.append({'game': match, 'start': start, 'qualified': sorted(qualified, key=sort)[:top],
                      'watch': sorted(watch, key=sort)[:top], 'models': len(models), 'priced': priced,
                      'rejected_vig': rejected_vig, 'injury_verified': injury_verified,
                      'has_injury_report': exclusions is not None, 'injured_excluded': injured_excluded})
    return cards


def _pct(p):
    return f'{p:.1%}'


def likelihood_band(p):
    """Descriptive model probability only, independent of expected return."""
    if p >= HIGH_GOAL_CHANCE:
        return 'high', 'High'
    if p >= MODERATE_GOAL_CHANCE:
        return 'moderate', 'Moderate'
    return 'low', 'Low'


def _row(r, i, watch=False):
    e = escape
    no = price_label(r['no']) if r['no'] is not None else 'N/A'
    vig = _pct(r['vig']) if r['vig'] is not None else 'Unknown'
    status = (('PRICE NOT VERIFIED' if not r['fresh'] else 'FROZEN MODEL ONLY') if watch else
              'ESTIMATED EDGE' if r.get('injury_ok') else 'INJURY UPDATE PENDING')
    market_label = 'Other books’ fair estimate' if r['independent_reference'] else 'Single-book fair estimate'
    band, band_label = likelihood_band(r['model'])
    _pid = valid_pid(r.get('pid'))
    _anchor = f' id="ev-pid-{e(_pid)}" data-pid="{e(_pid)}"' if _pid else ''
    return f'''<div class="ev-row"{_anchor}>
      <div class="ev-identity"><div class="ev-rank">{i}</div><div><strong>{e(str(r['name']))}</strong><small>{e(r['team'])} · {e(r['model_source'])}</small></div>
      <div class="ev-tag {'ev-muted' if watch or not r.get('injury_ok') else 'ev-green'}">{status}</div></div>
      <div class="ev-metrics">
        <div><small>Best Yes</small><b>{price_label(r['odds'])}</b><small>{e(r['book'])}</small></div>
        <div><small>Model chance</small><b>{r['model']:.2%}</b><span class="ev-prob ev-prob-{band}">{band_label}</span></div>
        <div><small>Fair market %</small><b>{_pct(r['market'])}</b></div>
        <div><small>Estimated EV</small><b class="{'ev-muted' if watch else 'ev-green'}">+{_pct(r['ev'])}</b></div>
      </div>
      <div class="ev-detail">No: {no} · Measured vig: {vig} · {e(r['method'])} · {r['books']} book{'s' if r['books'] != 1 else ''} · {market_label}</div>
    </div>'''


CSS = """
<style>
.ev76{font-family:inherit;color:inherit;--ev-green:#16965c;--ev-line:rgba(128,145,160,.30);--ev-bg:rgba(128,145,160,.06)}
.ev76 *{box-sizing:border-box}
.ev-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:15px}
.ev-head h2{font-size:1.45rem;line-height:1.2;margin:0 0 5px!important;color:inherit;font-weight:800}
.ev-head p,.ev-note{font-size:.78rem;opacity:.75;margin:0!important;line-height:1.45}
.ev-rules{display:flex;gap:7px;flex-wrap:wrap;margin:0 0 12px}
.ev-rule{border:1px solid var(--ev-line);border-radius:7px;padding:6px 9px;font-size:.77rem;font-weight:650;white-space:nowrap}
.ev-games{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.ev-game{border:1px solid var(--ev-line);border-radius:13px;overflow:hidden;background:var(--ev-bg);min-width:0}
.ev-gameheader{padding:13px 14px;border-bottom:1px solid var(--ev-line);display:flex;justify-content:space-between;align-items:center;gap:8px}
.ev-gameheader b{font-size:1.12rem;letter-spacing:.015em;font-weight:800}
.ev-gameheader small{font-size:.73rem;opacity:.7}
.ev-row{padding:12px 14px;border-bottom:1px solid var(--ev-line);min-width:0}
.ev-row:last-child{border-bottom:0}.ev-identity{display:flex;align-items:center;gap:9px;margin-bottom:10px}
.ev-identity strong{font-size:.96rem;line-height:1.2;overflow-wrap:anywhere}.ev-identity small{display:block;font-size:.72rem;opacity:.72}
.ev-rank{border-radius:7px;border:1px solid var(--ev-line);min-width:25px;height:25px;display:grid;place-items:center;font-size:.72rem;font-weight:700}
.ev-tag{font-size:.58rem;letter-spacing:.04em;margin-left:auto;text-align:right;font-weight:750}
.ev-metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:5px}
.ev-metrics div{min-width:0}.ev-metrics small{display:block;font-size:.66rem;line-height:1.2;opacity:.72}
.ev-metrics b{display:block;font-size:1.05rem;font-weight:800;line-height:1.3;font-variant-numeric:tabular-nums}
.ev-prob{display:inline-block;font-size:.64rem;font-weight:750;line-height:1.3;border-radius:5px;padding:2px 5px;margin-top:2px;white-space:nowrap}
.ev-prob-high{color:#137b48;background:rgba(22,166,91,.15)}
.ev-prob-moderate{color:#956100;background:rgba(219,153,23,.18)}
.ev-prob-low{color:inherit;background:rgba(128,145,160,.15)}
.ev-green{color:var(--ev-green)}.ev-muted{color:inherit;opacity:.75}
.ev-detail{font-size:.65rem;line-height:1.4;opacity:.73;margin-top:9px;overflow-wrap:anywhere}
.ev-empty{padding:15px;font-size:.82rem;opacity:.74;line-height:1.45}
.ev-note{margin-top:12px!important}
@media(prefers-color-scheme:dark){.ev76{--ev-green:#4ade80}.ev-prob-high{color:#86efac}.ev-prob-moderate{color:#fcd34d}}
@media(max-width:830px){.ev-games{grid-template-columns:1fr}}
@media(max-width:350px){.ev-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}}
/* V8.7: a Numbers card EV badge links to the row anchor (ev-pid- plus the player id); highlight the targeted row without JavaScript. */
.ev76 .ev-row{scroll-margin-top:80px}
.ev76 .ev-row:target{background:rgba(56,225,255,.12);box-shadow:inset 3px 0 0 #38e1ff,0 0 0 1px rgba(56,225,255,.45);border-radius:10px}
</style>
"""


def section_html(cards, *, demo=False):
    from zoneinfo import ZoneInfo
    e = escape
    sections = []
    for c in cards:
        start = c['start'].astimezone(ZoneInfo('America/New_York')).strftime('%I:%M %p ET').lstrip('0')
        content = ''.join(_row(r, i + 1) for i, r in enumerate(c['qualified']))
        if not content:
            reason = ('No eligible model or matched odds yet.' if not c['priced'] else 'No fresh, qualifying estimate meets all filters.')
            content = f'<div class="ev-empty">{reason}</div>'
        if c['watch']:
            content += '<div class="ev-empty"><b>Research only · not a qualifying estimate</b></div>'
            content += ''.join(_row(r, i + 1, True) for i, r in enumerate(c['watch']))
        if c.get('lock_unavailable'):
            content = ('<div class="ev-empty">Locked at game start · unavailable. No pregame EV Intelligence table was '
                       'saved for this game, so no picks are shown.</div>')
        elif not c.get('injury_verified'):
            note = ('Injury update pending · last verified exclusions retained.' if c.get('has_injury_report') else
                    'Injury update pending · no verified report yet; check player availability.')
            content = f'<div class="ev-empty">{note}</div>' + content
        lock = ''
        if c.get('locked'):
            lock = ' · 🔒 Locked at game start' + (' (from saved pregame data)' if c.get('lock_source') == 'saved' else '')
        sections.append(f'<div class="ev-game"><div class="ev-gameheader"><b>{e(c["game"])}</b><small>{start}{lock}</small></div>{content}</div>')
    if not sections:
        sections = ['<div class="ev-empty">No upcoming games with a verified pregame start on this slate.</div>']
    return CSS + f'''<section class="ev76">
      <div class="ev-head"><div><h2>EV Intelligence · Best per game</h2><p>{'Illustrative preview · fictional prices and players' if demo else 'Anytime goal · highest estimated return per unit · upcoming games, plus each started game locked as it stood at puck drop'}</p></div></div>
      <div class="ev-rules"><div class="ev-rule">14% fixed probability haircut</div><div class="ev-rule">Measured vig ≤ 14%</div><div class="ev-rule">Estimated EV ≥ 5%</div><div class="ev-rule">Top 3 / game</div><div class="ev-rule">Known injuries excluded</div></div>
      <p class="ev-note" style="margin:0 0 10px!important"><span class="ev-prob ev-prob-high">High ≥30%</span> <span class="ev-prob ev-prob-moderate">Moderate 20–&lt;30%</span> <span class="ev-prob ev-prob-low">Low &lt;20%</span> &nbsp; Model scoring likelihood, separate from EV.</p>
      <div class="ev-games">{''.join(sections)}</div>
      <p class="ev-note">Model EV = model chance × decimal odds − 1. Model estimates are experimental, not proven profitable.
      Actual two-sided vig is shown only for matched Yes/No prices. Otherwise fair market chance uses the fixed historical correction.
      Prices older than 60 minutes are research only. Known injuries and suspensions are excluded using the last verified report. Picks stay visible with an injury-update-pending label when the report is missing, a refresh fails, or it is older than 120 minutes. A verified refresh removes newly unavailable players and reranks the remaining eligible players. Missing prices are never invented.</p></section>'''
