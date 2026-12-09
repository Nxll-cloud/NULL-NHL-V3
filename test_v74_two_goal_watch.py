"""V7.4 Two-Goal Watch (twogoal_v74): normalization, weights, missing data, ranking, H2H multi-goal count from fixture
play-by-play, streak, rendering at narrow / wide widths, feature flag. Fixtures only, no network."""
import re
from pathlib import Path

import pytest

import feature_flags_v58 as flags
import goalie_pos_v59 as gp
import twogoal_v74 as tg
import v55_ui as v5

HERE = Path(__file__).resolve().parent
G = 8478048   # tonight's goalie


class Resp:
    def __init__(self, payload, status=200):
        self.payload, self.status = payload, status

    def raise_for_status(self):
        if self.status >= 400:
            raise RuntimeError(self.status)

    def json(self):
        return self.payload


def glog(goals_shots, start='2026-10-10'):
    from datetime import date, timedelta
    d0 = date.fromisoformat(start)
    return [{'game_id': 2026020000 + i, 'date': (d0 + timedelta(days=2 * i)).isoformat(), 'goals': g, 'shots': s}
            for i, (g, s) in enumerate(goals_shots)]


def row(pid, name, team, opp, pos='C', l10=3.0):
    return {'Player ID': pid, 'Player': name, 'Team': team, 'Opponent': opp, 'Position': pos, 'Shots/G L10': l10}


def ctx_with(skaters, starters=None, goalies=None):
    import situational_v58 as sit
    return sit.context(skaters=skaters, starters=starters or {}, goalies=goalies or [])


# ---- normalization + weights ----------------------------------------------------------------------------------------------
def test_weights_documented_defaults_sum_to_one_and_volume_pp_weigh_most():
    w = tg.WEIGHTS
    assert set(w) == set(tg.SIGNALS) and abs(sum(w.values()) - 1.0) < 1e-9
    assert min(w['volume'], w['pp']) > max(w['multi'], w['streak'], w['h2h'])
    assert w['h2h'] <= w['multi'] and w['streak'] <= w['multi']


def test_volume_saturates_at_five_sog_and_floors_at_one():
    hi = tg.log_stats(glog([(0, 6)] * 30))
    lo = tg.log_stats(glog([(0, 1)] * 30))
    assert tg.volume_signal(hi)['score'] == 1.0 and tg.volume_signal(hi)['label'] == '5.7 SOG/g'
    assert tg.volume_signal(lo)['score'] < 0.05 and tg.volume_signal(tg.log_stats(glog([(0, 0)] * 30)))['score'] == 0.0
    mid = tg.log_stats(glog([(0, 3)] * 30))
    assert 0.45 < tg.volume_signal(mid)['score'] < 0.55


def test_volume_small_sample_is_shrunk_toward_prior():
    two_games = tg.log_stats(glog([(1, 8), (0, 8)]))
    v = tg.volume_signal(two_games)
    # L10 = 8.0, season shrunk = (16 + 5 x 2) / (2 + 5) = 3.71 -> blend 5.86 (vs 8.0 raw)
    assert v['value'] == pytest.approx(0.5 * 8 + 0.5 * 26 / 7, abs=0.01)


def test_volume_falls_back_to_rankings_and_stats_api():
    v = tg.volume_signal(None, {'Shots/G L10': 4.2}, {'gp': 20, 'shots': 80})
    assert v['value'] == pytest.approx(0.5 * 4.2 + 0.5 * 90 / 25, abs=0.01) and not v['missing']


def test_pp_signal_pp1_and_caps():
    rows = [row(i, f'P{i}', 'NSH', 'COL') for i in range(1, 8)]
    sk = {i: {'gp': 20, 'pp_toi_min': 20 * (4.0 - 0.5 * i)} for i in range(1, 8)}   # 3:30, 3:00, 2:30 ... 0:30
    roles = tg.pp_roles(rows, sk)
    top = tg.pp_signal(roles[1])
    assert top['label'] == 'PP1 3:30' and top['score'] == 1.0
    assert tg.pp_signal(roles[6])['value']['unit'] == 'PP2'          # rank 6 -> not PP1
    assert tg.pp_signal(roles[7])['label'].startswith('no PP')
    assert tg.pp_signal(roles[5])['score'] == pytest.approx(0.8 * 1.5 / 3 + 0.2)


