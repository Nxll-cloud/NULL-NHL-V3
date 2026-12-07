"""V7.2 Market scanner: real model-backed flag (Model chance minus the best price's no-vig chance >= margin)."""
import math

import pandas as pd
import pytest

import odds_intelligence_v46 as oi
import odds_scorers_v59 as osc
import ui_theme_v53 as ui

M = osc.MARKET


def _row(player, best, pid, market=M, ident='Unverified: name-only sportsbook feed', ev='E1', rank=5):
    return {'player': player, 'event_id': ev, 'market': market, 'selection': 'Yes', 'line': '', 'best_odds': best,
            'best_sportsbook': 'FanDuel', 'worst_odds': best - 40, 'worst_sportsbook': 'DraftKings',
            'sportsbooks_compared': 3, 'decimal_price_improvement_pct': 10.0, 'model_rank': rank,
            'player_id': pid, 'identity_status': ident}


def _no_vig(american):
    return osc.implied(american) * 0.86


def test_vig_strip_reuses_the_projected_scorers_constants():
    assert oi.FAIR_FACTOR is osc.FAIR_FACTOR and oi.FAIR_FACTOR == 0.86
    assert oi.ANYTIME_MARKET == osc.MARKET
    # +300 -> 25% implied -> 21.5% no-vig; -120 -> 54.545..% -> 46.909..%
    assert oi.no_vig_chance(300) == pytest.approx(0.25 * 0.86)
    assert oi.no_vig_chance(-120) == pytest.approx(120 / 220 * 0.86)
    assert oi.no_vig_chance(300) == osc.no_vig(osc.implied(300))
    assert oi.no_vig_chance('junk') is None and oi.no_vig_chance(50) is None and oi.no_vig_chance(None) is None


def test_default_margin_is_three_points_and_control_range():
    assert oi.MODEL_BACKED_MARGIN_PTS == 3.0
    assert (oi.MARGIN_MIN_PTS, oi.MARGIN_MAX_PTS, oi.MARGIN_STEP_PTS) == (0.0, 15.0, 0.5)
    assert oi.clamp_margin(None) == 3.0 and oi.clamp_margin('x') == 3.0 and oi.clamp_margin(float('nan')) == 3.0
    assert oi.clamp_margin(-4) == 0.0 and oi.clamp_margin(99) == 15.0 and oi.clamp_margin(4.5) == 4.5


def test_prop_that_clears_the_margin_is_flagged():
    # +300 best -> no-vig 21.5%; model 25.7% -> +4.2 pts
    f = pd.DataFrame([_row('Clear Edge', 300, '1')])
    out = oi.attach_model_edge(f, {'1': 0.257})
    r = out.iloc[0]
    assert bool(r['model_backed']) is True
    assert r['model_edge_pts'] == pytest.approx(4.2, abs=1e-6)
    assert r['book_nv_best'] == pytest.approx(0.215)
    assert oi.model_backed_label(r['model_edge_pts']) == 'Model-backed +4.2 pts'


def test_prop_just_below_the_margin_stays_clean_and_exact_margin_flags():
    f = pd.DataFrame([_row('Just Below', 300, '1'), _row('Exactly', 300, '2')])
    out = oi.attach_model_edge(f, {'1': 0.215 + 0.0299, '2': 0.215 + 0.03})
    assert list(out['model_backed']) == [False, True]
    assert out.iloc[0]['model_edge_pts'] == pytest.approx(2.99)


def test_negative_edge_and_missing_chance_never_flag():
    f = pd.DataFrame([_row('Overpriced', 300, '1'), _row('No Model', 300, '2'), _row('Blank id', 300, '')])
    out = oi.attach_model_edge(f, {'1': 0.10})
    assert not out['model_backed'].any()
    assert out.iloc[0]['model_edge_pts'] < 0
    assert out['model_chance'].iloc[1:].isna().all()


def test_ambiguous_name_and_no_rank_are_never_flagged():
    # attach_model gives duplicates no player_id and an Ambiguous status; even if a chance were keyed by an id, it stays clean.
    odds = pd.DataFrame([{'player': 'Elias Pettersson', 'event_id': 'E1', 'market': M, 'selection': 'Yes', 'line': '',
                          'best_odds': 1400, 'decimal_price_improvement_pct': 5.0, 'sportsbooks_compared': 3},
                         {'player': 'Unknown Guy', 'event_id': 'E1', 'market': M, 'selection': 'Yes', 'line': '',
                          'best_odds': 1400, 'decimal_price_improvement_pct': 5.0, 'sportsbooks_compared': 3}])
    ranked = pd.DataFrame([{'Player': 'Elias Pettersson', 'Team': 'VAN', 'Player ID': 101, 'Statistical rank': 1},
                           {'Player': 'Elias Pettersson', 'Team': 'VAN', 'Player ID': 202, 'Statistical rank': 170}])
    combined = oi.attach_model(odds, ranked)
    out = oi.attach_model_edge(combined, {'101': 0.9, '202': 0.9})
    assert not out['model_backed'].any()
    assert out['model_edge_pts'].isna().all()
    # a hand-built ambiguous row that carries an id is still skipped
    f = pd.DataFrame([_row('Dup', 1400, '101', ident='Ambiguous: multiple NHL players share this name')])
    assert not oi.attach_model_edge(f, {'101': 0.9}).iloc[0]['model_backed']


def test_non_anytime_markets_are_never_flagged():
    f = pd.DataFrame([_row('First Goal', 1400, '1', market='player_goal_scorer_first')])
    assert not oi.attach_model_edge(f, {'1': 0.9}).iloc[0]['model_backed']


