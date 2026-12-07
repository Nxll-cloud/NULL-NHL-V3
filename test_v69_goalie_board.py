"""V6.9 'Who scores most on this goalie' (goalie_pos_v59 leaderboard + goalie_board_v69 UI) and the cross-team blind-spot fix
in goalie_weak_v59. Fixtures only, no network."""
import json
import re
from pathlib import Path

import pytest

import feature_flags_v58 as flags
import goalie_board_v69 as gb
import goalie_pos_v59 as gp
import goalie_weak_v59 as gw
import h2h_v56 as h2h
import v55_ui as v5

HERE = Path(__file__).resolve().parent
G = 8481519          # the goalie (CHI)
AWAY, HOME = 8, 16   # team ids: MTL (8) @ CHI (16)
IDS = {8: 'MTL', 16: 'CHI', 6: 'BOS', 10: 'TOR'}


class Resp:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def _pbp(gid, shots, opp_id=8, opp='MTL', roster=None, state='OFF'):
    """shots: [(shooter, goalie, is_goal, period)] all by the club ``opp_id`` unless the tuple has a 5th item (team id)."""
    plays = []
    for sh in shots:
        s, gl, g, pt = sh[:4]
        team = sh[4] if len(sh) > 4 else opp_id
        plays.append({'typeDescKey': 'goal' if g else 'shot-on-goal', 'periodDescriptor': {'periodType': pt},
                      'details': {('scoringPlayerId' if g else 'shootingPlayerId'): s, 'goalieInNetId': gl, 'eventOwnerTeamId': team}})
    plays.append({'typeDescKey': 'goal', 'periodDescriptor': {'periodType': 'REG'}, 'details': {'scoringPlayerId': 14, 'eventOwnerTeamId': opp_id}})  # empty net
    return {'id': gid, 'gameState': state, 'awayTeam': {'id': opp_id, 'abbrev': opp}, 'homeTeam': {'id': HOME, 'abbrev': 'CHI'}, 'plays': plays,
            'rosterSpots': [{'playerId': pid, 'positionCode': pos, 'teamId': tid, 'firstName': {'default': fn}, 'lastName': {'default': ln}}
                            for pid, pos, tid, fn, ln in (roster or ROSTER)]}


ROSTER = [(11, 'C', 8, 'Nick', 'Suzuki'), (12, 'L', 8, 'Cole', 'Caufield'), (13, 'R', 8, 'Juraj', 'Slafkovsky'), (14, 'D', 8, 'Lane', 'Hutson')]


def _getter(logs, pbps, calls=None):
    def get(url, timeout=None):
        if calls is not None:
            calls.append(url)
        if '/game-log/' in url:
            season, gt = url.rsplit('/', 2)[-2:]
            return Resp({'gameLog': logs.get((int(season), int(gt)), [])})
        if 'play-by-play' in url:
            return Resp(pbps[int(url.split('/')[-2])])
        raise AssertionError(url)
    return get


def _log(gid, date, opp):
    return {'gameId': gid, 'gameDate': date, 'teamAbbrev': 'CHI', 'opponentAbbrev': opp, 'shotsAgainst': 30, 'goalsAgainst': 3}


def _shots(*specs):
    """(shooter, goals, saves) -> flat list of REG shots on G."""
    return [(s, G, 1, 'REG') for s, g, _ in specs for _ in range(g)] + [(s, G, 0, 'REG') for s, _, sv in specs for _ in range(sv)]


def _rec(gid, who, s, t=None):
    return {'v': gp.SCHEMA, 'game_id': gid, 'state': 'OFF', 'g': {str(G): {'s': s, 't': t or {}}}, 'p': who}


def _shooter(sid, name, pos, team, shots, goals, games=1):
    return {'id': sid, 'name': name, 'pos': pos, 'team': team, 'shots': shots, 'goals': goals, 'games': games}


def _data(*shooters, teams=None):
    return {'goalie_id': G, 'detail_games': 20, 'games_listed': 22, 'window': '2025-26 to 2026-27',
            'shooters': {d['id']: d for d in shooters}, 'teams': teams or {}}


