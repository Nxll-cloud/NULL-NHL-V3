"""Regression tests for the cleanup: Open Ice Producer zone gate and rankings season shots."""
import dashboard_recreation as dr
import rankings
import vulnerability_advanced as va


def _advanced():
    # Five teams with complete coverage so the four-team minimum and slate average are satisfied.
    defense = {t: {'games': 6, 'expected': 6, 'iff': 30.0} for t in ('BOS', 'TOR', 'NYR', 'MTL', 'OTT')}
    defense['BOS']['iff'] = 40.0   # well above the slate average -> passes the opponent iFF gate
    return {'defense': defense}


def _run(monkeypatch, zone):
    calls = {'info': [], 'caption': []}
    monkeypatch.setattr(dr.st, 'subheader', lambda *a, **k: None)
    monkeypatch.setattr(dr.st, 'caption', lambda msg, *a, **k: calls['caption'].append(msg))
    monkeypatch.setattr(dr.st, 'info', lambda msg, *a, **k: calls['info'].append(msg))
    monkeypatch.setattr(dr.st, 'button', lambda *a, **k: False)
    monkeypatch.setattr(va, 'matchup', lambda *a, **k: zone)
    ranked = [{'Player': 'A', 'Player ID': 5, 'Team': 'TOR'}]
    games = [{'away': 'TOR', 'home': 'BOS'}]
    dr.render_producers(ranked, games, '2026-10-23', '20262027', _advanced())
    return calls


def test_producers_insufficient_zone_data_does_not_crash(monkeypatch):
    # va.matchup() returns this truthy dict (no 'ratio') when zone data is insufficient.
    calls = _run(monkeypatch, {'status': 'Insufficient data', 'reason': 'Only 3/20 tracked player attempts', 'favorable': False})
    assert any('No skaters meet' in m for m in calls['info'])


def test_producers_none_or_non_numeric_ratio_is_skipped(monkeypatch):
    for zone in ({'status': 'Neutral zone', 'zone': 'Slot', 'ratio': None}, {'ratio': 'n/a'}, None, 'bad'):
        calls = _run(monkeypatch, zone)
        assert any('No skaters meet' in m for m in calls['info']), zone


def test_producers_verified_ratio_still_passes(monkeypatch):
    calls = _run(monkeypatch, {'status': 'Favorable zone', 'zone': 'Slot', 'ratio': 1.2})
    assert any(m.startswith('1 skaters pass the matchup gates') for m in calls['caption'])
    calls = _run(monkeypatch, {'status': 'Unfavorable zone', 'zone': 'Slot', 'ratio': 0.8})
    assert any('No skaters meet' in m for m in calls['info'])


def test_rank_players_season_shots_optional_but_preserved():
    row = {'Player': 'A', 'id': 5, 'Team': 'TOR', 'Position': 'C', 'GP': 10, 'GP L5': 5, 'GP L10': 10, 'Shots L5': 10,
           'Shots L10': 20, 'Goals': 2, 'Goals L5': 1, 'Data status': 'ok'}
    missing = rankings.rank_players([row])[0]
    assert missing['Season SOG'] is None and missing['Season SOG/G'] is None
    present = rankings.rank_players([{**row, 'Shots': 25}])[0]
    assert present['Season SOG'] == 25 and present['Season SOG/G'] == 2.5
    assert present['Form Index'] == missing['Form Index']
