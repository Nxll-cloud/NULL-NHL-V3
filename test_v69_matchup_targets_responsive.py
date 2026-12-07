"""V6.9 Matchup targets (Home) responsive layout: the block renders, and assets/matchup_responsive.css (loaded by v55_ui.design_css) carries the phone / tablet / desktop rules.
Visual QA (390 / 768 / 1024 / 1280 / 1440 / 1920 px) was done in headless Chromium; these tests pin the CSS contract so it cannot silently regress."""
import re
from pathlib import Path

import v55_ui as v5

ASSETS = Path(__file__).resolve().parent / 'assets'
V69 = (ASSETS / 'matchup_responsive.css').read_text()
OLD = (ASSETS / 'responsive.css').read_text()


def _log():
    return [{'shots': (i * 3) % 7 + 1, 'goals': 1 if i in (2, 6) else 0, 'date': f'2026-12-0{i % 9 + 1}', 'opp': 'MTL'} for i in range(10)]


def _p(team, i, name, pos, badges):
    return {'player': name, 'player_id': f'847840{i}', 'team': team, 'form_pct': 90 - i, 'form_label': f'{90 - i}%', 'stat_rank': i + 2,
            'matches': 2, 'badges': badges, 'jersey': 10 + i, 'log': _log(), 'position': pos,
            'goalie_weak': {'kind': 'player', 'goalie': 'Scott Wedgewood', 'status': 'confirmed', 'goals': 3, 'sog': 14, 'games': 4, 'window': '2021', 'shrunk': .12}}


def _goalie(name, pid):
    s = {'Goalie': name, 'Player ID': pid, 'GA': 28, 'GAA': 2.93, 'SV%': .896, 'GP': 10, 'Position': 'G'}
    return {'starter_stats': s, 'starter_label': 'Probable starter', 'starter': {'source': 'ESPN', 'fetched_at': '2026-12-07T09:44:00Z'}, 'leakiest': s}


def _data(empty=False):
    t = {} if empty else {
        'COL': [_p('COL', 0, 'Valeri Nichushkin-Hartmanwitz', 'RW', ['Stats', 'Numbers', 'Overlap', 'Intel pick', 'Odds +120']), _p('COL', 1, 'Cale Makar', 'D', [])],
        'NYI': [_p('NYI', 0, 'Mathew Barzal', 'C', ['Stats']), _p('NYI', 1, 'Bo Horvat', 'C', ['Odds +160'])]}
    return {'season': '20262027', 'featured': {'key': '1', 'away': 'COL', 'home': 'NYI', 'start': '2026-12-07T23:00:00Z', 'game_id': '1', 'venue': 'UBS Arena'},
            'weak_side': 'NYI', 'goalies': {'NYI': _goalie('Scott Wedgewood', '8477365'), 'COL': _goalie('Ilya Sorokin', '8478009')}, 'targets': t}


def _blocks(css):
    css, out, depth, start, pre = re.sub(r'/\*.*?\*/', '', css, flags=re.S), [], 0, 0, ''
    for i, ch in enumerate(css):
        if ch == '{':
            if depth == 0:
                pre, start = css[start:i].strip(), i + 1
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                out.append((pre, css[start:i])); start = i + 1
    return out


def test_block_renders_with_players_and_empty_state():
    html = v5.matchup_section(_data())
    assert 'class="sec mc"' in html and html.count('class="mcol"') == 2 and html.count('<li class="tr') == 4
    for needle in ('class="mgrid"', 'class="gcs"', 'class="tn"', 'class="tf"', 'class="tt"', 'class="gwr"', 'Nichushkin-Hartmanwitz'):
        assert needle in html
    empty = v5.matchup_section(_data(empty=True))
    assert 'tr none' in empty and 'Player targets appear' in empty


def test_css_is_shipped_and_sanitizer_safe():
    assert not re.search(r'<[/\w!]', V69)
    assert V69.count('{') == V69.count('}')
    css = v5.design_css('dark')
    assert css.index('V6.9 Matchup targets') > css.index('V6.7 responsive readability layer')   # loaded after the older layers
    assert 'V6.9 Matchup targets' in v5.design_css('light')


def test_fluid_grid_and_no_fixed_two_columns():
    body = ' '.join(b for p, b in _blocks(V69) if p == '.v55 .mc .mgrid')
    assert 'repeat(auto-fit,minmax(min(100%,480px),1fr))' in body          # 1 column on phone/tablet, 2 once each card gets 480px
    gcs = ' '.join(b for p, b in _blocks(V69) if p == '.v55 .mc .gcs')
    assert 'minmax(min(100%,260px),1fr)' in gcs                             # goalie cards stack until each gets 260px
    assert '.mgrid' not in re.sub(r'/\*.*?\*/', '', OLD)   # the old forced 300px / 1fr !important mgrid rules are gone


def test_rows_wrap_and_never_clip_names():
    sel = {p: b for p, b in _blocks(V69)}
    name = sel['.v55 .mc .tn b.tnp']
    assert 'white-space:normal' in name and 'overflow-wrap:anywhere' in name and 'clamp(' in name
    assert 'white-space:normal' in sel['.v55 .mc .tn b.tnp .tnn']
    assert 'min-width:0' in sel['.v55 .mc .mcol'] and 'container-type:inline-size' in sel['.v55 .mc .mcol']
    assert 'minmax(0,1fr)' in sel['.v55 .mc .tl > .tr']                    # name column can shrink: no overflow
    assert 'flex-wrap:wrap' in sel['.v55 .mc .tr > .tt'] and 'flex-wrap:wrap' in sel['.v55 .mc .gl']
    assert 'clamp(' in sel['.v55 .mc .sh h3'] and 'display:block' in sel['.v55 .mc .sh h3']   # title + arena no longer squeezed into a flex row


def test_phone_tablet_desktop_breakpoints():
    pre = [p for p, _ in _blocks(V69)]
    assert '@media (max-width:420px)' in pre                                 # phone: tighter rank/photo/form columns
    assert '@container (min-width: 760px)' in pre                            # tablet single column and any wide card: one-line rows
    inner = dict(_blocks(dict(_blocks(V69))['@container (min-width: 760px)']))
    cols = inner['.v55 .mc .tl > .tr']
    assert re.search(r'grid-template-columns:28px 56px minmax\(0,1fr\) minmax\(104px,128px\) minmax\(200px,250px\)', cols)
    assert 'grid-column:5' in inner['.v55 .mc .tr > .tt'] and 'grid-row:1' in inner['.v55 .mc .tr > .tt']
    compact = dict(_blocks(V69))['.v55 .mc .tl > .tr']
    assert 'grid-template-columns:22px 48px minmax(0,1fr) minmax(72px,auto)' in compact   # default = phone / narrow desktop card, also the no-container-query fallback


def test_small_print_has_a_13px_floor_on_every_width():
    floor = [b for p, b in _blocks(V69) if p.startswith('.v55 .mc :is(small,.chip,.npos')]
    assert floor and 'max(13px,.8125rem)' in floor[0]
    assert 'min-height:18px' in dict(_blocks(V69))['.v55 .mc .hc']             # goal numbers fit the heat cells at 13px


def test_matchup_rows_keep_their_data_hooks():
    """Layout only: the markup the CSS targets and the numbers inside it are unchanged."""
    html = v5.target_row('20262027', 1, _p('COL', 0, 'Cale Makar', 'D', ['Stats']))
    assert html.index('class="rk"') < html.index('class="tm"') < html.index('class="tn"') < html.index('class="tf"') < html.index('class="tt"') < html.index('class="gwr"')
    assert '90%' in html and '#10' in html and 'vs G' in html
