"""V8.5 Numbers: Last 5 SOG strip + Effort Meter. Offline, fixture-only."""
import re
from pathlib import Path

import pytest

import numbers_v58_ui as ui
import recent_sog as rs
import team_names

HERE = Path(__file__).resolve().parent


def G(*shots, goals=None, road=()):
    goals = goals or [0] * len(shots)
    return [{'date': f'2026-12-{i + 1:02d}', 'opp': 'BOS', 'home_road': 'R' if i in road else 'H',
             'shots': s, 'goals': g} for i, (s, g) in enumerate(zip(shots, goals))]


# ------------------------------------------------------------------ meter states
def test_heating_up_stutzle_real_numbers():
    m = rs.compute_effort_meter(G(3, 2, 3, 4, 3), 82 / 37)
    assert m['tier'] == 'heat' and m['label'] == 'Heating Up'
    assert m['l5_avg'] == pytest.approx(3.0)
    assert m['pct'] == pytest.approx(0.3537, abs=1e-3)


def test_steady():
    m = rs.compute_effort_meter(G(1, 0, 2, 1, 3), 1.5)
    assert m['tier'] == 'steady' and m['label'] == 'Steady'


def test_cooling_off():
    m = rs.compute_effort_meter(G(1, 2, 0, 1, 1), 2.0)
    assert m['tier'] == 'cool' and m['label'] == 'Cooling Off'


def test_no_trend_fallback_states():
    assert rs.compute_effort_meter(None, 2.0)['tier'] == 'none'
    assert rs.compute_effort_meter([], 2.0)['tier'] == 'none'
    assert rs.compute_effort_meter(G(5, 5), 2.0)['tier'] == 'none'            # < 3 games
    assert rs.compute_effort_meter(G(5, 5, 5), 0.49)['tier'] == 'none'        # season < 0.5
    assert rs.compute_effort_meter(G(5, 5, 5), None)['tier'] == 'none'
    assert rs.compute_effort_meter(G(5, 5, 5), float('nan'))['tier'] == 'none'
    assert rs.compute_effort_meter(G(1, 1, 1), 0.5)['tier'] != 'none'         # exactly 0.5 is valid


def test_threshold_boundaries():
    # exactly +20% but delta < 0.4 -> Steady (season 1.0, L5 1.2)
    assert rs.compute_effort_meter(G(1.2, 1.2, 1.2), 1.0)['tier'] == 'steady'
    # exactly -20% but delta < 0.4 -> Steady (season 1.0, L5 0.8)
    assert rs.compute_effort_meter(G(0.8, 0.8, 0.8), 1.0)['tier'] == 'steady'
    # +20% and +0.4 exactly -> Heating Up (season 2.0, L5 2.4)
    assert rs.compute_effort_meter(G(2.4, 2.4, 2.4), 2.0)['tier'] == 'heat'
    # -20% and -0.4 exactly -> Cooling Off (season 2.0, L5 1.6)
    assert rs.compute_effort_meter(G(1.6, 1.6, 1.6), 2.0)['tier'] == 'cool'
    # big % but small absolute change -> Steady (season 0.6, L5 0.9 = +50% but +0.3)
    assert rs.compute_effort_meter(G(0.9, 0.9, 0.9), 0.6)['tier'] == 'steady'


def test_gauge_fill_and_tick():
    assert rs.gauge_fill(0.5) == 10.0
    assert rs.gauge_fill(0.1) == 10.0          # clamped low
    assert rs.gauge_fill(1.0) == pytest.approx(55.0)
    assert rs.gauge_fill(1.5) == 100.0
    assert rs.gauge_fill(3.0) == 100.0         # clamped high
    assert rs.TICK_PCT == 55.0
    html = rs.meter_html(G(3, 2, 3, 4, 3), 82 / 37)
    assert 'class="em-tick" style="left:55%"' in html
    assert rs.compute_effort_meter(G(1, 2, 0, 1, 1), 2.0)['fill'] == 10.0


# ------------------------------------------------------------------ strip rendering
def test_strip_markers_and_order():
    games = [{'date': '2026-12-08', 'opp': 'ANA', 'home_road': 'H', 'shots': 3, 'goals': 1},
             {'date': '2026-12-10', 'opp': 'VGK', 'home_road': 'R', 'shots': 2, 'goals': 0},
             {'date': '2026-12-12', 'opp': 'EDM', 'home_road': 'R', 'shots': 0, 'goals': 0}]
    h = rs.strip_html(games)
    assert 'Last 3 SOG <i>(oldest → newest)</i>' in h
    assert h.index('ANA') < h.index('VGK') < h.index('EDM')
    assert h.count('class="rd"') == 2 and '>@</em><small>VGK' in h and '>@</em><small>ANA' not in h
    assert h.count('⚽') == 1 and 'class="sg scored"' in h
    assert 'avg <b>1.7</b>' in h


