"""Paid ODDS_API_KEY is tried first; PAID_ODDS_API_KEY (and other backup names) is the fallback. Values never appear in status text."""
import pandas as pd
import pytest

import deploy_info_v61 as di
import odds_api_v45 as oa
import odds_board_v61 as ob

PAID = 'k_PAID_TEST_VALUE_DO_NOT_LEAK'
FREE = 'k_FREE_TEST_VALUE_DO_NOT_LEAK'
SOLO = 'k_SOLO_TEST_VALUE_DO_NOT_LEAK'

EVENT = {'id': 'evt1', 'home_team': 'New Jersey Devils', 'away_team': 'Columbus Blue Jackets'}
ODDS_OK = {'home_team': 'New Jersey Devils', 'away_team': 'Columbus Blue Jackets',
           'commence_time': '2026-11-24T00:00:00Z',
           'bookmakers': [{'key': 'fanduel', 'title': 'FanDuel', 'markets': [
               {'key': 'player_goal_scorer_anytime', 'last_update': '2026-11-23T16:00:00Z',
                'outcomes': [{'description': 'Jack Hughes', 'name': 'Yes', 'price': 145}]}]}]}


class _R:
    def __init__(self, body, code=200, headers=None):
        self.status_code = code
        self._body = body
        self.headers = headers or {}

    def json(self):
        return self._body


class _ByKey:
    """Session whose response depends on the apiKey query param (never logged by the app)."""

    def __init__(self, plan):
        # plan[key] = list of (code, body, headers) consumed in order; last item repeats.
        self.plan = {k: list(v) for k, v in plan.items()}
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        key = (params or {}).get('apiKey')
        self.calls.append((url, key, dict(params or {})))
        items = self.plan[key]
        code, body, hdrs = items[0]
        if len(items) > 1:
            items.pop(0)
        return _R(body, code, hdrs)


def _pool(paid=PAID, backup=FREE, paid_name='ODDS_API_KEY', backup_name='PAID_ODDS_API_KEY'):
    entries = []
    if paid:
        entries.append({'value': paid, 'where': f'secrets: top-level {paid_name}', 'name': paid_name, 'role': 'paid'})
    if backup:
        entries.append({'value': backup, 'where': f'secrets: top-level {backup_name}', 'name': backup_name, 'role': 'backup'})
    if len(entries) == 1:
        entries[0]['role'] = 'only'
    return oa.KeyPool(entries)


def _hdr(remaining, used='10'):
    return {'x-requests-remaining': str(remaining), 'x-requests-used': str(used), 'x-requests-last': '3'}


def test_odds_key_entries_paid_first_then_backup():
    sec = {'ODDS_API_KEY': PAID, 'PAID_ODDS_API_KEY': FREE}
    entries = di.odds_key_entries(sec, environ={})
    assert [e['role'] for e in entries] == ['paid', 'backup']
    assert [e['name'] for e in entries] == ['ODDS_API_KEY', 'PAID_ODDS_API_KEY']
    assert [e['value'] for e in entries] == [PAID, FREE]
    # case-insensitive: odds_api_key is the same paid primary
    lower = di.odds_key_entries({'odds_api_key': PAID, 'PAID_ODDS_API_KEY': FREE}, environ={})
    assert lower[0]['role'] == 'paid' and lower[0]['name'] == 'odds_api_key' and lower[0]['value'] == PAID
    assert lower[1]['role'] == 'backup' and lower[1]['name'] == 'PAID_ODDS_API_KEY'
    # only ODDS_API_KEY still works as a single key
    only = di.odds_key_entries({'ODDS_API_KEY': PAID}, environ={})
    assert len(only) == 1 and only[0]['role'] == 'only' and only[0]['value'] == PAID
    # only a backup-named key still works
    backup_only = di.odds_key_entries({'PAID_ODDS_API_KEY': FREE}, environ={})
    assert len(backup_only) == 1 and backup_only[0]['role'] == 'only' and backup_only[0]['value'] == FREE
    assert backup_only[0]['name'] == 'PAID_ODDS_API_KEY'
    # list secret can supply the fallback key
    listed = di.odds_key_entries({'ODDS_API_KEY': PAID, 'ODDS_API_KEYS': [FREE]}, environ={})
    assert [e['role'] for e in listed] == ['paid', 'backup'] and listed[1]['value'] == FREE
    # section backup_key is the fallback
    sect = di.odds_key_entries({'odds': {'api_key': PAID, 'backup_key': FREE}}, environ={})
    assert sect[0]['role'] == 'paid' and sect[0]['name'] == '[odds] api_key' and sect[0]['value'] == PAID
    assert sect[1]['role'] == 'backup' and sect[1]['name'] == '[odds] backup_key' and sect[1]['value'] == FREE
    # existing aliases and FREE_ODDS_API_KEY still work as fallback
    alias = di.odds_key_entries({'ODDS_API_KEY': PAID, 'ODDS_API_KEY_2': FREE}, environ={})
    assert alias[1]['name'] == 'ODDS_API_KEY_2' and alias[1]['role'] == 'backup'
    free_name = di.odds_key_entries({'ODDS_API_KEY': PAID, 'FREE_ODDS_API_KEY': FREE}, environ={})
    assert free_name[1]['name'] == 'FREE_ODDS_API_KEY' and free_name[1]['role'] == 'backup'


