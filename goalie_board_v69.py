"""V6.9 Matchup page: 'Who scores most on him' leaderboard per goalie (display only; nothing here feeds a model).

Data = goalie_pos_v59.load() (the goalie's own NHL play-by-play, this season + last, every club he faced, empty net and
shootout excluded). This module only turns that into HTML and into the 'H2H' pairs the Matchup threat rows use:

* ``card``        one goalie's card: top-10 shooters table (By goals / By goals per shot) + compact clubs table.
* ``merge_pairs`` replaces the old 'meetings of tonight's two clubs' shooter-vs-goalie pairs of the goalies we loaded with
                  the all-club pairs, so threat rows / flags no longer miss a shooter's history from other clubs.
* ``caption``     coverage window + shrinkage note.

Layout is container-query driven (assets/goalie_board.css): wide card = one-line rows with a header, narrow card
(phone, or two cards side by side on a tablet) = name line + labelled stat line, so nothing overlaps at any width.
"""
from __future__ import annotations

import html as _html

import goalie_pos_v59 as gpos
import goalie_weak_v59 as gweak

MODES = {'By goals': 'goals', 'By goals per shot': 'rate'}
POS_NAME = {'C': 'Center', 'L': 'Left wing', 'R': 'Right wing', 'D': 'Defense'}


def esc(v):
    return _html.escape(str(v if v is not None else ''), quote=True)


def pct(x, d=1):
    return f'{x * 100:.{d}f}%'


def _row(r):
    tip = (f'{r["name"]} · {POS_NAME.get(r["pos"], "position n/a")} · {r["team"] or "team n/a"} (latest club vs him) · {r["goals"]} G on '
           f'{r["shots"]} SOG in {r["games"]} game(s) · raw {pct(r["rate"])} · shrunk {pct(r["adj"])} vs league {pct(r["p0"])} for his position')
    return (f'<div class="gbr" role="row" title="{esc(tip)}"><span class="gbk" role="cell">{r["rank"]}</span>'
            f'<b class="gbn" role="cell">{esc(r["name"])}</b><span class="gbp" role="cell" title="{esc(POS_NAME.get(r["pos"], ""))}">{esc(r["label"])}</span>'
            f'<span class="gbt" role="cell">{esc(r["team"] or "—")}</span>'
            f'<span class="gbs s1 gg" role="cell" data-l="G">{r["goals"]}</span><span class="gbs s2" role="cell" data-l="SOG">{r["shots"]}</span>'
            f'<span class="gbs s3" role="cell" data-l="G/SOG">{pct(r["rate"])}</span>'
            f'<span class="gbs s4 ga{" hot" if r["ratio"] >= gweak.PLAYER_RATIO else ""}" role="cell" data-l="Adj">{pct(r["adj"])}</span></div>')


def shooters_table(rows):
    head = ('<div class="gbr gbh" role="row"><span class="gbk" role="columnheader">#</span><span class="gbn" role="columnheader">Player</span>'
            '<span class="gbp" role="columnheader">Pos</span><span class="gbt" role="columnheader">Team</span><span class="gbs" role="columnheader">G</span>'
            '<span class="gbs" role="columnheader">SOG</span><span class="gbs" role="columnheader">G/SOG</span>'
            '<span class="gbs" role="columnheader" title="Goals per shot, shrunk toward the league rate for his position">Adjusted</span></div>')
    return f'<div class="gbt-tbl" role="table" aria-label="Top shooters against this goalie">{head}{"".join(_row(r) for r in rows)}</div>'


def teams_table(rows):
    if not rows:
        return ''
    head = ('<div class="gbr gbm gbh" role="row"><span class="gbn" role="columnheader">Club</span><span class="gbs" role="columnheader">G</span>'
            '<span class="gbs" role="columnheader">Shots</span><span class="gbs" role="columnheader">SV%</span>'
            '<span class="gbs" role="columnheader" title="Shrunk goals per shot vs his own overall rate">vs avg</span></div>')
    body = ''.join(
        f'<div class="gbr gbm" role="row"><b class="gbn" role="cell">{esc(r["team"])}</b><span class="gbs s1 gg" role="cell" data-l="G">{r["goals"]}</span>'
        f'<span class="gbs s2" role="cell" data-l="Shots">{r["shots"]}</span><span class="gbs s3" role="cell" data-l="SV%">{r["sv"]:.3f}</span>'
        f'<span class="gbs s4{" hot" if r["ratio"] >= gweak.TEAM_RATIO else ""}" role="cell" data-l="vs avg">{r["ratio"]:.2f}×</span></div>'
        for r in rows)
    return f'<h5 class="gbh5">Clubs that score on him</h5><div class="gbt-tbl" role="table" aria-label="Clubs by goals against this goalie">{head}{body}</div>'