def test_multi_signal_shrinks_and_counts():
    s = tg.log_stats(glog([(2, 5), (3, 6)] + [(0, 3)] * 18))
    m = tg.multi_signal(s)
    assert m['label'] == '2× 2-goal games' and m['value'] == {'multi': 2, 'gp': 20}
    assert m['score'] == pytest.approx(((2 + 20 * 0.03) / 40) / 0.15)
    one = tg.multi_signal(tg.log_stats(glog([(2, 4)])))
    assert one['score'] < 0.55 and one['label'] == '1× 2-goal game'     # one game is not elite


def test_streak_goals_in_last_three_games():
    s = tg.log_stats(glog([(3, 6), (0, 2), (1, 4), (0, 3), (2, 5)]))   # last 3 = 1, 0, 2
    st_ = tg.streak_signal(s)
    assert st_['value'] == {'goals': 3, 'games': 3} and st_['label'] == '3G last 3' and st_['score'] == 1.0
    assert tg.streak_signal(tg.log_stats(glog([(0, 1)] * 5)))['score'] == 0.0
    assert tg.streak_signal(tg.log_stats(glog([(1, 2)])))['label'] == '1G last 1'


def test_parse_game_log_excludes_slate_day_and_later_and_dupes():
    payload = {'gameLog': [{'gameId': 3, 'gameDate': '2026-12-07', 'goals': 2, 'shots': 5},
                           {'gameId': 2, 'gameDate': '2026-12-05', 'goals': 1, 'shots': 4},
                           {'gameId': 2, 'gameDate': '2026-12-05', 'goals': 1, 'shots': 4},
                           {'gameId': 1, 'gameDate': '2026-12-03', 'goals': 0, 'shots': 2}, {'bad': 1}]}
    got = tg.parse_game_log(payload, '2026-12-07')
    assert [g['game_id'] for g in got] == [1, 2]


def test_game_logs_disk_cache_one_fetch_per_player_day(tmp_path):
    calls = []

    def getter(url, timeout=None):
        calls.append(url)
        if '/999/' in url:
            return Resp({}, 500)
        return Resp({'gameLog': [{'gameId': 1, 'gameDate': '2026-12-01', 'goals': 2, 'shots': 6}]})
    out, errs = tg.game_logs([11, 12, 999], '20262027', '2026-12-07', getter, root=tmp_path)
    assert set(out) == {11, 12} and len(errs) == 1 and '999' in errs[0]
    out2, _ = tg.game_logs([11, 12], '20262027', '2026-12-07', getter, root=tmp_path)
    assert out2 == out and len(calls) == 3     # second call served from disk
    assert all('game-log/20262027/2' in u for u in calls)


# ---- H2H ----------------------------------------------------------------------------------------------------------------------
def _pbp(game_id, plays):
    return {'id': game_id, 'gameState': 'OFF', 'awayTeam': {'id': 1, 'abbrev': 'COL'}, 'homeTeam': {'id': 2, 'abbrev': 'NSH'},
            'rosterSpots': [{'playerId': 21, 'teamId': 1, 'positionCode': 'C', 'firstName': {'default': 'Nathan'},
                             'lastName': {'default': 'MacKinnon'}},
                            {'playerId': 22, 'teamId': 1, 'positionCode': 'R', 'firstName': {'default': 'Mikko'},
                             'lastName': {'default': 'Rantanen'}}],
            'plays': plays}


def _shot(sid, goal=False, goalie=G, so=False):
    d = {'goalieInNetId': goalie, 'eventOwnerTeamId': 1}
    d['scoringPlayerId' if goal else 'shootingPlayerId'] = sid
    return {'typeDescKey': 'goal' if goal else 'shot-on-goal', 'details': d,
            'periodDescriptor': {'periodType': 'SO' if so else 'REG'}}