# ---- extract / schema ---------------------------------------------------------------------------------------------------
def test_extract_schema2_counts_per_shooter_and_club_with_name_pos_team():
    rec = gp.extract(_pbp(7, [(11, G, 1, 'REG'), (11, G, 0, 'REG'), (12, G, 0, 'OT'), (13, G, 1, 'SO'), (13, 999, 0, 'REG'), (99, G, 1, 'REG')]))
    assert rec['v'] == 2 and rec['state'] == 'OFF' and rec['game_id'] == 7
    assert rec['g'][str(G)]['s'] == {'11': [2, 1], '12': [1, 0]}               # shootout, empty net, unknown shooter excluded
    assert rec['g'][str(G)]['t'] == {'MTL': [3, 1]}
    assert rec['g']['999']['s'] == {'13': [1, 0]}
    assert rec['p']['11'] == ['Nick Suzuki', 'C', 'MTL'] and rec['p']['12'] == ['Cole Caufield', 'L', 'MTL'] and '99' not in rec['p']
    assert len(json.dumps(rec, separators=(',', ':'))) < 900                      # compact
    assert gp.split([rec], G)['C'] == {'shots': 2, 'goals': 1} and gp.split([rec], G)['L'] == {'shots': 1, 'goals': 0}


def test_cache_migration_legacy_refetched_then_kept_when_offline(tmp_path):
    root = tmp_path / 'gp'
    root.mkdir()
    legacy = {'game_id': 5, 'state': 'OFF', 'g': {str(G): {'C': [4, 1], 'D': [2, 0]}}}
    (root / 'gpos_5.json').write_text(json.dumps(legacy))
    # offline: the legacy file still gives the position split, flagged so the leaderboard skips it
    def down(url, timeout=None):
        raise ConnectionError('offline')
    rec, err = gp.game_counts(5, down, root)
    assert rec['legacy'] and rec['v'] == gp.SCHEMA and err.startswith('pbp 5')
    assert gp.split([rec], G)['C'] == {'shots': 4, 'goals': 1}
    assert gp.aggregate([rec], G) == {'shooters': {}, 'teams': {}, 'games': 0}
    assert json.loads((root / 'gpos_5.json').read_text()) == legacy             # not clobbered by the failed refetch
    # online: re-extracted to schema 2 and overwritten
    calls = []
    rec, err = gp.game_counts(5, _getter({}, {5: _pbp(5, [(11, G, 1, 'REG')])}, calls), root)
    assert err is None and rec['v'] == 2 and len(calls) == 1
    assert json.loads((root / 'gpos_5.json').read_text())['v'] == 2
    assert gp.game_counts(5, down, root) == (rec, None)                          # now served from disk, no network
    # a raw schema-1 record handed to split() directly still works
    assert gp.split([legacy], G)['D'] == {'shots': 2, 'goals': 0}


def test_cache_dir_and_size_cap_respected(tmp_path):
    assert gp.CACHE_DIR.name == 'goalie_pos_cache' and gp.CACHE_CAP_BYTES == 6 * 1024 * 1024
    root = tmp_path / 'gp'
    for i in range(6):
        gw._write(root / f'gpos_{i}.json', {'pad': 'x' * 400})
    assert h2h.prune(root, 1500) >= 3 and sum(p.stat().st_size for p in root.glob('*.json')) <= 1500


# ---- aggregation across clubs --------------------------------------------------------------------------------------------
def test_aggregate_counts_shooter_across_clubs_with_as_of_team_and_all_opponents():
    r1 = _rec(2025020001, {'11': ['Nick Suzuki', 'C', 'MTL']}, {'11': [6, 2]}, {'MTL': [6, 2]})
    r2 = _rec(2025020300, {'11': ['Nick Suzuki', 'C', 'BOS'], '21': ['Jim Boss', 'L', 'BOS']}, {'11': [5, 1], '21': [4, 0]}, {'BOS': [9, 1]})
    r3 = _rec(2026020010, {'11': ['Nick Suzuki', 'C', 'TOR']}, {'11': [3, 1]}, {'TOR': [3, 1]})      # latest game: traded to TOR
    agg = gp.aggregate([r3, r1, r2], G)                                                              # order must not matter
    s = agg['shooters'][11]
    assert (s['shots'], s['goals'], s['games'], s['team']) == (14, 4, 3, 'TOR')                    # MTL + BOS + TOR goals all count
    assert set(agg['teams']) == {'MTL', 'BOS', 'TOR'} and agg['games'] == 3 and agg['teams']['BOS'] == {'shots': 9, 'goals': 1, 'games': 1}
    assert agg['shooters'][21]['goals'] == 0


