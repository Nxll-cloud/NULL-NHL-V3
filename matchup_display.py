"""Matchup Center display-only responsive cards; none of these helpers change rankings."""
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
    """One native disclosure per team. Team aggregates are separate from individual goalies."""
    team = summary['Team']
    tone = summary['Tone']
    tag = {'opportunity': 'Leaky Opportunity', 'stingy': 'Stingy', 'neutral': 'Middle of comparison', 'none': 'No data'}.get(tone, '')
    rank = f'<span class="np-gk-pos">#{int(position)}</span>' if position else ''
    ga = str(int(summary['GA'])) if summary['Goalies'] else '—'
    gaa = ui.fmt_num(summary['GAA'], 2)
    rows = ''.join(ui._gk_line(g) for g in goalies) or '<p class="np-gk-empty">No season goalie stats for this team.</p>'
    detail = threat_html or '<p class="np-gk-empty">No opposing threat preview for this team.</p>'
    return (f'<details class="np-gk np-gk-{tone} mc-goalie"><summary class="np-gk-head">{rank}{ui.logo(team, 30)}'
            f'<span class="mc-goalie-title"><b>{ui.esc(mc.TEAM_NAMES.get(team, team))}</b>'
            f'<small>{ui.esc(team)} · {tag}</small></span><span class="mc-goalie-totals"><b>{ga} GA</b><b>{gaa} GAA</b></span>'
            f'<span class="mc-disclosure-arrow" aria-hidden="true">›</span></summary>'
            f'<div class="mc-goalie-detail"><h4>Season goals allowed by goalie</h4>{rows}{extra}'
            f'<h4>Goalie vs opposing threats</h4><div class="v55" data-theme="{v5.theme()}">{detail}</div></div></details>')


def threats(goalie, team, shooters, season, coverage, pos_mark, metadata):
    return v56.goalie_threats(goalie, team, shooters, season, coverage, pos_mark=pos_mark,
                             shooter_label=lambda r: player_label(r, r.get('team'), metadata))