def test_h2h_multi_goal_games_counted_per_game_from_fixture_pbp():
    g1 = gp.extract(_pbp(2025020001, [_shot(21, True), _shot(21, True), _shot(21), _shot(22, True)]))   # 21: 2G (multi)
    g2 = gp.extract(_pbp(2025020500, [_shot(21, True), _shot(21), _shot(22, True), _shot(22, True, so=True)]))  # SO excluded
    g3 = gp.extract(_pbp(2026020100, [_shot(21, True), _shot(21, True), _shot(21, True), _shot(22),
                                      _shot(22, True, goalie=None)]))            # 21: hat trick; empty-net goal excluded
    agg = gp.aggregate([g1, g2, g3], G)
    mac, ran = agg['shooters'][21], agg['shooters'][22]
    assert (mac['goals'], mac['shots'], mac['games'], mac['multi']) == (6, 8, 3, 2)
    assert (ran['goals'], ran['multi']) == (2, 0)
    sig = tg.h2h_signal(mac, 'Juuse Saros', 'C')
    assert sig['label'] == '6G on Saros · 2 multi (8 SOG)' and sig['score'] > 0.8 and not sig['missing']


def test_h2h_needs_minimum_sog_and_missing_is_neutral():
    small = tg.h2h_signal({'shots': 3, 'goals': 2, 'multi': 1}, 'Juuse Saros', 'C')
    assert small['score'] == tg.NEUTRAL and not small['missing'] and '2G on Saros · 1 multi' in small['label']
    none = tg.h2h_signal(None, 'Juuse Saros')
    assert none['missing'] and none['score'] == tg.NEUTRAL
    cold = tg.h2h_signal({'shots': 25, 'goals': 0, 'multi': 0}, 'Juuse Saros', 'C')
    assert cold['score'] < tg.NEUTRAL


# ---- combine / missing / ranking -----------------------------------------------------------------------------------------------
def test_combine_missing_counts_as_neutral_not_zero():
    full = {k: {'score': 1.0} for k in tg.SIGNALS}
    assert tg.combine(full) == 100.0
    missing = {k: tg._sig(0, None, 'n/a', missing=True) for k in tg.SIGNALS}
    assert tg.combine(missing) == 50.0
    assert tg.combine({}) == 50.0
    assert tg.combine(full, {'volume': 2, 'pp': 0, 'multi': 0, 'streak': 0, 'h2h': 0}) == 100.0   # renormalized


def _slate():
    rows = [row(1, 'Volume Star', 'COL', 'NSH', l10=5.5), row(2, 'Depth Guy', 'COL', 'NSH', l10=1.2),
            row(3, 'No Data', 'NSH', 'COL', l10=None), row(4, 'Hot Hand', 'NSH', 'COL', l10=3.5),
            {'Player ID': 5, 'Player': 'A Goalie', 'Team': 'NSH', 'Opponent': 'COL', 'Position': 'G'}]
    sk = {1: {'gp': 25, 'shots': 130, 'pp_toi_min': 25 * 3.2}, 2: {'gp': 25, 'shots': 30, 'pp_toi_min': 0.0},
          4: {'gp': 25, 'shots': 85, 'pp_toi_min': 25 * 2.0}}
    starters = {('COL', 'NSH'): {'NSH': {'team': 'NSH', 'goalie': 'Juuse Saros', 'goalie_id': G, 'status': 'probable'},
                                 'COL': {'team': 'COL', 'goalie': 'M. Blackwood', 'goalie_id': None, 'status': 'unknown'}}}
    logs = {1: glog([(2, 6), (0, 5), (2, 7), (1, 5)] + [(0, 5)] * 16), 2: glog([(0, 1)] * 20),
            4: glog([(0, 3)] * 17 + [(1, 4), (2, 5), (1, 4)])}
    return rows, ctx_with(sk, starters, [{'Team': 'NSH', 'Goalie': 'Juuse Saros', 'Player ID': str(G), 'SA': 500, 'Saves': 450}]), logs