def test_load_covers_every_club_the_goalie_faced_in_window_with_no_extra_requests(tmp_path):
    logs = {(20242025, 2): [_log(2024020001, '2025-01-03', 'MTL')],                                   # outside the 2-season window
            (20252026, 2): [_log(2025020001, '2025-11-03', 'MTL'), _log(2025020300, '2025-12-03', 'BOS')],
            (20262027, 2): [_log(2026020010, '2026-10-10', 'TOR'), _log(2026020099, '2026-10-30', 'MTL')]}   # last one is after the slate day
    ros_bos = [(11, 'C', 6, 'Nick', 'Suzuki'), (21, 'L', 6, 'Jim', 'Boss')]
    ros_tor = [(11, 'C', 10, 'Nick', 'Suzuki')]
    pbps = {2025020001: _pbp(2025020001, _shots((11, 2, 4)) + [(12, G, 0, 'REG')], 8, 'MTL'),
            2025020300: _pbp(2025020300, _shots((11, 1, 4), (21, 0, 3)), 6, 'BOS', ros_bos),
            2026020010: _pbp(2026020010, _shots((11, 1, 2)), 10, 'TOR', ros_tor)}
    calls = []
    d = gp.load(G, '2026-10-24', 20262027, _getter(logs, pbps, calls), root=tmp_path / 'p', gweak_root=tmp_path / 'w')
    assert d['detail_games'] == 3 and d['games_listed'] == 3 and not d['errors'] and d['window'] == '2025-26 to 2026-27'
    pbp_calls = [u for u in calls if 'play-by-play' in u]
    assert len(pbp_calls) == 3 and len(set(pbp_calls)) == 3 and not any('2024020001' in u or '2026020099' in u for u in calls)
    assert all('/game-log/' in u or 'play-by-play' in u for u in calls)                         # nothing but the two feeds it already used
    s = d['shooters'][11]
    assert (s['goals'], s['shots'], s['games'], s['team']) == (4, 14, 3, 'TOR')
    assert {t: (v['goals'], v['shots']) for t, v in d['teams'].items()} == {'MTL': (2, 7), 'BOS': (1, 8), 'TOR': (1, 3)}
    assert d['split']['C'] == {'shots': 14, 'goals': 4}
    calls.clear()
    def down(url, timeout=None):
        raise ConnectionError('offline')
    again = gp.load(G, '2026-10-24', 20262027, down, root=tmp_path / 'p', gweak_root=tmp_path / 'w')
    assert again['shooters'] == d['shooters'] and again['teams'] == d['teams'] and not again['errors']


# ---- ranking + shrinkage -------------------------------------------------------------------------------------------------
def test_shrinkage_math_uses_goalie_weak_k_and_the_shooters_position_rate():
    adj, p0 = gp.shrink_player(3, 14, 'D')
    assert p0 == gp.league_rate('D') and adj == pytest.approx((3 + gw.K_PLAYER * gp.league_rate('D')) / (14 + gw.K_PLAYER))
    adj_c, p0_c = gp.shrink_player(3, 14, 'C')
    assert adj_c == pytest.approx((3 + 20 * gp.league_rate('C')) / 34) and p0_c > p0 and adj / p0 > adj_c / p0_c   # same line is a bigger outlier for a D (own-position baseline)
    assert gp.shrink_player(3, 14, '')[1] == gw.P0                                                   # unknown position -> league-wide rate
    assert gp.shrink_player(3, 14, 'C')[0] < 3 / 14                                                  # always pulled toward the league rate