def test_margin_is_respected_and_clamped():
    f = pd.DataFrame([_row('A', 300, '1')])
    chances = {'1': 0.215 + 0.05}   # +5.0 pts
    assert oi.attach_model_edge(f, chances, margin=4.5).iloc[0]['model_backed']
    assert oi.attach_model_edge(f, chances, margin=5.0).iloc[0]['model_backed']
    assert not oi.attach_model_edge(f, chances, margin=5.5).iloc[0]['model_backed']
    assert not oi.attach_model_edge(f, chances, margin=15).iloc[0]['model_backed']
    assert not oi.attach_model_edge(f, chances, margin=500).iloc[0]['model_backed']   # clamped to 15
    assert oi.attach_model_edge(f, chances, margin=-3).iloc[0]['model_backed']        # clamped to 0 (edge >= 0)
    assert oi.attach_model_edge(f, chances).iloc[0]['model_backed']                   # default 3.0


def test_consensus_edge_is_reported_but_does_not_decide_the_flag():
    f = pd.DataFrame([_row('Cons', 300, '1')])
    quotes = pd.DataFrame([{'event_id': 'E1', 'player': 'Cons', 'market': M, 'selection': 'Yes', 'line': '', 'american_odds': a}
                           for a in (300, 200, 150)])
    out = oi.attach_model_edge(f, {'1': 0.26}, quotes=quotes).iloc[0]
    med = _no_vig(200)
    assert out['book_nv_consensus'] == pytest.approx(med)
    assert out['model_edge_consensus_pts'] == pytest.approx((0.26 - med) * 100, abs=1e-3)
    assert bool(out['model_backed']) is True   # decided by the best price (+300), although consensus edge is negative
    assert out['model_edge_consensus_pts'] < 0


def test_model_chance_map_and_loader_sources():
    m = oi.model_chance_map([[8478398, 'Kyle Connor', 'WPG', 0.4247, 1, 4], [1, 'bad', 'X', 'nan', 2], [2, 'zero', 'X', 0.0, 3],
                             {'pid': '7', 'p': 0.1}])
    assert m == {'8478398': 0.4247, '7': 0.1}
    assert oi.load_model_chances('1999-01-01') == {}   # no frozen night, no live results: empty, never raises


def test_frozen_accuracy_entry_is_preferred(tmp_path, monkeypatch):
    import accuracy_v58 as acc
    monkeypatch.setattr(acc, 'load_entry', lambda day, root=None: {'players': [[5, 'A B', 'EDM', 0.2, 3, 4]]})
    assert oi.load_model_chances('2026-12-07', results=[{'bogus': 1}]) == {'5': 0.2}


def test_filter_model_backed_only_and_edge_sort_and_legacy_sort_unchanged():
    f = pd.DataFrame([_row('Low', 300, '1', rank=1), _row('Mid', 300, '2', rank=2), _row('High', 300, '3', rank=3), _row('None', 300, '4', rank=4)])
    f['decimal_price_improvement_pct'] = [9, 8, 7, 6]
    out = oi.attach_model_edge(f, {'1': 0.22, '2': 0.26, '3': 0.30})
    only = oi.order_opportunities(out, 'Biggest discrepancy', model_backed_only=True)
    assert list(only['player']) == ['Mid', 'High']
    assert len(oi.order_opportunities(out, 'Biggest discrepancy')) == 4
    assert list(oi.order_opportunities(out, 'Model edge')['player']) == ['High', 'Mid', 'Low', 'None']
    # the existing Model-backed sort still orders by the V3.2 Statistical rank
    assert list(oi.order_opportunities(out, 'Model-backed')['player']) == ['Low', 'Mid', 'High', 'None']
    # a frame without the new columns (older callers) still works
    assert len(oi.order_opportunities(f, 'Model-backed')) == 4
    assert oi.order_opportunities(f, 'Biggest discrepancy', model_backed_only=True).empty


def test_card_shows_flag_only_when_flagged():
    base = ('P', 'EDM', 8478402, '+300', 'FanDuel', '+250', 'DraftKings', 10.0, 3, 'Model #5', 'Unverified')
    plain = ui.odds_card(*base)
    flagged = ui.odds_card(*base, model_flag='Model-backed +4.2 pts', model_flag_title='Model chance 25.7%')
    assert 'Model-backed' not in plain
    assert 'Model-backed +4.2 pts' in flagged and 'Model #5' in flagged and 'Model chance 25.7%' in flagged


def test_scanner_tab_wiring():
    src = open('tabs/odds.py', encoding='utf-8').read()
    assert "key='v72_mb_margin'" in src and "key='v72_mb_only'" in src
    assert 'min_value=oddsc_mb.MARGIN_MIN_PTS' in src and 'max_value=oddsc_mb.MARGIN_MAX_PTS' in src and 'step=oddsc_mb.MARGIN_STEP_PTS' in src
    assert 'value=oddsc_mb.MODEL_BACKED_MARGIN_PTS' in src
    assert 'model_backed_only=mb_only' in src and 'attach_model_edge(' in src and 'model_flag=_mbf' in src
    assert "'Model edge'" in src and "'Model-backed'" in src


def test_no_duplicate_vig_constants_in_scanner_module():
    src = open('odds_intelligence_v46.py', encoding='utf-8').read()
    assert 'FAIR_FACTOR=_osc.FAIR_FACTOR' in src
    assert 'FAIR_FACTOR=0.86' not in src and 'FAIR_FACTOR = 0.86' not in src