def test_build_ranks_by_combined_score_flags_missing_and_skips_goalies():
    rows, ctx, logs = _slate()
    seen = []

    def loader(gid):
        seen.append(gid)
        return {'goalie_id': gid, 'detail_games': 3, 'shooters': {1: {'shots': 12, 'goals': 4, 'multi': 1}}}
    out = tg.build(rows, ctx, logs, loader)
    names = [c['name'] for c in out]
    assert names[0] == 'Volume Star' and 'A Goalie' not in names and names[-1] == 'Depth Guy'
    assert [c['rank'] for c in out] == list(range(1, len(out) + 1))
    assert all(out[i]['score'] >= out[i + 1]['score'] for i in range(len(out) - 1))
    star = out[0]
    assert star['signals']['h2h']['label'] == '4G on Saros · 1 multi (12 SOG)' and star['goalie']['id'] == G
    assert star['signals']['pp']['label'] == 'PP1 3:12' and star['missing'] == []
    assert 'No Data' not in names                # no shot data at all -> not listed (never rides on neutral values)
    hot = next(c for c in out if c['name'] == 'Hot Hand')
    assert hot['signals']['streak']['label'] == '4G last 3' and 'h2h' in hot['missing']   # COL starter unknown
    assert seen == [G]                          # one load per goalie, only listed starters


def test_build_caps_goalie_loads_and_survives_loader_errors(monkeypatch):
    rows, ctx, logs = _slate()
    monkeypatch.setattr(tg, 'MAX_H2H_GOALIES', 0)
    out = tg.build(rows, ctx, logs, lambda gid: 1 / 0)
    assert out and all('h2h' in c['missing'] for c in out)
    monkeypatch.setattr(tg, 'MAX_H2H_GOALIES', 6)
    out = tg.build(rows, ctx, logs, lambda gid: 1 / 0)
    assert out and all(c['signals']['h2h']['missing'] for c in out)
    assert tg.build([], None, None) == [] and tg.build([{'bad': 1}], {}, {}) == []


def test_missing_signals_are_neutral_and_flagged_in_build():
    rows, ctx, logs = _slate()
    del logs[4]                                   # Hot Hand: no game log -> multi + streak neutral, flagged
    hot = next(c for c in tg.build(rows, ctx, logs, None) if c['name'] == 'Hot Hand')
    assert {'multi', 'streak', 'h2h'} <= set(hot['missing'])
    assert hot['signals']['multi']['score'] == hot['signals']['streak']['score'] == tg.NEUTRAL


def test_pool_ids_restrict_ranking_to_the_game_log_pool():
    rows, ctx, logs = _slate()
    out = tg.build(rows, ctx, logs, None, pool_ids=(4, '2'))
    assert sorted(c['pid'] for c in out) == [2, 4]


def test_fetch_skaters_pages_past_the_100_row_cap_and_merges_over_context():
    seen = []

    def getter(url, params=None):
        seen.append((url.rsplit('/', 1)[-1], params['start'], params['limit'], params['sort']))
        n, start = 230, params['start']
        ids = range(start + 1, min(n, start + params['limit']) + 1)
        if url.endswith('summary'):
            return {'total': n, 'data': [{'playerId': i, 'gamesPlayed': 20, 'goals': 5, 'shots': 60} for i in ids]}
        return {'total': n, 'data': [{'playerId': i, 'ppGoals': 1, 'ppShots': 9, 'ppTimeOnIce': 20 * 150, 'gamesPlayed': 20} for i in ids]}
    sk, errs = tg.fetch_skaters('2026-12-07', '20262027', getter)
    assert errs == [] and len(sk) == 230 and sk[230]['pp_toi_min'] == 50.0 and sk[1]['shots'] == 60
    assert [s[1] for s in seen if s[0] == 'summary'] == [0, 100, 200] and all(s[2] == 100 and s[3] == 'playerId' for s in seen)
    ctx = tg.with_skaters({'skaters': {1: {'gp': 3, 'ev_toi_pg': 900.0}}, 'starters': {'x': 1}}, sk)
    assert ctx['skaters'][1]['gp'] == 20 and ctx['skaters'][1]['ev_toi_pg'] == 900.0 and ctx['starters'] == {'x': 1}
    bad, errs = tg.fetch_skaters('2026-12-07', '20262027', lambda u, p=None: 1 / 0)
    assert bad == {} and len(errs) == 2