def test_ranking_by_goals_ties_and_floor():
    data = _data(_shooter(1, 'Zed Alpha', 'C', 'MTL', 10, 3), _shooter(2, 'Amy Beta', 'L', 'BOS', 20, 3), _shooter(3, 'Bob Gamma', 'R', 'TOR', 10, 3),
                 _shooter(4, 'Cal Delta', 'D', 'MTL', 4, 2), _shooter(5, 'Dan Eps', 'C', 'MTL', 40, 5), _shooter(6, 'Eve Zero', 'C', 'MTL', 30, 0))
    by_goals = gp.leaderboard(data, 'goals')
    assert [r['id'] for r in by_goals] == [5, 3, 1, 2, 4]                  # 5 G first; 3-G tie: higher adj first (Bob R 10 SOG, Zed C 10 SOG, Amy L 20 SOG)
    assert [r['rank'] for r in by_goals] == [1, 2, 3, 4, 5] and 6 not in [r['id'] for r in by_goals]    # 0-goal shooters never listed
    by_rate = gp.leaderboard(data, 'rate')                                  # floor 10 SOG drops Cal (4 SOG, 2 G, would be #1 raw)
    assert 4 not in [r['id'] for r in by_rate] and by_rate[0]['adj'] >= by_rate[-1]['adj']
    raw_first = max(data['shooters'].values(), key=lambda d: d['goals'] / d['shots'])
    assert raw_first['id'] == 4
    assert gp.leaderboard(data, 'rate', min_shots=1)[0]['id'] == 3 and 4 in [r['id'] for r in gp.leaderboard(data, 'rate', min_shots=1)]   # floor off: Cal is back, shrunk below Bob
    assert len(gp.leaderboard(data, 'goals', top=2)) == 2
    # exact tie on goals AND shots and adj -> alphabetical, deterministic
    tie = _data(_shooter(1, 'Bb', 'C', 'MTL', 10, 2), _shooter(2, 'Aa', 'C', 'BOS', 10, 2))
    assert [r['name'] for r in gp.leaderboard(tie, 'goals')] == ['Aa', 'Bb'] == [r['name'] for r in gp.leaderboard(tie, 'rate')]
    assert gp.leaderboard(None) == [] and gp.leaderboard({'shooters': {}}) == []


def test_rate_ranking_shrinks_small_samples_below_bigger_ones():
    data = _data(_shooter(1, 'Small Sample', 'C', 'MTL', 10, 3), _shooter(2, 'Big Sample', 'C', 'MTL', 30, 8))     # 30% vs 26.7% raw
    rows = gp.leaderboard(data, 'rate')
    assert rows[0]['rate'] < rows[1]['rate'] + 0.04
    assert rows[0]['id'] == 2 and rows[0]['adj'] == pytest.approx((8 + 20 * gp.league_rate('C')) / 50)              # shrunk 26.7% beats shrunk 30%@10


def test_team_table_all_opponents_sv_and_ratio():
    data = _data(teams={'MTL': {'shots': 300, 'goals': 45, 'games': 10}, 'BOS': {'shots': 280, 'goals': 28, 'games': 10},
                        'TOR': {'shots': 60, 'goals': 10, 'games': 2}})
    rows = gp.team_table(data)
    own = 83 / 640
    assert [r['team'] for r in rows] == ['MTL', 'BOS', 'TOR'] and rows[0]['sv'] == pytest.approx(1 - 45 / 300)
    assert rows[0]['ratio'] == pytest.approx(((45 + gw.K_TEAM * own) / (300 + gw.K_TEAM)) / own)
    assert rows[2]['ratio'] < 10 / 60 / own and rows[2]['ratio'] > 1                     # small club sample is pulled toward his own rate
    assert gp.team_table({}) == [] and gp.team_table(_data(teams={'MTL': {'shots': 5, 'goals': 0, 'games': 1}})) == []
    assert len(gp.team_table(data, top=2)) == 2


