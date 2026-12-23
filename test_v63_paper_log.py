"""V6.3 paper log (t251u): engine vs no-vig price log, closing price, results, backtest, read-only EdgeLab view."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import odds_api_v45 as oapi
import paper_log_v63 as pl
import snapshot_store as ss

ROOT = Path(__file__).resolve().parent
DAY = '2026-12-01'
START = '2026-12-02T00:00:00Z'          # 7:00 PM ET on DAY
NOW = datetime(2026, 12, 1, 22, 30, tzinfo=timezone.utc)   # 1.5 h before puck drop


def _games(status='FUT', start=START):
    return [{'Game ID': 2026020500, 'Away': 'BOS', 'Home': 'TOR', 'Start (UTC)': start, 'Status': status, 'Venue': 'X'}]


def _snap(tmp_path, status='FUT', start=START):
    root = tmp_path / 'snaps'
    ss.save_snapshot(DAY, _games(status, start), [{'Player': 'Al Pha', 'Player ID': 1, 'Team': 'BOS'},
                                                  {'Player': 'Bo Ta', 'Player ID': 2, 'Team': 'TOR'},
                                                  {'Player': 'Cy Hurt', 'Player ID': 3, 'Team': 'TOR'}], root=root)
    return root


def _eng(*_a):
    rows = {1: {'pid': 1, 'name': 'Al Pha', 'team': 'BOS', 'opp': 'TOR', 'pos': 'C', 'p': 0.40, 'mp': 0.35, 'phase': 'pregame'},
            2: {'pid': 2, 'name': 'Bo Ta', 'team': 'TOR', 'opp': 'BOS', 'pos': 'D', 'p': 0.10, 'mp': None, 'phase': 'pregame'},
            3: {'pid': 3, 'name': 'Cy Hurt', 'team': 'TOR', 'opp': 'BOS', 'pos': 'R', 'p': 0.30, 'mp': 0.3, 'phase': 'pregame'}}
    return rows, 'ok'


def _api_df(price_a=250):
    import pandas as pd
    base = {'market': 'player_goal_scorer_anytime', 'selection': 'Yes', 'away_team': 'Boston Bruins',
            'home_team': 'Toronto Maple Leafs', 'updated_at': '2026-12-01T22:20:00Z'}
    rows = [dict(base, player='Al Pha', sportsbook=b, american_odds=price_a + i) for i, b in enumerate(('fanduel', 'draftkings', 'betmgm'))]
    rows += [dict(base, player='Bo Ta', sportsbook='fanduel', american_odds=700)]
    rows += [dict(base, player='Cy Hurt', sportsbook='fanduel', american_odds=300)]
    return pd.DataFrame(rows)


INJ = {'injuries': [{'injuries': [{'status': 'Out', 'athlete': {'displayName': 'Cy Hurt', 'team': {'abbreviation': 'TOR'}}}]}]}


def _injured():
    return INJ


def _run(tmp_path, now=NOW, **kw):
    kw.setdefault('engine', _eng)
    kw.setdefault('injuries_fetch', _injured)
    kw.setdefault('fetch_espn', lambda d, i: ([], []))
    kw.setdefault('getter', _no_net)
    return pl.update(now=now, root=tmp_path / 'snapshots' / 'paper', snap_root=kw.pop('snap_root', None) or _snap(tmp_path), log=lambda *_: None, **kw)


def _no_net(url, timeout=12):
    raise AssertionError(f'unexpected network call {url}')


def _load(tmp_path):
    return pl.load(DAY, tmp_path / 'snapshots' / 'paper')


def test_injured_set_matches_storylines():
    import storylines_v58 as slx
    assert slx.injured_players(INJ) == {('cy hurt', 'TOR')} and pl.injured_set(_injured) == {('cy hurt', 'TOR')}
    assert pl.injured_set(lambda: 1 / 0, log=lambda *_: None) is None
    assert pl.injured_set(lambda: {'error': 'feed down'}) is None
    assert pl.injured_set(lambda: {'injuries': [{'injuries': [None]}]}) is None
    assert pl.injured_set(lambda: {'injuries': []}) == set()
    entry = INJ['injuries'][0]['injuries'][0]
    assert pl.injured_set(lambda: {'injuries': [{'injuries': [dict(entry, status='Day-To-Day')]}]}) == {('cy hurt','TOR')}
    assert pl.injured_set(lambda: {'injuries': [{'injuries': [dict(entry, status='Suspended')]}]}) == {('cy hurt','TOR')}


def test_scan_logs_engine_fair_best_book_flags_and_drops_injured(tmp_path):
    done = _run(tmp_path, api_key='k', fetch_api=lambda k, r: _api_df())
    rec = _load(tmp_path)
    assert rec and rec['last_source'] == 'propline' and rec['injury_filter'] == 'ok' and 'logged' in done[-1]
    assert rec['injury_check'] == {'at': pl._z(NOW), 'excluded': [['cy hurt', 'TOR']]}
    assert set(rec['players']) == {'1', '2'}                         # Cy Hurt (Out on ESPN) never logged
    a = pl.expand(rec, 1)
    assert a['eng'] == 0.4 and a['mdl'] == 0.35 and a['gid'] == '2026020500'
    c = a['close']
    assert c['book'] == 'BetMGM' and c['best_odds'] == 252 and c['n_books'] == 3 and c['flags'] == []
    assert len(c['book_prices']) == 3 and c['book_prices']['BetMGM'] == 252
    assert _load(tmp_path)['book_prices']['1'] and c['book_prices'] == pl.expand(_load(tmp_path), 1)['close']['book_prices']
    assert c['fair'] == pytest.approx(0.86 * 100 / 351, abs=1e-4) and c['age_min'] == 10 and c['source'] == 'propline'
    b = pl.expand(rec, 2)
    assert b['close']['flags'] == ['few'] and b['mdl'] is None
    e, conf, s = pl.edge_of(a)
    assert e == pytest.approx(0.4 - c['fair']) and conf == 1.0 and s == e
    assert pl.edge_of(b)[1] == 0.5
    assert pl.compact_size(rec) < 5000 and rec['cols']['close'] == list(pl.CLOSE_COLS)


def test_previous_injured_player_removed_even_when_engine_omits_them():
    rec = pl.empty(DAY)
    gid = '2026020500'
    games = {gid: _games()[0]}
    pl.merge(rec, games, _eng()[0], [], 'api', NOW)
    assert '3' in rec['players']
    eng = _eng()[0]; eng.pop(3)
    pl.merge(rec, games, eng, [], 'api', NOW, {('cy hurt','TOR')})
    assert '3' not in rec['players']


def test_failed_injury_refresh_retains_last_verified_report(tmp_path):
    _run(tmp_path, api_key='k', fetch_api=lambda k, r: _api_df())
    first = _load(tmp_path)['injury_check']
    _run(tmp_path, now=NOW + timedelta(minutes=pl.MIN_GAP_MIN), api_key='k',
         fetch_api=lambda k, r: _api_df(), injuries_fetch=lambda: {'error':'unavailable'})
    rec = _load(tmp_path)
    assert rec['injury_filter'] == 'unavailable'
    assert rec['injury_check'] == first
    assert '3' not in rec['players']  # last verified exclusion survives failed refresh


def test_close_is_last_pre_start_scan_and_frozen_after_puck_drop(tmp_path):
    early = NOW - timedelta(hours=4)          # 5.5 h before puck drop: first line
    _run(tmp_path, now=early, api_key='k', fetch_api=lambda k, r: _api_df(250))
    mid = early + timedelta(minutes=pl.MIN_GAP_MIN)   # next allowed refresh
    _run(tmp_path, now=mid, api_key='k', fetch_api=lambda k, r: _api_df(300))
    a = pl.expand(_load(tmp_path), 1)
    assert a['open']['best_odds'] == 252 and a['close']['best_odds'] == 302 and a['close']['scan'] == 1
    # after puck drop: closed, never rewritten even if a (late) price shows up
    after = NOW + timedelta(hours=2)
    snap = _snap(tmp_path, status='LIVE')
    _run(tmp_path, now=after, snap_root=snap, api_key='k', fetch_api=lambda k, r: _api_df(900))
    rec = _load(tmp_path)
    assert rec['games']['2026020500']['closed'] is True and pl.expand(rec, 1)['close']['best_odds'] == 302
    assert pl.merge(rec, {'2026020500': _games()[0]}, _eng()[0], [], 'api', after)['players']['1'][pl.P['close']][2] == 302


def test_no_key_uses_espn_fallback_and_429_falls_back(tmp_path):
    espn = [{'player': 'Al Pha', 'team': 'BOS', 'game': 'BOS @ TOR', 'book': 'DraftKings', 'american': '+240',
             'updated': '2026-12-01T22:25:00Z', 'pid': '1'}]
    _run(tmp_path, api_key='', fetch_espn=lambda d, i: (espn, []))
    rec = _load(tmp_path)
    assert rec['last_source'] == 'espn' and 'no PROPLINE_API_KEY' in rec['last_note']
    assert pl.expand(rec, 1)['close']['flags'] == ['few'] and pl.expand(rec, 2)['close'] is None

    def quota(k, r):
        raise oapi.OddsFeedError('Odds provider rate limit or quota reached (429).', code='quota')
    _run(tmp_path, now=NOW + timedelta(minutes=pl.MIN_GAP_MIN), api_key='k', fetch_api=quota, fetch_espn=lambda d, i: (espn, []))
    rec = _load(tmp_path)
    assert rec['last_source'] == 'espn' and 'quota' in rec['last_note'] and len(rec['scans']) == 2


def test_early_day_scan_covers_the_whole_slate(tmp_path):
    """A morning run (well outside the old 3-hour window) now logs the first line."""
    early = NOW - timedelta(hours=5)
    done = _run(tmp_path, now=early, api_key='k', fetch_api=lambda k, r: _api_df())
    rec = _load(tmp_path)
    assert rec and rec['last_source'] == 'propline' and any('logged' in d for d in done)
    assert pl.expand(rec, 1)['open']['best_odds'] == 252
    assert rec['games']['2026020500']['scanned_at']


def test_credit_guard_skips_refetch_except_final_window(tmp_path):
    calls = []

    def api(k, r):
        calls.append(r)
        return _api_df(250 + 10 * len(calls))

    early = NOW - timedelta(hours=5)
    _run(tmp_path, now=early, api_key='k', fetch_api=api)
    # 30 min later: inside the 75-min gap, and not yet in the last 45 min -> no Odds API call
    skip = _run(tmp_path, now=early + timedelta(minutes=30), api_key='k', fetch_api=api)
    assert any('skipped' in d and 'no odds calls' in d for d in skip) and len(calls) == 1
    assert pl.expand(_load(tmp_path), 1)['close']['best_odds'] == 262
    # 75 min later: refresh allowed, close moves
    _run(tmp_path, now=early + timedelta(minutes=pl.MIN_GAP_MIN), api_key='k', fetch_api=api)
    assert len(calls) == 2 and pl.expand(_load(tmp_path), 1)['close']['best_odds'] == 272
    # final window (20 min before puck drop), last scan was hours earlier -> one close scan
    start = datetime(2026, 12, 2, 0, 0, tzinfo=timezone.utc)
    in_final = start - timedelta(minutes=20)
    _run(tmp_path, now=in_final, api_key='k', fetch_api=api)
    assert len(calls) == 3 and pl.expand(_load(tmp_path), 1)['close']['best_odds'] == 282
    # still inside the final window, already scanned after entering it -> skip
    skip2 = _run(tmp_path, now=start - timedelta(minutes=10), api_key='k', fetch_api=api)
    assert len(calls) == 3 and any('skipped' in d for d in skip2)


def test_credit_guard_fetches_only_due_games(tmp_path):
    """Two games on the slate: only the one that is due is requested."""
    start_a, start_b = START, '2026-12-02T03:00:00Z'
    games = _games(start=start_a) + [{'Game ID': 2026020501, 'Away': 'NYR', 'Home': 'NYI', 'Start (UTC)': start_b,
                                      'Status': 'FUT', 'Venue': 'X'}]
    root = tmp_path / 'snaps'
    import snapshot_store as ss
    ss.save_snapshot(DAY, games, [{'Player': 'Al Pha', 'Player ID': 1, 'Team': 'BOS'},
                                  {'Player': 'Bo Ta', 'Player ID': 2, 'Team': 'TOR'}], root=root)
    rec = pl.empty(DAY)
    rec['games'] = {'2026020500': {'away': 'BOS', 'home': 'TOR', 'start': start_a, 'closed': False, 'final': False,
                                   'scanned_at': '2026-12-01T21:30Z'}}   # 60 min before NOW: still inside 75-min gap
    pl.save(rec, tmp_path / 'snapshots' / 'paper')
    seen = []

    def api(k, r):
        seen.append('called')
        return _api_df()

    done = _run(tmp_path, api_key='k', fetch_api=api, snap_root=root)
    rec = _load(tmp_path)
    # Game A skipped (recent scan); game B never scanned, so a fetch happens
    assert seen == ['called'] and rec['games']['2026020501']['scanned_at']
    assert rec['games']['2026020500']['scanned_at'] == '2026-12-01T21:30Z'


def test_errors_never_raise(tmp_path):
    def bad_engine(*a):
        raise RuntimeError('x')
    assert isinstance(_run(tmp_path, engine=bad_engine), list)
    assert _run(tmp_path, engine=lambda *a: ({}, 'insufficient'))[-1].endswith('nothing logged')
    # missing snapshot
    assert any('no slate snapshot' in d for d in pl.update(now=NOW, root=tmp_path / 'p2', snap_root=tmp_path / 'none',
                                                           getter=_no_net, log=lambda *_: None))
    # started / final games are not fetched
    def boom(*a, **k):
        raise AssertionError('should not fetch')
    done = _run(tmp_path, now=NOW + timedelta(hours=5), snap_root=_snap(tmp_path, status='OFF'),
                api_key='k', fetch_api=boom, fetch_espn=boom, engine=boom)
    assert any('no pre-game games' in d for d in done)


def test_engine_rows_uses_scorer_patterns_chain():
    import scorer_patterns_v62 as sp
    eng, status = pl.engine_rows(DAY, {'games': [], 'rankings': []}, patterns={'status': 'insufficient'})
    assert eng == {} and status == 'insufficient'
    src = (ROOT / 'paper_log_v63.py').read_text()
    for f in ('build_patterns', 'tonight_rows', 'update_tonight', 'predict', 'tonight_live'):
        assert f'sp.{f}(' in src and hasattr(sp, f)


def _score(final=True, scorers=(1,)):
    return {'games': [{'id': 2026020500, 'gameState': 'OFF' if final else 'LIVE', 'gameScheduleState': 'OK',
                       'awayTeam': {'abbrev': 'BOS', 'score': len(scorers)}, 'homeTeam': {'abbrev': 'TOR', 'score': 0},
                       'periodDescriptor': {'periodType': 'REG'},
                       'goals': [{'playerId': p, 'teamAbbrev': 'BOS', 'periodDescriptor': {'periodType': 'REG'},
                                  'firstName': {'default': 'A'}, 'lastName': {'default': 'B'}} for p in scorers]}]}


def _box(players=(1,)):
    return {'playerByGameStats': {'awayTeam': {'forwards': [{'playerId': p, 'position': 'C'} for p in players]}, 'homeTeam': {}}}


def test_results_scored_no_goal_and_void(tmp_path):
    _run(tmp_path, api_key='k', fetch_api=lambda k, r: _api_df())
    late = NOW + timedelta(hours=5)

    def getter(url, timeout=12):
        class R:
            def raise_for_status(self):
                pass

            def json(self):
                return _box((1,)) if url.endswith('/boxscore') else _score()
        return R()
    done = _run(tmp_path, now=late, snap_root=_snap(tmp_path, status='OFF'), getter=getter)
    rec = _load(tmp_path)
    assert any('results for 1 games' in d for d in done) and rec['games']['2026020500']['final'] is True
    assert pl.expand(rec, 1)['res'] == 1 and pl.expand(rec, 2)['res'] == 'void'     # Bo Ta not in the boxscore
    rec2 = json.loads(json.dumps(rec))
    for k in rec2['players']:
        rec2['players'][k][pl.P['res']] = None
    rec2['games']['2026020500']['final'] = False
    pl.settle(rec2, _score(scorers=()), box_fn=lambda g: _box((1, 2)))
    assert pl.expand(rec2, 1)['res'] == 0 and pl.expand(rec2, 2)['res'] == 0
    rec3 = json.loads(json.dumps(rec2))
    rec3['games']['2026020500']['final'] = False
    for k in rec3['players']:
        rec3['players'][k][pl.P['res']] = None
    assert pl.settle(rec3, _score(final=False)) == [] and pl.expand(rec3, 1)['res'] is None


def _rec(day, players, start=START):
    rec = pl.empty(day)
    rec['games'] = {'g1': {'away': 'BOS', 'home': 'TOR', 'start': start, 'closed': True, 'final': True}}
    rec['scans'] = [['2026-12-01T23:30Z', 'api'], ['2026-12-01T22:00Z', 'api']]
    rec['books'] = {'FD': 'FanDuel'}
    rec['players'] = players
    return rec


def test_backtest_top_n_hits_win_rate_flat_pnl_and_fallback():
    P = {'1': ['A', 'BOS', 'C', 0.40, None, None, [0, 0.20, 300, 'FD', 5, 10, 5, ''], 1],        # edge .20, win +3
         '2': ['B', 'BOS', 'C', 0.35, None, None, [0, 0.25, 200, 'FD', 5, 10, 5, ''], 0],        # edge .10, -1
         '3': ['C', 'TOR', 'C', 0.50, None, None, [0, 0.20, 250, 'FD', 1, None, 5, 'f'], 1],     # edge .30 x .5 = .15
         '4': ['D', 'TOR', 'C', 0.30, None, None, [0, 0.10, 400, 'FD', 5, 10, 5, ''], 'void'],   # edge .20 void
         '5': ['E', 'TOR', 'C', 0.10, None, None, [0, 0.20, 300, 'FD', 5, 10, 5, ''], 0],        # negative edge: never a pick
         '6': ['F', 'TOR', 'C', 0.30, None, None, None, None]}                                    # no price
    rec = _rec('2026-12-01', P)
    assert [p['pid'] for p in pl.picks(rec, 10)] == ['1', '4', '3', '2']
    bt = pl.backtest('2026-12-01', '2026-12-01', top_n=3, recs=[rec])
    assert (bt['picks'], bt['hits'], bt['losses'], bt['voids']) == (2, 2, 0, 1)
    assert bt['pnl'] == pytest.approx(3.0 + 2.5) and bt['win_rate'] == 1.0 and bt['fallback_prices'] == 0
    bt4 = pl.backtest('2026-12-01', '2026-12-01', top_n=4, recs=[rec])
    assert bt4['picks'] == 3 and bt4['pnl'] == pytest.approx(4.5) and bt4['roi'] == pytest.approx(1.5)
    assert bt4['exp_hits_fair'] == pytest.approx(0.65) and bt4['per_night'][0]['day'] == '2026-12-01'
    # a "close" taken 90 min before puck drop is still used but counted as a fallback (best price, not a true close)
    P2 = {'1': ['A', 'BOS', 'C', 0.40, None, None, [1, 0.20, 300, 'FD', 5, 10, 5, ''], None]}
    early = _rec('2026-12-02', P2)
    assert pl.backtest('2026-12-01', '2026-12-03', recs=[early])['pending'] == 1
    early['players']['1'][pl.P['res']] = 0
    b2 = pl.backtest('2026-12-01', '2026-12-03', recs=[early])
    assert b2['fallback_prices'] == 1 and b2['pnl'] == -1.0
    assert pl.backtest('2026-12-05', '2026-12-06', recs=[rec])['picks'] == 0     # outside the range
    empty = pl.backtest('2026-12-01', '2026-12-31', root='/nonexistent/paper')
    assert empty['picks'] == 0 and empty['win_rate'] is None


def test_backtest_reads_files_in_range(tmp_path):
    root = tmp_path / 'snapshots' / 'paper'
    for d in ('2026-11-30', '2026-12-01', '2026-12-02'):
        pl.save(_rec(d, {'1': ['A', 'BOS', 'C', 0.40, None, None, [0, 0.20, 300, 'FD', 5, 10, 5, ''], 1]}), root)
    bt = pl.backtest('2026-12-01', '2026-12-02', root=root)
    assert bt['nights'] == 2 and bt['picks'] == 2 and bt['pnl'] == 6.0


def test_save_stays_under_repo_file_limit(tmp_path):
    rec = pl.empty(DAY)
    rec['games'] = {'g': {'away': 'BOS', 'home': 'TOR', 'start': START, 'closed': False, 'final': False}}
    rec['scans'] = [['2026-12-01T22:00Z', 'api']]
    for i in range(1400):
        rec['players'][str(8470000 + i)] = [f'Player Number {i}', 'BOS', 'C', 0.1234, 0.1111, [0, 0.2064, 275],
                                            [0, 0.2064, 275, 'FD', 9, 25, 12, 'd'] if i % 3 else None, None]
    p = pl.save(rec, tmp_path / 'snapshots' / 'paper')
    assert p.stat().st_size <= pl.MAX_BYTES and pl.load(DAY, tmp_path / 'snapshots' / 'paper')['trimmed'] is True


def test_prune_only_in_paper_dir(tmp_path):
    root = tmp_path / 'snapshots' / 'paper'
    root.mkdir(parents=True)
    for d in ('2026-01-01', '2026-11-30'):
        (root / f'{d}.json').write_text('{}')
    from datetime import date
    assert [p.name for p in pl.prune(180, today=date(2026, 12, 1), root=root)] == ['2026-01-01.json']
    with pytest.raises(ValueError):
        pl.prune(180, root=tmp_path)


def test_section_html_empty_and_rows_no_staking_language():
    empty = pl.section_html(None, DAY)
    assert 'No paper-log entries' in empty and 'PROPLINE_API_KEY' in empty
    P = {'1': ['Al <b>', 'BOS', 'C', 0.40, None, None, [0, 0.20, 300, 'FD', 2, 30, 90, 'fds'], None],
         '2': ['Bo', 'TOR', 'D', 0.25, None, None, [0, 0.20, 500, 'FD', 5, 10, 5, ''], 1],
         '3': ['Cy', 'TOR', 'D', 0.10, None, None, None, None]}
    rec = _rec(DAY, P)
    rec['updated_at'] = '2026-12-01T23:30Z'
    rows, unpriced = pl.table_rows(rec)
    assert [r['pid'] for r in rows] == ['1', '2'] and unpriced == 1 and rows[1]['status'] == 'Scored'
    h = pl.section_html(rec, DAY, summary=pl.backtest('2026-12-01', DAY, recs=[rec]))
    assert 'Al &lt;b&gt;' in h and 'Al <b>' not in h
    for s in ('+20.0', '+300', 'FanDuel', '&lt;3 books', 'Books disagree', 'Stale price', '<b>1</b> without a price', '6:30 PM ET',
              'Paper log only', 'So far', '<b>1/1</b> hit', '+5.00'):
        assert s in h, s
    low = h.lower()
    for bad in ('kelly', 'stake ', 'bet now', 'place bet', 'numerolog', 'gematria'):
        assert bad not in low, bad


def test_paper_log_compact_cards_keep_all_values_and_accessible_columns():
    rec = _rec(DAY, {'1': ['Long Skater Name', 'BOS', 'C', 0.40, None, None,
                          [0, 0.20, 300, 'FD', 2, 30, 90, 'fds'], 1]})
    h = pl.section_html(rec, DAY)
    assert '<table role="table" aria-label="Paper log players">' in h
    assert '@container (max-width:48em)' in h and 'grid-template-columns:repeat(2,minmax(0,1fr))' in h
    assert h.count('role="columnheader"') == h.count('role="cell"') == 7
    for label in ('Chance to Score', 'Fair', 'Edge pp', 'Best price', 'Flags'):
        assert f'<th scope="col" role="columnheader">{label}</th>' in h
        assert f'<span class="ppl-label" aria-hidden="true">{label}</span>' in h
    assert 'hide-sm' not in h
    for value in ('Long Skater Name', 'Scored', '40.0%', '20.0%', '+20.0', '+300',
                  'FanDuel', '&lt;3 books', 'Books disagree', 'Stale price'):
        assert value in h


def test_module_has_no_betting_or_numerology_code():
    src = (ROOT / 'paper_log_v63.py').read_text().lower()
    src = src[src.index('from __future__'):]           # code only (the docstring states what is NOT here)
    for bad in ('kelly', 'numerology_overlay', 'gematria', 'place_bet', 'betslip', 'save_entry', 'acc.save', 'accuracy_books',
                'accuracy_blend', 'fgv.', 'strict_ledger'):
        assert bad not in src, bad      # never writes other logs, never feeds the engine / Model / accuracy card


def test_workflow_step_and_edgelab_view_wired():
    wf = (ROOT / '.github' / 'workflows' / 'precompute.yml').read_text()
    assert 'python paper_log_v63.py update || echo "paper log update skipped"' in wf
    assert 'python paper_log_v63.py prune --keep-days 180 || echo' in wf
    assert wf.index('paper_log_v63.py update') < wf.index('books_picks_v59.py update') < wf.index('Commit updated snapshots')
    seg = wf[wf.index('Paper log (V6.8'):wf.index('paper_log_v63.py update')]
    assert 'PROPLINE_API_KEY: ${{ secrets.PROPLINE_API_KEY }}' in seg and 'ODDS_API_KEY' not in seg
    assert '7 16 * * *' in wf and '7 20 * * *' in wf and '37 23 * * *' in wf
    assert 'cron: "*/30 * * * *"' in wf
    tab = (ROOT / 'tabs' / 'edgelab.py').read_text()
    assert '_ag_pl.section_html(' in tab and '_ag.section_html(_ag_pat' in tab
    assert tab.index("st.subheader('Scoring by Odds Range')") < tab.index('_ag_pl.section_html(') < tab.index('_ag.section_html(_ag_pat')
    assert '_ag_pl.update' not in tab and '_ag_pl.save' not in tab       # the app only reads the log



def test_large_multibook_book_price_map_survives_storage(tmp_path):
    rec = pl.empty(DAY)
    rec['games'] = {'g': {'away': 'BOS', 'home': 'TOR', 'start': START}}
    rec['book_prices'] = {}
    rec['books'] = {f'b{i}': f'Book {i}' for i in range(16)}
    for i in range(500):
        pid = str(8470000 + i)
        rec['players'][pid] = [f'Player Number {i}', 'BOS', 'C', .12, .11, [0,.20,275], [0,.20,275,'b0',16,25,12,''], None]
        rec['book_prices'][pid] = {f'b{j}': 100+(i*31 + j*79)%1300 for j in range(16)}
    p = pl.save(rec, tmp_path)
    assert p.stat().st_size <= pl.MAX_BYTES
    assert pl.load(DAY, tmp_path)['book_prices'] == rec['book_prices']


def test_real_paper_writer_feeds_frozen_books_snapshot(tmp_path, monkeypatch):
    import books_picks_v59 as bp

    _run(tmp_path, api_key='fixture', fetch_api=lambda *_: _api_df())
    paper = _load(tmp_path)
    assert 'book_prices_z1' in json.loads(pl.path_for(DAY, tmp_path / 'snapshots' / 'paper').read_text())
    snap_path = ss.snapshot_path(DAY, tmp_path / 'snaps')
    snap = json.loads(snap_path.read_text())
    snap_path.write_text(json.dumps(dict(snap, updated_at=NOW.isoformat())))
    out = tmp_path / 'books'
    # A successful Paper scan must be sufficient; no second provider request or DK fallback.
    monkeypatch.setattr(bp.oddsc, 'load', _no_net)
    assert bp.update(NOW, tmp_path / 'snaps', out, tmp_path / 'accuracy',
                     log=lambda *_: None, paper_fetch=lambda _: paper)
    frozen = bp.load(DAY, out)
    assert bp.verify(frozen)
    assert frozen['source'] == 'PropLine · saved Paper Log scan'
    assert set(frozen['books']) == {'BetMGM', 'DraftKings', 'FanDuel'}
    assert next(row for row in frozen['top'] if row[0] == 1)[8] == {
        'FanDuel': 250, 'DraftKings': 251, 'BetMGM': 252,
    }
    start = datetime.fromisoformat(START)
    assert bp.from_paper(DAY, paper, NOW, start) is None  # at the first puck drop
    fallback = dict(paper, scans=[[at, 'espn'] for at, _ in paper['scans']])
    assert bp.from_paper(DAY, fallback, start, NOW) is None
    # Generic historical API rows do not identify the provider. Don't relabel or freeze them.
    legacy = dict(paper, scans=[[at, 'api'] for at, _ in paper['scans']])
    assert bp.from_paper(DAY, legacy, datetime.fromisoformat(START), NOW) is None