def test_pool_picks_best_prescored_skaters():
    rows, ctx, _ = _slate()
    p = tg.pool(rows, ctx, n=2)
    assert p[0] == 1 and 5 not in p and len(p) == 2


# ---- render -----------------------------------------------------------------------------------------------------------------
def _html():
    rows, ctx, logs = _slate()
    return tg.section_html(tg.build(rows, ctx, logs, lambda gid: {'detail_games': 1, 'shooters': {}}))


def test_section_html_rows_chips_caption_and_sanitizer_safe():
    h = _html()
    assert 'Two-Goal Watch' in h and 'not a calibrated probability' in h
    assert h.count('class="tgr"') == 3 and h.count('<li class="tgc') == 15
    assert '5.' in h and 'SOG/g' in h and 'PP1 3:12' in h and '2-goal game' in h and 'last 3' in h and 'on Saros' in h
    assert 'missing:' in h and '(neutral)' in h and 'Saros (Probable)' in h
    css = re.search(r'<style>(.*?)</style>', h, re.S).group(1)
    v5.check_sanitizer_safe('twogoal', css)
    assert 'No skaters' in tg.section_html([]) and 'class="tgr"' not in tg.section_html([])


def test_css_responsive_narrow_and_wide_min_font_no_overflow():
    css = (HERE / 'assets' / 'twogoal.css').read_text()
    sizes = [float(x) for x in re.findall(r'font-size:(\d+(?:\.\d+)?)px', css)]
    assert sizes and min(sizes) >= 13
    assert 'container-type:inline-size' in css and '@container (max-width:520px)' in css and '@media (max-width:480px)' in css
    assert 'flex-wrap:wrap' in css and 'overflow-wrap:anywhere' in css and 'minmax(min(100%,420px),1fr)' in css
    assert 'min-width:0' in css and 'overflow:hidden' in css
    for tok in ('--v5-ink', '--v5-mut', '--v5-line', '--v5-glass', '--v5-neon'):
        assert f'var({tok}' in css                       # theme contrast tokens, light / dark / contrast all follow
    narrow = re.search(r'@container \(max-width:520px\)\{(.*?)\n\}', css, re.S).group(1)
    assert 'repeat(2,minmax(0,1fr))' in narrow       # chips stack 2-up on phones / narrow tablet columns
    assert 'minmax(0,1fr)' in re.search(r'@container \(max-width:340px\)\{(.*?)\n\}', css, re.S).group(1)


def test_tab_wires_section_behind_flag():
    src = (HERE / 'tabs' / 'predmodels.py').read_text()
    assert 'np_flags.show_two_goal_watch(st.secrets)' in src and 'tgw.section_html' in src and 'tgw.build' in src
    assert src.index('show_two_goal_watch') > src.index('pmv.compact_picks_html(')


# ---- flag ----------------------------------------------------------------------------------------------------------------------
def test_feature_flag_default_on_and_switchable():
    assert flags.SHOW_TWO_GOAL_WATCH is True and flags.show_two_goal_watch(None, {}) is True
    assert flags.show_two_goal_watch({'FEATURE_TWO_GOAL_WATCH': 'false'}, {}) is False
    assert flags.show_two_goal_watch({'FEATURE_TWO_GOAL_WATCH': 'false'}, {'FEATURE_TWO_GOAL_WATCH': '1'}) is True