# ---- UI ---------------------------------------------------------------------------------------------------------------
def test_card_shows_position_team_columns_and_toggle_modes():
    data = _data(_shooter(1, 'Cole Caufield', 'L', 'MTL', 20, 4), _shooter(2, 'Lane Hutson', 'D', 'MTL', 30, 3), _shooter(3, 'Nick Suzuki', 'C', 'TOR', 25, 3),
                 _shooter(4, 'Juraj Slafkovsky', 'R', 'MTL', 10, 2), teams={'MTL': {'shots': 400, 'goals': 50, 'games': 12}, 'TOR': {'shots': 90, 'goals': 9, 'games': 3}})
    html = gb.card({'name': 'Spencer Knight', 'id': G}, 'CHI', data, 'goals')
    for lab in ('>LW<', '>D<', '>C<', '>RW<'):
        assert f'class="gbp" role="cell" title=' in html and lab in html
    assert 'Left wing' in html and 'Defense' in html and 'Center' in html and 'Right wing' in html
    assert html.index('Cole Caufield') < html.index('Nick Suzuki') < html.index('Lane Hutson')     # 4 G, then the 3-G tie by adjusted rate (25 SOG beats 30 SOG)
    for col in ('Player', 'Pos', 'Team', 'G/SOG', 'Adjusted'):
        assert f'>{col}<' in html
    assert 'data-l="G"' in html and 'data-l="SOG"' in html and 'data-l="G/SOG"' in html and 'data-l="Adj"' in html          # phone labels
    assert '20.0%' in html and 'Clubs that score on him' in html and '>TOR<' in html and 'ranked by goals' in html
    rate = gb.card({'name': 'Spencer Knight', 'id': G}, 'CHI', data, 'rate')
    assert 'ranked by shrunk goals per shot' in rate
    # empty / no-data paths
    assert 'No play-by-play loaded' in gb.card({'name': 'X'}, 'CHI', None) and 'No play-by-play loaded' in gb.card(None, 'CHI', {'detail_games': 0})
    assert 'No shooter has scored' in gb.card({'name': 'X'}, 'CHI', _data(_shooter(1, 'A B', 'C', 'MTL', 9, 0)))
    assert 'and 10+ shots' in gb.card({'name': 'X'}, 'CHI', _data(_shooter(1, 'A B', 'C', 'MTL', 5, 1)), 'rate')
    assert '<script' not in html and gb.esc('<b>') == '&lt;b&gt;'
    assert '&lt;img' in gb.card({'name': '<img>'}, 'CHI', data)
    assert list(gb.MODES.values()) == ['goals', 'rate'] and list(gb.MODES) == ['By goals', 'By goals per shot']


def test_caption_states_window_shrinkage_and_exclusions():
    c = gb.caption([_data()], 'goals')
    assert '2025-26 to 2026-27' in c and 'every club he faced' in c and 'empty-net goals and shootouts excluded' in c
    assert f'(goals + {gw.K_PLAYER} × league rate) / (SOG + {gw.K_PLAYER})' in c and 'C 12.0%' in c and 'D 5.9%' in c and 'not in the model' in c
    assert '10+ SOG' in gb.caption([_data()], 'rate') and 'Ranked by goals' in c
    assert 'this and last season' in gb.caption([None], 'goals')


def test_responsive_css_phone_tablet_desktop():
    css = (HERE / 'assets' / 'goalie_board.css').read_text()
    body = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    assert not re.search(r'<[/\w!]', css) and body.count('{') == body.count('}') and len(css.encode()) < 20_000      # sanitizer-safe
    assert '@container (min-width: 480px)' in body and 'container-type:inline-size' in body                        # card-width driven (desktop/tablet wide, phone narrow)
    assert '@media (max-width:420px)' in body
    for sel in re.findall(r'(?m)^([^@\s}][^{]*)\{', body):                                                           # every rule is scoped to the board
        assert all(p.strip().startswith('.v55 .gb') for p in sel.split(',')), sel
    assert 'content:attr(data-l)' in body and '.gbr.gbh{display:none}' in body                                      # narrow: labelled stats, no header row
    assert not re.search(r'font:[^;]*\b(?:[0-9]|1[0-2])px', body)                                                    # never below 13px
    assert 'overflow-wrap:anywhere' in body and 'minmax(0,1fr)' in body                                              # long names wrap, never overlap
    assert body.count('max(13px') >= 8
    page = v5.design_css('dark')
    assert page.index('V6.9 Matchup \'Who scores most on him\'') > page.index('V6.9 Matchup targets (Home)') and page.count('V6.9 Matchup \'Who scores most on him\'') == 1
    assert v5.design_css('light').count('.v55 .gbgrid') >= 1