def test_paid_key_429_then_free_key_succeeds():
    s = _ByKey({
        PAID: [(429, {}, _hdr(0, '20000'))],
        FREE: [(200, [EVENT], _hdr(900, '50')), (200, ODDS_OK, _hdr(897, '53'))],
    })
    pool = _pool()
    frame, _w = oa.fetch_odds('unused', session=s, key_pool=pool)
    assert not frame.empty and frame['player'].iloc[0] == 'Jack Hughes'
    keys_used = [c[1] for c in s.calls]
    assert keys_used[0] == PAID and FREE in keys_used and keys_used.count(PAID) == 1
    text = oa.key_status_text(pool.public_status())
    assert 'Paid key (primary): ODDS_API_KEY' in text
    assert 'Backup key (fallback): PAID_ODDS_API_KEY' in text
    assert 'exhausted' in text and 'remaining 897' in text
    assert PAID not in text and FREE not in text
    cap = ob.diag_caption(frame.attrs['feed_status'])
    assert 'Paid key (primary): ODDS_API_KEY' in cap and 'Backup key (fallback): PAID_ODDS_API_KEY' in cap
    assert PAID not in cap and FREE not in cap


def test_paid_key_401_then_free_key_succeeds():
    s = _ByKey({
        PAID: [(401, {}, {})],
        FREE: [(200, [EVENT], _hdr(800, '20')), (200, ODDS_OK, _hdr(797, '23'))],
    })
    pool = _pool()
    frame, _w = oa.fetch_odds(FREE, session=s, key_pool=pool)
    assert not frame.empty
    assert s.calls[0][1] == PAID and any(c[1] == FREE for c in s.calls)
    text = oa.key_status_text(pool.public_status())
    assert 'rejected' in text and 'Paid key (primary): ODDS_API_KEY' in text
    assert 'Backup key (fallback): PAID_ODDS_API_KEY' in text
    assert 'HTTP 401' in text
    assert PAID not in text and FREE not in text


def test_both_keys_exhausted_raises_quota():
    s = _ByKey({
        PAID: [(429, {}, _hdr(0, '20000'))],
        FREE: [(429, {}, _hdr(0, '500'))],
    })
    pool = _pool()
    with pytest.raises(oa.OddsFeedError) as ei:
        oa.fetch_odds(PAID, session=s, key_pool=pool)
    assert ei.value.code == 'quota'
    assert PAID not in ei.value.safe_message and FREE not in str(ei.value)
    text = oa.key_status_text(pool.public_status())
    assert text.count('exhausted') == 2
    assert PAID not in text and FREE not in text


def test_single_key_used_as_before():
    s = _ByKey({SOLO: [(200, [EVENT], _hdr(50, '5')), (200, ODDS_OK, _hdr(47, '8'))]})
    # no pool: original single-key path
    frame, _w = oa.fetch_odds(SOLO, session=s)
    assert not frame.empty
    cap = ob.diag_caption(frame.attrs['feed_status'], key_where='secrets: top-level ODDS_API_KEY')
    assert 'key from secrets: top-level ODDS_API_KEY' in cap
    assert 'Paid key (primary)' not in cap and 'Backup key (fallback)' not in cap
    assert SOLO not in cap
    # pool with only one key also works (only the backup-named key)
    s2 = _ByKey({SOLO: [(200, [EVENT], _hdr(50, '5')), (200, ODDS_OK, _hdr(47, '8'))]})
    pool = _pool(paid=None, backup=SOLO, backup_name='PAID_ODDS_API_KEY')
    frame2, _w = oa.fetch_odds(SOLO, session=s2, key_pool=pool)
    assert not frame2.empty
    text = oa.key_status_text(pool.public_status())
    assert 'Odds key: PAID_ODDS_API_KEY' in text
    assert 'Paid key (primary)' not in text and 'Backup key (fallback)' not in text
    assert SOLO not in text
    assert [c[1] for c in s2.calls] == [SOLO, SOLO]


