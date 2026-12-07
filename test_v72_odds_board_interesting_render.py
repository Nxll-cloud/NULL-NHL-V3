"""Regression: Interesting discrepancies must render on the real Odds tab (AppTest)."""
import json
from datetime import date

import pandas as pd
import pytest
import requests

import odds_board_v61 as ob
import propline_api_v68 as pl
from v54_testkit import run_app

# +100 vs +200 is a 16.7 pp implied-chance gap, well above the 8 pp rule, with tier-one books.
FAKE_KEY = 'test-propline-key-not-real'
HDR = {
    'X-Daily-Limit': '1000',
    'X-Daily-Used': '1',
    'X-Daily-Remaining': '999',
    'X-Daily-Reset': '0',
}


class _Resp:
    def __init__(self, payload, status=200):
        self._p, self.status_code = payload, status
        self.headers = HDR
        self.text = json.dumps(payload)

    def json(self):
        return self._p

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def _outcome(player, price):
    return {'name': '1+ Goals', 'description': player, 'point': None, 'price': price}


def _book(key, title, pairs):
    return {
        'key': key, 'title': title, 'last_update': '2026-10-22T22:00:00Z',
        'markets': [{'key': 'player_goals', 'last_update': '2026-10-22T22:00:00Z',
                     'outcomes': [_outcome(p, pr) for p, pr in pairs]}],
    }


# Matches the v54 fixture slate game NSH @ BOS so normalize keeps the quotes.
PROPLINE_SLATE = [{
    'id': 'pl-nsh-bos',
    'sport_key': 'hockey_nhl',
    'home_team': 'Boston Bruins',
    'away_team': 'Nashville Predators',
    'commence_time': '2026-10-22T23:00:00Z',
    'live': False,
    'bookmakers': [
        _book('fanduel', 'FanDuel', [('Filip Forsberg', 100), ("Ryan O'Reilly", 300)]),
        _book('draftkings', 'DraftKings', [('Filip Forsberg', 200), ("Ryan O'Reilly", 300)]),
        _book('betmgm', 'BetMGM', [('Filip Forsberg', 110), ("Ryan O'Reilly", 305)]),
    ],
}]


def _odds_html(at):
    return ' '.join(
        [h.value for t in at.tabs if 'Odds' in t.label for h in t.get('html')]
        + [m.value for t in at.tabs if 'Odds' in t.label for m in t.markdown]
    )


def _install_propline_mock(monkeypatch, payload):
    """Fake key + canned PropLine /odds response. Never uses the real key or network."""
    monkeypatch.setenv('PROPLINE_API_KEY', FAKE_KEY)
    monkeypatch.delenv('PAID_ODDS_API_KEY', raising=False)
    pl.APP_BUDGET.count = 0
    pl.APP_BUDGET.remaining = None

    def fake_session_get(self, url, params=None, headers=None, timeout=None, **kw):
        if 'api.prop-line.com' in str(url):
            # Anytime-goal board request; other PropLine paths (first-goal, sports) get an empty list.
            if '/odds' in str(url) and 'player_goals' in str((params or {}).get('markets') or ''):
                return _Resp(payload)
            return _Resp([])
        raise requests.ConnectionError('offline test')

    monkeypatch.setattr(requests.sessions.Session, 'get', fake_session_get)


def test_unit_mock_slate_qualifies():
    """Sanity: the canned payload itself meets the approved 8pp + tier-one rule."""
    import odds_api_v45 as oa
    _install = None
    f, _w = oa.fetch_odds(FAKE_KEY, session=_Sess(PROPLINE_SLATE))
    games = [{'Away': 'NSH', 'Home': 'BOS', 'Start (UTC)': '2026-10-22T23:00:00Z', 'Game ID': '2026020154'}]
    canon, _rep = ob.normalize(f, games, '2026-10-22')
    rows = ob.build_rows(canon)
    labels = [r['label'] for r in rows]
    assert 'Filip Forsberg' in labels and "Ryan O'Reilly" in labels
    hits = ob.list_interesting(rows)
    assert [i['label'] for i in hits] == ['Filip Forsberg']
    assert hits[0]['gap'] >= 0.08
    h = ob.table_html(rows, ob.books(rows))
    assert 'Interesting discrepancies' in h and 'Filip Forsberg' in h
    assert 'class="obd-spark"' in h


class _Sess:
    def __init__(self, payload):
        self.payload = payload

    def get(self, url, params=None, headers=None, timeout=None, **kw):
        return _Resp(self.payload)


def test_apptest_odds_tab_renders_interesting_discrepancies(monkeypatch, tmp_path):
    """The real Odds tab path must show the list and ⚡ on a mocked PropLine slate that should flag."""
    _install_propline_mock(monkeypatch, PROPLINE_SLATE)
    import streamlit as st
    st.cache_data.clear()
    st.cache_resource.clear()
    at = run_app(monkeypatch, tmp_path, session={'playbook_v42_date': date(2026, 10, 22)})
    assert not at.exception, at.exception
    h = _odds_html(at)
    assert 'Multi-book odds board' in h
    assert 'Filip Forsberg' in h
    assert 'Interesting discrepancies' in h
    assert 'class="obd-spark"' in h
    assert 'class="obd-int"' in h or 'aria-label="Interesting discrepancies"' in h
    assert 'Tightest consensus' in h and 'Shortest-priced favorite' in h
    assert 'Based on odds' in h and 'Outliers' in h
    # Tight / cell colours still render on the same board (O'Reilly is a tight cluster).
    assert 'obd-tightmark' in h or 'Tight' in h
    assert 'class="best"' in h

    # The Show filter must not hide the list: Tight only keeps O'Reilly (≤5pp) and
    # drops Forsberg from the grid, but Forsberg still belongs in the interesting list.
    flag = next((w for w in list(at.segmented_control) + list(at.radio)
                 if getattr(w, 'key', None) == 'v61_obd_flag'), None)
    assert flag is not None, 'Show filter widget not found'
    flag.set_value('Tight only').run()
    assert not at.exception, at.exception
    h2 = _odds_html(at)
    assert 'Interesting discrepancies' in h2 and 'Filip Forsberg' in h2
    assert 'obd-tightmark' in h2 or "Ryan O'Reilly" in h2
