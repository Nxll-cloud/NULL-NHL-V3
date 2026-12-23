"""Regression: Home must still load when the injury filter removes ranked players.

b31d5a2 dropped injured players from the ranked slate but kept their original 'Statistical rank' values.
The gaps made ranking_integrity_v3871.validate_statistical_ranks raise
'Statistical ranks must be unique and span 1 through player count', so safe_section replaced the whole
Home tab with 'The Home tab could not load right now.'
"""
import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

import injury_filter as injf
from player_intelligence_v54 import build_intelligence
from ranking_integrity_v3871 import validate_statistical_ranks

ROOT = Path(__file__).parent


def _inj(name, team, status='Out'):
    return {'athlete': {'displayName': name, 'team': {'abbreviation': team}}, 'status': status}


def _snapshot_rankings():
    snaps = sorted(p for p in (ROOT / 'snapshots').glob('*.json'))
    for p in reversed(snaps):
        try:
            d = json.loads(p.read_text())
        except Exception:
            continue
        rows = d.get('rankings') or []
        if len(rows) >= 20 and all('Statistical rank' in r for r in rows):
            return d['day'], rows
    pytest.skip('no snapshot with ranked rows')


def test_filtered_rankings_fail_validation_until_ranks_are_compacted():
    day, rows = _snapshot_rankings()
    by_rank = sorted(rows, key=lambda r: r['Statistical rank'])
    hurt = [by_rank[0], by_rank[3], by_rank[9]]
    idx = injf.from_payload({'injuries': [{'displayName': 'NHL', 'injuries': [_inj(r['Player'], r['Team']) for r in hurt]}]})
    filtered = injf.filter_dataframe(pd.DataFrame(rows), idx)
    assert len(filtered) == len(rows) - 3
    with pytest.raises(ValueError, match='Statistical ranks must be unique'):
        validate_statistical_ranks(filtered)
    fixed = injf.compact_statistical_ranks(filtered)
    validate_statistical_ranks(fixed)
    # Same players, same order, injured still excluded
    assert fixed['Player'].tolist() == filtered['Player'].tolist()
    assert not set(fixed['Player']) & {r['Player'] for r in hurt}
    order_before = filtered.sort_values('Statistical rank')['Player ID'].tolist()
    order_after = fixed.sort_values('Statistical rank')['Player ID'].tolist()
    assert order_before == order_after
    assert sorted(fixed['Statistical rank'].astype(int)) == list(range(1, len(fixed) + 1))
    assert fixed['Statistical rank'].dtype == filtered['Statistical rank'].dtype
    # Intelligence pipeline (Home / Research / Storylines) now builds
    assert build_intelligence(fixed, day) is not None
    # Input not mutated
    assert sorted(filtered['Statistical rank'].astype(int)) != list(range(1, len(filtered) + 1))


def test_compact_records_list_and_noop_cases():
    rows = [{'Player': 'A', 'Statistical rank': 1}, {'Player': 'C', 'Statistical rank': 3},
            {'Player': 'E', 'Statistical rank': 5}]
    out = injf.compact_statistical_ranks(rows)
    assert [r['Statistical rank'] for r in out] == [1, 2, 3]
    assert [r['Statistical rank'] for r in rows] == [1, 3, 5]
    ok = [{'Player': 'A', 'Statistical rank': 2}, {'Player': 'B', 'Statistical rank': 1}]
    assert injf.compact_statistical_ranks(ok) is ok
    dup = [{'Player': 'A', 'Statistical rank': 1}, {'Player': 'B', 'Statistical rank': 1},
           {'Player': 'C', 'Statistical rank': 4}]
    assert injf.compact_statistical_ranks(dup) is dup
    norank = [{'Player': 'A'}]
    assert injf.compact_statistical_ranks(norank) is norank
    df = pd.DataFrame({'Player': ['A', 'B'], 'Statistical rank': [1, 1]})
    assert injf.compact_statistical_ranks(df) is df
    assert injf.compact_statistical_ranks(None) is None


def test_ranked_slate_wiring_compacts_after_injury_filter():
    app_src = (ROOT / 'app.py').read_text()
    assert app_src.count("injf.compact_statistical_ranks(injf.filter_dataframe(") == 3
    assert "injf.compact_statistical_ranks(injf.filter_records(np_snapshot['rankings'],_np_injured))" in app_src
    res_src = (ROOT / 'tabs' / 'research.py').read_text()
    assert 'injf.compact_statistical_ranks(injf.filter_dataframe(_res_raw_df, _np_injured))' in res_src
    assert 'injf.compact_statistical_ranks(injf.filter_records(ranked, _np_injured))' in res_src


def test_home_tab_loads_in_apptest_with_injured_ranked_players(monkeypatch):
    from streamlit.testing.v1 import AppTest
    day, rows = _snapshot_rankings()
    by_rank = sorted(rows, key=lambda r: r['Statistical rank'])
    hurt = [by_rank[0], by_rank[2], by_rank[5]]
    idx = injf.from_payload({'injuries': [{'displayName': 'NHL', 'injuries': [_inj(r['Player'], r['Team']) for r in hurt]}]})
    monkeypatch.setattr(injf, 'current_injured', lambda *a, **k: idx)
    at = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=240)
    at.session_state['playbook_v42_date'] = date.fromisoformat(day)
    at.run()
    assert not at.exception
    alerts = [a.value for a in at.warning] + [a.value for a in at.error]
    assert not any('Home tab could not load' in str(a) for a in alerts), alerts
    md = ' '.join(str(m.value) for m in at.markdown)
    assert 'could not load' not in md
    ranked = at.session_state['signals_ranked']
    validate_statistical_ranks(ranked)
    assert not set(ranked['Player']) & {r['Player'] for r in hurt}