def card(goalie, team, data, by='goals'):
    """One goalie's leaderboard card (HTML). ``data`` = goalie_pos_v59.load() output or None."""
    g = goalie or {}
    name = esc(g.get('name') or 'Goalie')
    head = (f'<div class="gbhd"><b>{name}</b><small>{esc(team)} goalie · who scores most on him · '
            f'{"ranked by goals" if by == "goals" else "ranked by shrunk goals per shot"}</small></div>')
    if not data or not data.get('detail_games'):
        why = 'No play-by-play loaded for this goalie yet (no NHL id, no games in the window, or the NHL feed is unavailable).'
        return f'<div class="gtc gbc">{head}<p class="gbe">{why}</p></div>'
    rows = gpos.leaderboard(data, by=by)
    if not rows:
        body = '<p class="gbe">No shooter has scored on him yet in this window.</p>' if by == 'goals' else \
            f'<p class="gbe">No shooter has both a goal and {gpos.MIN_SHOTS_RATE}+ shots on goal against him yet.</p>'
    else:
        body = shooters_table(rows)
    return (f'<div class="gtc gbc">{head}{body}{teams_table(gpos.team_table(data))}'
            f'<p class="gtf">{data["detail_games"]} of {data.get("games_listed", data["detail_games"])} games read · {esc(data.get("window", ""))}</p></div>')


def caption(datas, by='goals'):
    """Coverage + method note under the cards. ``datas`` = loaded data dicts (None ignored)."""
    ok = [d for d in datas if d and d.get('detail_games')]
    win = esc(ok[0]['window']) if ok else esc('this and last season')
    lg = ', '.join(f'{gpos.LABEL[p]} {pct(gpos.league_rate(p))}' for p in gpos.POS)
    rank = ('Ranked by goals; ties go to the higher adjusted rate, then fewer shots.' if by == 'goals' else
            f'Ranked by adjusted goals per shot among shooters with {gpos.MIN_SHOTS_RATE}+ SOG against him and at least 1 goal.')
    return (f'Coverage: {win}, regular season + playoffs, every club he faced (a skater’s goals count whichever team he played for; '
            f'Team = his club in his latest game vs him). Real NHL play-by-play, all strengths, empty-net goals and shootouts excluded. '
            f'Adjusted = (goals + {gweak.K_PLAYER} × league rate) / (SOG + {gweak.K_PLAYER}): small samples are pulled toward the league rate for the '
            f'shooter’s own position ({lg}; {gpos.LEAGUE_SRC}). {rank} Display only, not in the model.')


def merge_pairs(h2h_data, datas):
    """Matchup H2H data with each loaded goalie's shooter pairs replaced by the all-club ones.

    ``datas`` = [goalie_pos_v59.load() output]; only goalies with play-by-play detail are replaced, the rest keep the
    meetings-only pairs. Returns a new dict (input untouched) with 'all_clubs' = number of goalies replaced."""
    base = dict(h2h_data or {})
    pairs = dict(base.get('pairs') or {})
    n = 0
    for d in datas:
        if not d or not d.get('detail_games') or not d.get('goalie_id'):
            continue
        gid = int(d['goalie_id'])
        pairs = {k: v for k, v in pairs.items() if k[1] != gid}
        pairs.update(gpos.pairs_for(d))
        n += 1
    base['pairs'] = pairs
    base['all_clubs'] = n
    return base


def coverage_label(meetings_label, datas):
    """H2H coverage text for the threat rows: all-club window when every goalie loaded, mixed note when only some did."""
    ok = [d for d in datas if d and d.get('detail_games')]
    if not ok:
        return meetings_label
    if len(ok) == len(datas):
        return f'vs all clubs · {ok[0]["window"]}'
    return f'vs all clubs · {ok[0]["window"]} (goalie without data: {meetings_label})'
