"""Matchup Center display-only responsive cards; none of these helpers change rankings."""
import math
from pathlib import Path

import jersey_v61 as jersey
import matchup_center_v54 as mc
import pos_tag_v59 as pos
import ui_theme_v53 as ui
import v55_ui as v5
import v56_ui as v56


CSS = (Path(__file__).parent / 'assets' / 'matchup_center.css').read_text()


def player_metadata(ranked):
    """Read roster metadata by team and NHL ID; never join two players on a name."""
    if ranked is None or not hasattr(ranked, 'to_dict'):
        return {}
    cols = [c for c in ('Team', 'Player ID', 'Jersey', 'Position') if c in ranked.columns]
    return {(v5.team_code(r.get('Team')), v5.pid_str(r.get('Player ID'))): r
            for r in ranked[cols].to_dict('records') if v5.pid_str(r.get('Player ID'))}


def player_label(record, team, metadata):
    row = metadata.get((v5.team_code(team), v5.pid_str(record.get('player_id') or record.get('pid'))), {})
    number = jersey.norm(record.get('jersey'))
    if number is None:
        number = jersey.norm(row.get('Jersey'))
    code = pos.code(record.get('position') or record.get('pos')) or pos.code(row.get('Position'))
    chips = (f'<span class="mc-number" aria-label="Jersey number {number}">#{number}</span>' if number is not None else '')
    chips += (f'<span class="mc-position" title="{pos.LABEL[code]}">{code}</span>' if code else '')
    return (f'<span class="mc-player-label"><b>{ui.esc(record.get("player") or record.get("name") or "")}</b>'
            + (f'<span class="mc-player-meta">{chips}</span>' if chips else '') + '</span>')


def target_card(rank, record, team, season, metadata):
    badges = ''.join(ui.badge(t, b) for t, b in record.get('badges', ()))
    srank = f"Stat rank #{record['stat_rank']}" if record.get('stat_rank') else 'Unranked'
    return (f'<div class="np-mt mc-target"><span class="np-trow-rank">{int(rank)}</span>'
            f'{ui.avatar(ui.mug_url(team, record.get("player_id"), season), "sm")}'
            f'<div class="np-mt-info">{player_label(record, team, metadata)}'
            f'<small>Form {ui.format_form_pct(record.get("form"))} · {srank} · {int(record.get("matches") or 0)} matches</small>'
            f'<div class="np-lead-badges">{badges}</div></div></div>')


def goalie_card(summary, goalies, threat_html='', position=None, extra=''):
    """Always-visible team totals, the goalie matchup, and the opposing skaters."""
    team = summary['Team']
    tone = summary['Tone']
    tag = {'opportunity': 'Leaky Opportunity', 'stingy': 'Stingy', 'neutral': 'Middle of comparison', 'none': 'No data'}.get(tone, '')
    rank = f'<span class="np-gk-pos">#{int(position)}</span>' if position else ''
    ga = str(int(summary['GA'])) if summary['Goalies'] else '—'
    gaa = ui.fmt_num(summary['GAA'], 2)
    rows = ''.join(ui._gk_line(g) for g in goalies) or '<p class="np-gk-empty">No season goalie stats for this team.</p>'
    detail = threat_html or '<p class="np-gk-empty">No opposing threat preview for this team.</p>'
    return (f'<section class="np-gk np-gk-{tone} mc-goalie"><header class="np-gk-head">{rank}{ui.logo(team, 30)}'
            f'<span class="mc-goalie-title"><b>{ui.esc(mc.TEAM_NAMES.get(team, team))}</b>'
            f'<small>{ui.esc(team)} · {tag}</small></span><span class="mc-goalie-totals"><b>{ga} GA</b><b>{gaa} GAA</b></span>'
            f'</header><div class="mc-goalie-detail">{extra}<h4>Goalie vs opposing threats</h4>'
            f'<div class="v55" data-theme="{v5.theme()}">{detail}</div>'
            f'<h4>Season goals allowed by goalie</h4>{rows}</div></section>')


def threats(goalie, team, shooters, season, coverage, pos_mark, metadata):
    return v56.goalie_threats(goalie, team, shooters, season, coverage, pos_mark=pos_mark,
                             shooter_label=lambda r: player_label(r, r.get('team'), metadata))


def game_top_threat(view):
    """The single highest-ranked available shooter across this game's two goalie pools."""
    if not view or view.get('highlight_unavailable'):
        return None
    candidates = []
    for goalie_team, shooters in ((view or {}).get('threats') or {}).items():
        for shooter in shooters:
            try:
                rank = float(shooter['rank'])
                score = float(shooter['p_next'])
            except (KeyError, TypeError, ValueError):
                continue
            if (math.isfinite(rank) and rank >= 1 and math.isfinite(score) and score > 0
                    and v5.pid_str(shooter.get('pid')) and shooter.get('name')
                    and shooter.get('team') != goalie_team):
                candidates.append((rank, -score, v5.pid_str(shooter['pid']), shooter))
    return min(candidates, key=lambda x: x[:3])[-1] if candidates else None


def _game_header(game, time_label='', venue_label=''):
    away, home = game['away'], game['home']
    heading = f'{v5.logo(away, "lg")}<span>{v5.esc(away)} at {v5.esc(home)}</span>{v5.logo(home, "lg")}'
    stamp = f'<small>{v5.esc(time_label + venue_label)}</small>' if time_label or venue_label else ''
    return f'<header class="mc-game-head"><h3>{heading}</h3>{stamp}</header>'


def top_threat_card(game, view, metadata, season):
    """One compact lead card per game in place of the old four Intelligence cards."""
    away, home = game['away'], game['home']
    pick = game_top_threat(view)
    if pick:
        goalie_team = home if pick['team'] == away else away
        basis = (view or {}).get('basis', '')
        basis_label = ('Live next-goal ranking' if basis == 'live next-goal %'
                       else 'Pregame ranking (game over)' if 'game over' in basis
                       else 'Pregame ranking')
        evidence = f'{v5.esc(pick["team"])} vs {v5.esc(goalie_team)} · {basis_label}'
        h2h = pick.get('h2h') or {}
        if h2h.get('sog') and h2h.get('goals') is not None:
            evidence += f' · H2H: {int(h2h["goals"])} G on {int(h2h["sog"])} SOG'
        portrait = ui.avatar(ui.mug_url(pick['team'], pick['pid'], season), "sm")
        lead = (f'<div class="mc-threat-person">{portrait}<div>{player_label(pick, pick["team"], metadata)}'
                f'<small>{evidence}</small></div></div>')
    else:
        lead = '<small>No ranked scoring threat available.</small>'
    return (f'<article class="mc-threat-card" data-mc-threat="{v5.esc(game["key"])}">{_game_header(game)}'
            f'<div class="mc-game-lead">{lead}</div></article>')


def game_card(game, time_label, venue_label, goalie_grid):
    """The score/time and both always-visible goalie matchups, scoped to this game."""
    return (f'<section class="mc-game-card" data-mc-game="{v5.esc(game["key"])}">'
            f'{_game_header(game, time_label, venue_label)}{goalie_grid}</section>')