def test_layout_contract_wide_row_fits_and_narrow_two_line():
    html = gb.card({'name': 'Spencer Knight', 'id': G}, 'CHI', _data(_shooter(1, 'Valeri Nichushkin-Hartmanwitz', 'R', 'COL', 21, 5)), 'goals')
    row = html[html.index('class="gbr" role="row"'):]
    kids = re.findall(r'class="(gb[a-z]+)', row.split('</div>')[0])
    assert kids[:4] == ['gbr', 'gbk', 'gbn', 'gbp'] and kids.count('gbs') == 4                                      # 8 cells: rank name pos team + 4 stats
    css = (HERE / 'assets' / 'goalie_board.css').read_text()
    wide = re.search(r'@container \(min-width: 480px\)\{.*?\.v55 \.gbr\{grid-template-columns:([^;]+);', css, flags=re.S).group(1)
    assert wide.count('minmax(0,1fr)') == 1 and len(wide.split()) == 8                                              # exactly one flexible (name) column of 8
    fixed = sum(int(x[:-2]) for x in wide.split() if x.endswith('px'))
    assert fixed + 7 * 8 + 90 <= 480                                                                                  # fixed cols + gaps + a usable name fit the breakpoint


# ---- blind-spot fix ---------------------------------------------------------------------------------------------------------
def _blind_spot_data(tmp_path):
    """Shooter 11 beat the goalie 3 G / 7 SOG as a MTL player, then was traded to BOS and went 1 G / 5 SOG against him there."""
    logs = {(20252026, 2): [_log(2025020001, '2025-11-03', 'MTL'), _log(2025020300, '2025-12-03', 'BOS')]}
    ros_bos = [(11, 'C', 6, 'Nick', 'Suzuki')]
    pbps = {2025020001: _pbp(2025020001, _shots((11, 3, 4)), 8, 'MTL'), 2025020300: _pbp(2025020300, _shots((11, 1, 4)), 6, 'BOS', ros_bos)}
    return _getter(logs, pbps), tmp_path


def test_blind_spot_player_history_follows_the_skater_across_clubs(tmp_path, monkeypatch):
    monkeypatch.setattr(gw, 'CACHE_DIR', tmp_path / 'gw')
    monkeypatch.setattr(gp, 'CACHE_DIR', tmp_path / 'gp')
    get, _ = _blind_spot_data(tmp_path)
    data = gw.load(G, 'BOS', '2026-10-23', 20262027, get)                                      # slate: he now plays for BOS
    assert data['shooters'][11] == {'sog': 12, 'goals': 4, 'games': 2}                          # includes the 3 G with MTL
    # what the OLD logic fed the marker: only games vs his current club (BOS)
    old_input = {'sog': 5, 'goals': 1, 'games': 1}
    knight = {'id': G, 'name': 'Spencer Knight', 'status': 'probable'}
    assert gw.player_marker(old_input, knight) is None                                          # blind spot: no marker
    rows, n = gw.annotate([{'player_id': '11'}], data, knight)
    assert n == 1 and rows[0]['goalie_weak']['goals'] == 4 and rows[0]['goalie_weak']['sog'] == 12   # fixed: marker fires
    assert rows[0]['goalie_weak']['ratio'] == pytest.approx((4 + gw.K_PLAYER * gw.P0) / (12 + gw.K_PLAYER) / gw.P0, abs=0.01)
    assert gw.MIN_SOG == 6 and gw.MIN_GOALS == 2 and gw.PLAYER_RATIO == 1.30 and gw.K_PLAYER == 20          # thresholds unchanged
    assert gw.K_TEAM == 400 and gw.MIN_SA == 150 and gw.TEAM_RATIO == 1.10
    tag = gw.row_tag(rows[0]['goalie_weak'])
    assert 'whichever team the skater played for' in tag and '4 G / 12 SOG' in tag and '2025-26 to 2026-27' in tag


def test_blind_spot_team_marker_uses_per_club_pbp_counts_and_shares_one_load():
    pos = _data(_shooter(1, 'A B', 'C', 'MTL', 700, 80), teams={'MTL': {'shots': 600, 'goals': 75, 'games': 20}, 'BOS': {'shots': 3000, 'goals': 270, 'games': 100}})
    pos['goalie_id'] = G
    def never(url, timeout=None):
        raise AssertionError('pos_data given: no request may be made')
    d = gw.load(G, 'MTL', '2026-10-23', 20262027, never, pos_data=pos)
    assert d['basis'] == 'pbp' and d['split'] == {'sa': 600, 'ga': 75, 'gp': 20, 'sa_all': 3600, 'ga_all': 345, 'gp_all': 20}
    m = gw.team_marker(d['split'], {'id': G, 'name': 'Spencer Knight', 'status': 'probable'}, 'MTL', d['window'])
    assert m and m['sa'] == 600 and m['ga'] == 75 and m['window'] == '2025-26 to 2026-27' and m['ratio'] >= gw.TEAM_RATIO
    assert 'in 2025-26 to 2026-27' in gw.team_chip(m) and 'NHL play-by-play' in gw.team_chip(m)
    assert gw.team_marker(gw.load(G, 'BOS', '2026-10-23', 20262027, never, pos_data=pos)['split'], {'id': G, 'name': 'K'}, 'BOS') is None   # 0.09 = his own rate
    assert not hasattr(gw, 'shooter_counts')                                                                                              # old current-club-only helper removed


