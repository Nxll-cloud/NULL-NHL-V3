"""The multi-book board still renders a mocked PropLine feed when the slate snapshot has no games.

Live bug (2026-12-07): PROPLINE_API_KEY was set and the bulk /odds call returned quotes, but tabs/odds.py
only read np_snapshot['games']. With no snapshot for the day, every quote was dropped as
'event not on this slate' and the board showed 'No games on this slate'.
"""
from test_v68_propline import DAY, GAMES, K, NOW, R, S, slate
import odds_api_v45 as oa
import odds_board_v61 as ob


def test_games_from_quotes_builds_schedule_shaped_rows():
    f, _w = oa.fetch_odds(K, session=S(R(slate())))
    derived = ob.games_from_quotes(f)
    assert derived == [{'Game ID': 'pl-1', 'Away': 'CAR', 'Home': 'NYR',
                        'Start (UTC)': '2026-12-08T00:00:00Z', 'Status': 'FUT'}]
    # Merging onto an empty snapshot keeps the quote matchup; a real snapshot is unchanged.
    assert ob.merge_slate_games([], f) == derived
    assert ob.merge_slate_games(GAMES, f) == GAMES


def test_board_renders_multi_book_rows_when_snapshot_games_are_missing():
    f, _w = oa.fetch_odds(K, session=S(R(slate())))
    assert not f.empty and f['sportsbook'].nunique() >= 3
    # This is the live path that used to wipe the board: normalize(..., games=[], ...).
    canon, rep = ob.normalize(f, [], DAY, now=NOW)
    assert not rep.get('excluded')
    rows = ob.build_rows(canon)
    pan = next(r for r in rows if r['label'] == 'Artemi Panarin')
    assert pan['prices'] == {'FanDuel': 150, 'DraftKings': 165, 'BetMGM': 140}
    assert pan['best'] == {'DraftKings'}
    assert set(ob.books(rows)) >= {'FanDuel', 'DraftKings', 'BetMGM'}
    html = ob.table_html(rows, ob.books(rows))
    assert 'DraftKings' in html and 'FanDuel' in html and 'BetMGM' in html
    assert '✓ Best' in html and 'Artemi Panarin' in html and 'CAR @ NYR' in html
    # Same quotes with a snapshot still match the pre-fix behaviour.
    assert ob.build_rows(ob.normalize(f, GAMES, DAY, now=NOW)[0])[0]['prices'] == pan['prices']


def test_odds_tab_falls_back_to_schedule_then_quotes():
    src = open('tabs/odds.py', encoding='utf-8').read()
    # Snapshot first, then the same schedule_cached fallback Home already uses, then quote-derived games.
    snap = src.index("_obd_games=(np_snapshot or {}).get('games') or []")
    sched = src.index('schedule_cached(np_day)', snap)
    derived = src.index('_obd.games_from_quotes(_obd_quotes)', sched)
    assert snap < sched < derived
    assert "safe_section('Multi-book odds board')" in src