def test_strip_unavailable_and_meter_attrs():
    for empty in (None, []):
        h = rs.row_html(empty, 2.0)
        assert 'recent shots unavailable' in h and 'No trend' in h and 'em-none' in h
        assert 'data-sog=""' in h
    h = rs.row_html(G(3, 2, 3, 4, 3), 82 / 37)
    assert 'data-sog="3,2,3,4,3"' in h and 'data-season-sog="2.22"' in h
    assert 'Heating Up' in h and '+35% vs season' in h
    assert 'Last 5 SOG <i>(oldest → newest)</i>' in h and 'avg <b>3.0</b>' in h


def test_strip_escapes_opponent():
    h = rs.strip_html([{'date': '2026-12-01', 'opp': '<b>x', 'home_road': 'H', 'shots': 1, 'goals': 0}])
    assert '<b>x' not in h and '&lt;b&gt;x' in h


# ------------------------------------------------------------------ data: filtering, normalization, cache, errors
def RAW(date, opp='BOS', hr='H', shots=2, goals=0):
    return {'gameDate': date, 'opponentAbbrev': opp, 'homeRoadFlag': hr, 'shots': shots, 'goals': goals}


def test_strict_before_slate_and_last_five_oldest_first():
    log = [RAW(f'2026-12-{d:02d}', shots=d) for d in (1, 3, 5, 7, 9, 11, 13)] + [RAW('2026-12-15'), RAW('2026-12-17')]
    out = rs.recent_games(log, '2026-12-15')
    assert [g['date'] for g in out] == ['2026-12-05', '2026-12-07', '2026-12-09', '2026-12-11', '2026-12-13']
    assert [g['shots'] for g in out] == [5, 7, 9, 11, 13]


def test_opponent_normalized_via_team_names(monkeypatch):
    calls = []
    real = team_names.code_or_raw
    monkeypatch.setattr(team_names, 'code_or_raw', lambda v: calls.append(v) or real(v))
    out = rs.recent_games([RAW('2026-12-01', opp='LA', hr='R'), RAW('2026-12-02', opp='NJ'), RAW('2026-12-03', opp='XYZ')], '2026-12-10')
    assert calls == ['LA', 'NJ', 'XYZ']
    assert [g['opp'] for g in out] == [real('LA'), real('NJ'), 'XYZ']
    assert out[0]['home_road'] == 'R'
    assert set(out[0]) == {'date', 'opp', 'home_road', 'shots', 'goals'}


class _Resp:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def _getter(payloads, calls):
    def get(url, timeout=None):
        calls.append(url)
        pid = url.split('/player/')[1].split('/')[0]
        p = payloads[pid]
        if isinstance(p, Exception):
            raise p
        return _Resp({'gameLog': p})
    return get


def test_fetch_uses_game_log_endpoint_and_caches():
    calls = []
    cache = rs._Cache()
    log = [RAW(f'2026-11-{d:02d}') for d in range(1, 20)]
    get = _getter({'8482116': log}, calls)
    a = rs.fetch_recent_sog(8482116, '20262027', '2026-12-01', getter=get, cache=cache)
    b = rs.fetch_recent_sog('8482116', '20262027', '2026-12-01', getter=get, cache=cache)
    assert a == b and len(a) == 5 and len(calls) == 1
    assert calls[0] == 'https://api-web.nhle.com/v1/player/8482116/game-log/20262027/2'


def test_fetch_errors_never_raise_and_batch():
    calls = []
    cache = rs._Cache()
    get = _getter({'1': [RAW('2026-11-01')], '2': OSError('down')}, calls)
    out = rs.fetch_recent_sog_batch([1, 2, 1, None, ''], '20262027', '2026-12-01', getter=get, cache=cache)
    assert set(out) == {'1', '2'}
    assert len(out['1']) == 1 and out['2'] is None
    assert rs.fetch_recent_sog('abc', '20262027', '2026-12-01', getter=get, cache=cache) is None
    assert rs.fetch_recent_sog_batch([], '20262027', '2026-12-01', getter=get, cache=cache) == {}


def test_cache_is_bounded_and_expires():
    now = [0.0]
    c = rs._Cache(cap=3, clock=lambda: now[0])
    for i in range(5):
        c.put(i, [i])
    assert len(c) == 3 and not c.get(0)[0] and not c.get(1)[0] and c.get(4)[0]
    now[0] = rs.TTL + 1
    assert not c.get(4)[0]
    c.put('x', None, rs.FAIL_TTL)
    now[0] += rs.FAIL_TTL + 1
    assert not c.get('x')[0]
    assert rs._CACHE.cap <= 512 and rs.CAP <= 512


