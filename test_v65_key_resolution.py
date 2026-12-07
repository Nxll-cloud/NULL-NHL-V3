"""Regression: key names resolve case-insensitively through the real Streamlit Secrets class, identical values under two
names give one usable key, and a paused key is never reported as 'No API key configured'. Fake values only."""
import pytest
import streamlit.config as cfg
from streamlit.runtime.secrets import Secrets

import deploy_info_v61 as di
from odds_api_v45 import KeyPool, OddsFeedError, request_json

K = 'k-primary-0001'
P = 'k-backup-0002'


@pytest.fixture
def secrets_from(tmp_path):
    old = cfg.get_option('secrets.files')

    def make(toml):
        f = tmp_path / 'secrets.toml'
        f.write_text(toml, encoding='utf-8')
        cfg.set_option('secrets.files', [str(f)])
        return Secrets()
    yield make
    cfg.set_option('secrets.files', old)


def _pool(secrets):
    pool = KeyPool()
    pool.set_entries(di.odds_key_entries(secrets, environ={}))
    return pool


CASES = [
    (f'odds_api_key="{K}"\n', [('odds_api_key', 'only')]),
    (f'ODDS_API_KEY="{K}"\n', [('ODDS_API_KEY', 'only')]),
    (f'odds_api_key="{K}"\nPAID_ODDS_API_KEY="{P}"\n', [('odds_api_key', 'paid'), ('PAID_ODDS_API_KEY', 'backup')]),
    (f'ODDS_API_KEY="{K}"\nPAID_ODDS_API_KEY="{P}"\n', [('ODDS_API_KEY', 'paid'), ('PAID_ODDS_API_KEY', 'backup')]),
    (f'paid_odds_api_key="{P}"\n', [('paid_odds_api_key', 'only')]),           # backup name alone = sole key
    (f'PAID_ODDS_API_KEY="{P}"\n', [('PAID_ODDS_API_KEY', 'only')]),
    (f'ODDS_API_KEY="{K}"\nPAID_ODDS_API_KEY="{K}"\n', [('ODDS_API_KEY', 'only')]),   # the user's real layout
    (f'odds_api_key="{K}"\nPAID_ODDS_API_KEY="{K}"\n', [('odds_api_key', 'only')]),
    (f'[general]\nodds_api_key="{K}"\n', [('[general] odds_api_key', 'only')]),
    (f'[odds]\napi_key="{K}"\n', [('[odds] api_key', 'only')]),
    (f'odds_api_key="{K}"\nFREE_ODDS_API_KEY="{P}"\n', [('odds_api_key', 'paid'), ('FREE_ODDS_API_KEY', 'backup')]),
]


@pytest.mark.parametrize('toml,expected', CASES)
def test_real_secrets_object_yields_expected_pool(secrets_from, toml, expected):
    s = secrets_from(toml)
    entries = di.odds_key_entries(s, environ={})
    assert [(e['name'], e['role']) for e in entries] == expected
    pool = _pool(s)
    assert pool.has_keys() and pool.first_value() in (K, P)
    assert pool.pick() is not None


def test_primary_first_when_two_different_keys(secrets_from):
    pool = _pool(secrets_from(f'PAID_ODDS_API_KEY="{P}"\nodds_api_key="{K}"\n'))
    assert pool.first_value() == K


class _R:
    def __init__(self, code, headers=None):
        self.status_code, self.headers = code, headers or {}

    def json(self):
        return []


class _S:
    def __init__(self, codes):
        self.codes, self.keys = list(codes), []

    def get(self, url, **kw):
        self.keys.append(kw['params']['apiKey'])
        return _R(self.codes.pop(0))


def test_single_key_after_429_is_not_reported_as_missing():
    pool = KeyPool([{'value': K, 'where': 'w', 'name': 'ODDS_API_KEY', 'role': 'only'}])
    s = _S([429, 200])
    with pytest.raises(OddsFeedError) as first:
        request_json(s, 'u', {}, 5, key_pool=pool)
    assert first.value.code == 'quota'
    with pytest.raises(OddsFeedError) as second:      # used to say 'No API key configured'
        request_json(s, 'u', {}, 5, key_pool=pool)
    assert second.value.code == 'quota'
    msg = second.value.safe_message
    assert 'No API key configured' not in msg and 'ODDS_API_KEY' in msg and 'paused' in msg and K not in msg


def test_rejected_key_message_is_accurate_and_value_free():
    pool = KeyPool([{'value': K, 'where': 'w', 'name': 'ODDS_API_KEY', 'role': 'only'}])
    s = _S([401])
    with pytest.raises(OddsFeedError):
        request_json(s, 'u', {}, 5, key_pool=pool)
    err = pool.paused_error()
    assert err.code == 'auth' and 'rejected' in err.safe_message and 'HTTP 401' in err.safe_message and K not in err.safe_message


def test_rate_burst_429_clears_in_seconds_but_empty_account_waits_longer():
    now = [0.0]
    pool = KeyPool([{'value': K, 'where': 'w', 'name': 'ODDS_API_KEY', 'role': 'only'}], clock=lambda: now[0])
    fp = pool._entries[0]['fp']
    pool.record(fp, {'http_status': 429, 'credits_remaining': '400'}, error_code='quota')
    assert pool.pick() is None
    now[0] = 25
    assert pool.pick() is not None              # burst: retried after ~20 s
    pool.record(fp, {'http_status': 429, 'credits_remaining': '0'}, error_code='quota')
    now[0] = 60
    assert pool.pick() is None                  # truly out of credits: stays paused


def test_fallback_key_used_after_primary_rejected():
    pool = KeyPool([{'value': K, 'where': 'w', 'name': 'odds_api_key', 'role': 'paid'},
                    {'value': P, 'where': 'w', 'name': 'PAID_ODDS_API_KEY', 'role': 'backup'}])
    s = _S([401, 200])
    data, _ = request_json(s, 'u', {}, 5, key_pool=pool)
    assert s.keys == [K, P] and data == []


def test_missing_key_help_lists_names_not_values(secrets_from):
    s = secrets_from(f'my_other_thing="{K}"\n[db]\nuser="{P}"\n')
    assert di.odds_key_entries(s, environ={}) == []
    text = di.missing_key_help(s, environ={})
    for n in ('ODDS_API_KEY', 'PAID_ODDS_API_KEY', 'my_other_thing', '[db] (user)'):
        assert n in text
    assert K not in text and P not in text


def test_no_secrets_file_does_not_raise(tmp_path):
    old = cfg.get_option('secrets.files')
    cfg.set_option('secrets.files', [str(tmp_path / 'nope.toml')])
    try:
        s = Secrets()
        assert di.odds_key_entries(s, environ={}) == []
        assert 'none' in di.missing_key_help(s, environ={})
    finally:
        cfg.set_option('secrets.files', old)
