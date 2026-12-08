from copy import deepcopy

import numbers_odds_targets as targets
import numbers_v58_ui as numbers


def _p(pid, name, team, raw, **kw):
    return {'player_id': pid, 'player': name, 'team': team, 'threat_raw': raw, **kw}


VAN = 'VAN'
OTT = 'OTT'
OTHER = 'BOS'
GAME = {'Away': OTT, 'Home': VAN, 'Game ID': 123, 'Start (UTC)': '2026-12-09T02:00:00Z'}
SAME = 'Elias Pettersson'
DEF = _p('02', SAME, VAN, 4, jersey=25)
CENTER = _p(1, SAME, VAN, 5, jersey=40)
AWAY = _p(3, 'Tim Stützle', OTT, 2)
LOW = _p(4, 'Do not include', VAN, 3)


def _board(game=GAME, all_players=None):
    return {'game': {'away': game['Away'], 'home': game['Home'], 'start': game['Start (UTC)']},
            'players': [LOW], 'all_players': all_players or [LOW, CENTER, DEF, AWAY]}


def _q(*, pid='', player=SAME, team=VAN, game='OTT @ VAN', game_id='', books=None, **kw):
    return dict(pid=pid, player=player, team=team, game=game, game_id=game_id,
                books=books or {'FanDuel': 200}, **kw)


def test_exact_game_id_and_player_id_keep_namesakes_separate():
    bds = [_board()]
    market = {'source': 'fixture', 'rows': [
        _q(pid=2, game_id=123, books={'DraftKings': 1100}),
        _q(pid=1, game_id=123, books={'FanDuel': 170, 'DraftKings': 178, 'BetMGM': 184}),
        _q(books={'Circa Sports': 180}),  # same-team namesake with no ID is ambiguous
        _q(pid=1, game_id=124, books={'BetRivers': 180}),
        _q(pid=1, game_id=123, team=OTHER, books={'Caesars': 180}),
        _q(pid=1, game_id=123, game='BOS @ VAN', books={'Caesars': 191}),
        _q(player='Stutzle, Tim', team=OTT, books={'FanDuel': 135, 'DraftKings': 425}),
        _q(pid=999, player='Tim Stutzle', team=OTT, books={'BetMGM': 450}),
    ]}
    before = deepcopy((bds, market))
    r = targets.build(bds, [GAME], [], market)[0]['targets']
    expected = numbers.top_picks_per_team([bds[0]['all_players']])
    assert [x['player_id'] for x in r] == [p['player_id'] for t in (OTT, VAN) for p in expected[t]]
    away, center, defense = r
    assert away['prices'] == {'FanDuel': 135, 'DraftKings': 425}
    assert away['discrepancy'] and center['tight'] and not away['tight']
    assert 'Circa Sports' not in center['prices'] and 'Caesars' not in center['prices']
    assert 'BetRivers' not in center['prices'] and defense['prices'] == {'DraftKings': 1100}
    assert (bds, market) == before
    html = targets.section_html(targets.build(bds, [GAME], [], market), market['source'])
    assert 'OTT @ VAN' in html and '#25' in html and '#40' in html and '+1100' in html
    assert 'No scheduled games' not in html and 'Do not include' not in html
    assert 'Tight across books' in html and 'Discrepancy' in html
    assert 'single-book reference (not consensus)' in html
    assert 'symbolic, not scoring probabilities' in html


def test_quote_sort_handles_time_offsets_and_drops_ambiguous_same_book():
    q = lambda stamp, **bp: _q(pid=1, updated=stamp, books=bp)
    found = [
        q('2026-12-08T21:00:00Z', FanDuel=200, BetMGM=240),
        q('2026-12-08T16:08:00-05:00', FanDuel=250),
        q('2026-12-08T21:00:00Z', BetMGM=260, DraftKings=280),
    ]
    assert targets._market_prices(found) == {'FanDuel': 250, 'DraftKings': 280}


def test_missing_quotes_missing_numbers_and_repeated_matchups():
    second = {**GAME, 'Game ID': 124, 'Start (UTC)': '2026-12-09T05:00:00Z'}
    result = targets.build([_board()], [GAME, second], [], {'rows': [_q(pid=1)]})
    first, later = result
    assert [x['prices'] for x in first['targets']] == [{}, {}, {}]
    assert later['targets'] == []
    h = targets.section_html(result)
    assert 'Anytime odds unavailable' in h and 'No Numbers targets available for this game.' in h
    assert 'No scheduled games available.' in targets.section_html([])


def test_render_replacement_does_not_create_overlay_scoring_or_delete_history():
    import prediction_models_v59 as pm

    table = {s: {'source': 'fixture', 'rows': []} for s in targets.VISIBLE_SYSTEMS}
    html = pm.page_html(table, [], overlay=targets.section_html([]))
    assert 'Numbers + Odds targets' in html and 'EXPERIMENTAL' not in html and 'Books top picks' in html
    ns = [{'day': '2026-12-07', 'kind': 'rebuilt', 'top_n': 10, 'model': 3, 'np': 1, 'blend': 4, 'books': 2, 'saved': True}]
    assert '<th>Blend</th>' in pm.nights_table(ns)
    assert '<th>Blend</th>' not in pm.nights_table(ns, systems=targets.VISIBLE_SYSTEMS)
    assert 'in-sample' not in pm.summary_html(ns, systems=targets.VISIBLE_SYSTEMS)