def test_season_rate_from_rankings():
    assert rs.season_rate({'Season SOG/G': 2.22, 'Season SOG': 82, 'Prior GP': 37}) == 2.22
    assert rs.season_rate({'Season SOG': 82, 'Prior GP': 37}) == pytest.approx(82 / 37)
    assert rs.season_rate({'Prior GP': 0}) is None
    assert rs.season_rate(None) is None


# ------------------------------------------------------------------ player_row integration
def _p(pid='1', name='Test Player', threat=50):
    return {'player': name, 'player_id': pid, 'team': 'OTT', 'tier': 'hot', 'colour': '#ff7a1a', 'threat': threat,
            'values': {'ordinal_root': 3, 'reduction_root': 3, 'reverse_root': 6}, 'day': [], 'arena_matches': [],
            'team_matches': [], 'matches': 0, 'form': 1.0}


def test_player_row_unchanged_when_omitted():
    h = ui.player_row(_p())
    assert 'npr-sog' not in h and 'npr-effort' not in h


def test_player_row_renders_strip_and_meter_when_enabled():
    h = ui.player_row(_p(), recent_sog=G(3, 2, 3, 4, 3, goals=[1, 0, 0, 2, 0]), season_sog=82 / 37, show_recent=True)
    assert 'npr-sog' in h and 'npr-effort' in h and 'Heating Up' in h
    assert h.index('npr-sog') < h.index('npr-lpcol')
    na = ui.player_row(_p(), recent_sog=None, season_sog=None, show_recent=True)
    assert 'recent shots unavailable' in na and 'No trend' in na


def _board():
    players = []
    for i, (pid, raw) in enumerate([('11', 5), ('12', 3), ('13', 1), ('14', 0)]):
        q = _p(pid, f'Player {pid}', threat=raw * 10)
        q.update(threat_raw=raw, eng_total=10 + i)
        players.append(q)
    g = {'away': 'OTT', 'home': 'BOS', 'start': None, 'arena': 'Arena'}
    return [{'game': g, 'players': players, 'all_players': players, 'badge': 3, 'arena_hit': False, 'arena_players': [], 'arena_root': 3}]


def test_boards_html_recent_is_display_only():
    b = _board()
    base = ui.boards_html(b, 3, show_legend=False)
    assert 'npr-sog' not in base
    recent = {'games': {'11': G(3, 2, 3, 4, 3), '12': None}, 'season': {'11': 2.22, '12': 1.0}}
    new = ui.boards_html(b, 3, show_legend=False, recent=recent)
    assert new.count('class="npr-sog') == 4 and new.count('class="npr-effort') == 4
    assert 'recent shots unavailable' in new
    strip = lambda h: re.sub(r'<div class="npr-(sog|effort).*?</div>', '', h)
    # remove nested strip/meter divs fully
    def drop(h):
        out, i = [], 0
        while True:
            j = h.find('<div class="npr-sog', i)
            k = h.find('<div class="npr-effort', i)
            starts = [x for x in (j, k) if x >= 0]
            if not starts:
                out.append(h[i:]); break
            s0 = min(starts)
            out.append(h[i:s0])
            depth, e = 0, s0
            while True:
                no, nc = h.find('<div', e + 1), h.find('</div>', e + 1)
                if no != -1 and no < nc:
                    depth += 1; e = no
                else:
                    if depth == 0:
                        e = nc + 6; break
                    depth -= 1; e = nc
            i = e
        return ''.join(out)
    assert drop(new) == base
    assert re.findall(r'npr-s"><strong class="tn">(\d+)', new) == re.findall(r'npr-s"><strong class="tn">(\d+)', base)
    assert re.findall(r'npr-name">([^<]+)', new) == re.findall(r'npr-name">([^<]+)', base)
    assert ('pk1' in new) == ('pk1' in base)
    assert [p['player_id'] for p in ui.displayed_players(b)] == ['11', '12', '13', '14']


def test_numbers_tab_wires_recent_sog_display_only():
    src = (HERE / 'tabs' / 'numbers.py').read_text()
    assert 'fetch_recent_sog_batch(_num_ids' in src and 'displayed_players(' in src and 'recent=_num_recent' in src
    css = (HERE / 'assets' / 'v58.css').read_text()
    assert '.v58-num .npr-effort' in css and '.v58-num .npr-sog' in css