def test_remaining_near_zero_switches_to_free_key():
    # Paid key answers the events list with remaining 0, so event odds must use the backup key.
    s = _ByKey({
        PAID: [(200, [EVENT], _hdr(0, '20000'))],
        FREE: [(200, ODDS_OK, _hdr(100, '3'))],
    })
    pool = _pool()
    frame, _w = oa.fetch_odds(PAID, session=s, key_pool=pool)
    assert not frame.empty
    assert s.calls[0][1] == PAID and all(c[1] == FREE for c in s.calls[1:])
    text = oa.key_status_text(pool.public_status())
    assert 'exhausted' in text and 'Backup key (fallback): PAID_ODDS_API_KEY' in text
    assert PAID not in text and FREE not in text


def test_credits_reset_when_headers_show_remaining():
    clock = {'t': 0}
    pool = oa.KeyPool(clock=lambda: clock['t'])
    pool.set_entries([
        {'value': PAID, 'where': 'secrets: top-level ODDS_API_KEY', 'name': 'ODDS_API_KEY', 'role': 'paid'},
        {'value': FREE, 'where': 'secrets: top-level PAID_ODDS_API_KEY', 'name': 'PAID_ODDS_API_KEY', 'role': 'backup'},
    ])
    paid_fp = pool._entries[0]['fp']
    pool.record(paid_fp, {'http_status': 429, 'credits_remaining': '0', 'credits_used': '20000'}, error_code='quota')
    assert pool.public_status()[0]['state'] == 'exhausted'
    assert pool.pick()['value'] == FREE          # paid is blocked
    clock['t'] += oa.EXHAUST_RETRY_SEC + 1
    # After the cooldown, a later response with remaining credits clears the flag.
    probe = pool.pick()
    assert probe['value'] == PAID
    pool.record(paid_fp, {'http_status': 200, 'credits_remaining': '500', 'credits_used': '100'})
    assert pool.public_status()[0]['state'] == 'ok'
    assert pool.public_status()[0]['credits_remaining'] == '500'


def test_game_lines_use_paid_key_first():
    bulk = [{'id': 'evt1', 'home_team': 'New Jersey Devils', 'away_team': 'Columbus Blue Jackets',
             'commence_time': '2026-11-24T00:00:00Z',
             'bookmakers': [{'key': 'fanduel', 'title': 'FanDuel', 'markets': [
                 {'key': 'h2h', 'last_update': '2026-11-23T16:00:00Z',
                  'outcomes': [{'name': 'New Jersey Devils', 'price': -140},
                               {'name': 'Columbus Blue Jackets', 'price': 120}]}]}]}]
    s = _ByKey({PAID: [(429, {}, _hdr(0, '1'))], FREE: [(200, bulk, _hdr(40, '8'))]})
    pool = _pool()
    frame, _w = ob.fetch_game_lines(PAID, session=s, key_pool=pool, regions='us')
    assert not frame.empty and s.calls[0][1] == PAID and s.calls[1][1] == FREE
    text = oa.key_status_text(frame.attrs['feed_status']['keys'])
    assert 'Paid key (primary): ODDS_API_KEY' in text and 'exhausted' in text
    assert PAID not in text and FREE not in text


def test_public_status_and_caption_never_contain_values():
    pool = _pool()
    pool.record(pool._entries[0]['fp'], {'http_status': 200, 'credits_remaining': '12', 'credits_used': '3'})
    blob = str(pool.public_status()) + oa.key_status_text(pool.public_status())
    cap = ob.diag_caption({'state': 'ok', 'provider': 'The Odds API', 'http_status': 200, 'quotes': 1, 'books': 1,
                           'keys': pool.public_status(), 'key_line': oa.key_status_text(pool.public_status())})
    for v in (PAID, FREE, 'apiKey='):
        assert v not in blob and v not in cap