def test_pos_chip_and_leaderboard_share_the_same_loaded_data():
    data = _data(_shooter(1, 'A B', 'C', 'MTL', 300, 40))
    data['split'] = {p: {'shots': 0, 'goals': 0} for p in gp.POS}
    assert gp.shooter_h2h(data) == {1: {'sog': 300, 'goals': 40, 'games': 1}}
    assert gp.pairs_for(data) == {(1, G): {'sog': 300, 'goals': 40, 'games': 1}} and gp.pairs_for({'shooters': {}}) == {}


def test_matchup_threat_numbers_switch_to_all_club_pairs_and_other_goalies_keep_meetings():
    meetings = {'pairs': {(11, G): {'sog': 5, 'goals': 1, 'games': 1}, (11, 777): {'sog': 9, 'goals': 3, 'games': 2}}, 'games': 3}
    data = _data(_shooter(11, 'Nick Suzuki', 'C', 'BOS', 12, 4, games=2))
    merged = gb.merge_pairs(meetings, [data, None, {'goalie_id': 5, 'detail_games': 0}])
    assert merged['pairs'][(11, G)] == {'sog': 12, 'goals': 4, 'games': 2} and merged['pairs'][(11, 777)]['goals'] == 3 and merged['all_clubs'] == 1
    assert meetings['pairs'][(11, G)]['goals'] == 1                                                  # input untouched
    threats = h2h.goalie_threats(merged['pairs'], G, [{'pid': 11, 'name': 'Nick Suzuki'}])
    assert threats[0]['h2h'] == {'sog': 12, 'goals': 4, 'games': 2}
    assert gb.merge_pairs(None, [])['pairs'] == {} and gb.merge_pairs(meetings, [None])['pairs'] == meetings['pairs']
    assert gb.coverage_label('since 2024-25 · 3 meetings scanned', [data, data]) == 'vs all clubs · 2025-26 to 2026-27'
    assert 'since 2024-25' in gb.coverage_label('since 2024-25 · 3 meetings scanned', [data, None]) and gb.coverage_label('x', [None]) == 'x'


# ---- wiring -------------------------------------------------------------------------------------------------------------
def test_matchup_tab_wiring_and_flag():
    src = (HERE / 'tabs' / 'matchup.py').read_text(encoding='utf-8')
    assert 'gboard.card(' in src and 'gboard.merge_pairs(' in src and 'np_flags.show_goalie_board(st.secrets)' in src
    assert "st.radio('Rank by',list(gboard.MODES)" in src and "'Who scores most on him'" in src and 'v59_goalie_pos_cached(' in src
    app = (HERE / 'app.py').read_text(encoding='utf-8')
    assert 'import goalie_board_v69 as gboard' in app and 'pos_data=v59_goalie_pos_cached(goalie_id, day, season)' in app
    assert flags.show_goalie_board(environ={}) is True and flags.show_goalie_board(environ={'FEATURE_GOALIE_BOARD': '0'}) is False
    assert flags.show_goalie_board(secrets={'FEATURE_GOALIE_BOARD': 'false'}, environ={}) is False


def test_legend_names_the_window_and_all_clubs():
    st = {'season': '20262027', 'featured': {'away': 'MTL', 'home': 'CHI'}, 'targets': {'MTL': [{'goalie_weak': {'kind': 'player'}}], 'CHI': []}, 'goalies': {}}
    html = gw.legend(st)
    assert '2025-26 to 2026-27' in html and 'whichever club he played for' in html and 'not in the model' in html
    assert gw.legend({'featured': {}, 'targets': {}, 'goalies': {}}) == ''
