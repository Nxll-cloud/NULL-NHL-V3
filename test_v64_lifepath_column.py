"""Life Path column on the Numbers page ranked tables (By Game TOP PICK / RUNNER-UP boards
and the Date & arena match table). Display only: uses the existing birthdate method."""
import pandas as pd

import gem_match_v58 as gmx
import lifepath_v61 as lp
import numboard_v56 as nb
import numbers_v58_ui as nv
import player_targets_v49 as pt

DAY = '2026-11-22'  # 1989-09-29 -> 47/11; 1997-07-26 -> 41/5; missing -> —


def _ranked():
    return pd.DataFrame([
        {'Player': 'Alpha One', 'Player ID': 1, 'Team': 'TOR', 'V3.2 Adjusted Index': 10, 'Jersey': 21, 'Birth date': '1989-09-29'},
        {'Player': 'Beta Two', 'Player ID': 2, 'Team': 'TOR', 'V3.2 Adjusted Index': 20, 'Jersey': 5, 'Birth date': '1997-07-26'},
        {'Player': 'Gamma Three', 'Player ID': 3, 'Team': 'TOR', 'V3.2 Adjusted Index': 30, 'Jersey': None, 'Birth date': None},
    ])


def _targets():
    return pt.target_rows(_ranked(), 'TOR', 'Toronto Maple Leafs', 'Scotiabank Arena', DAY)


def _boards():
    return nb.slate_boards([{'game': {'away': 'TOR', 'home': 'BOS', 'arena': 'TD Garden', 'start': '2026-11-23T00:00:00Z'},
                             'away_targets': _targets(), 'home_targets': []}])


def _by_name():
    return {t['player']: t for t in _targets()}


def test_display_uses_existing_chain_and_dash_when_missing():
    assert lp.display({'life_path': lp.chain('1989-09-29'), 'birth_date': '1989-09-29'}) == '47/11'
    assert lp.display({'life_path': lp.chain('1997-07-26'), 'birth_date': '1997-07-26'}) == '41/5'
    assert lp.display({'life_path': (), 'birth_date': None}) == '—'
    assert lp.display({'Birth date': '1989-09-29'}) == '47/11'   # fallback when only a birthdate is present
    assert lp.display({}) == '—' and lp.display(None) == '—'


def test_by_game_rows_show_life_path_column_next_to_name():
    people = {p['player']: p for b in _boards() for p in (b.get('all_players') or b['players'])}
    alpha = nv.player_row(people['Alpha One'], 1)
    beta = nv.player_row(people['Beta Two'], 2)
    gamma = nv.player_row(people['Gamma Three'])
    # column sits immediately after the identity block, before match chips
    for html, value, missing in ((alpha, '47/11', False), (beta, '41/5', False), (gamma, '—', True)):
        assert 'npr-name' in html and 'npr-lpcol' in html and 'npr-m' in html
        assert html.index('npr-id') < html.index('npr-lpcol') < html.index('npr-m')
        assert f'<span class="npr-lpcol-n">{value}</span>' in html
        assert ('class="npr-lpcol none"' in html) is missing
    assert 'TOP PICK' in alpha and 'RUNNER-UP' in beta


def test_boards_html_always_shows_column_without_changing_picks():
    b = _boards()
    off = nv.boards_html(b, 4)
    assert off.count('class="npr-lpcol-n"') == 3
    assert '>47/11</span>' in off and '>41/5</span>' in off
    assert 'class="npr-lpcol none"' in off and 'Life Path unavailable' in off
    # ranked labels and player order are unchanged (Gamma, Beta, Alpha in board order of the fixture)
    assert 'TOP PICK' in off and 'RUNNER-UP' in off
    names = [p['player'] for p in b[0]['players']]
    positions = [off.index(n) for n in names]
    assert positions == sorted(positions)


def test_date_arena_match_table_has_life_path_column():
    people = _by_name()
    st = [{'game': {'away': 'TOR', 'home': 'BOS', 'arena': 'TD Garden'},
           'away_targets': list(people.values()), 'home_targets': []}]
    # Force at least one date-row per player so the column can be checked even if names miss the day number
    rows = []
    for t in people.values():
        rows.append({'Player': t['player'], 'Match type': 'date', 'Number': 4,
                     'player_id': t['player_id'], 'team': t['team'], 'calc': [],
                     'life_path': t['life_path'], 'birth_date': t['birth_date']})
    html = gmx.table_html(rows, [], 4)
    assert '<th class="gm-lp">Life Path</th>' in html
    assert html.index('>Player</th>') < html.index('Life Path') < html.index('Match type')
    assert '<span class="gm-lp-n">47/11</span>' in html
    assert '<span class="gm-lp-n">41/5</span>' in html
    assert '<span class="gm-lp-n">—</span>' in html and 'class="gm-lp none"' in html
    assert 'Life Path overlay ON' not in html


def test_life_path_column_css_is_compact_and_readable_on_tablet():
    from pathlib import Path
    css = (Path('assets/v58.css').read_text(encoding='utf-8')
           + Path('assets/mobile.css').read_text(encoding='utf-8')
           + nv.LP_STYLE)
    assert 'white-space:nowrap' in css
    assert 'max-width:1279.98px' in css and '14px' in css
    assert 'npr-lpcol' in css and 'grid-template-columns:36px minmax(0,1fr) auto 48px' in css
