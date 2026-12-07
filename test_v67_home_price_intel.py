"""Home 'Sportsbook price intelligence': real reasons, key-paste forgiveness, mocked HTTP only. Fake keys."""
import pytest
import deploy_info_v61 as di
import home_price_intel_v67 as hpi
from odds_api_v45 import KeyPool, OddsFeedError, clean_key, fetch_odds, request_json

K = 'a1b2c3d4e5f60718293a4b5c6d7e8f90'


class _R:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def json(self):
        if self._body is None:
            raise ValueError('no json')
        return self._body


class _S:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, **kw):
        self.calls.append((url, kw))
        return self.responses.pop(0)


def _err(status, code, msg='x', headers=None):
    return _R(status, {'error_code': code, 'message': msg}, headers)


def _pool(value=K):
    p = KeyPool(); p.set_entries([{'value': value, 'where': 'x', 'name': 'ODDS_API_KEY', 'role': 'only'}]); return p


def test_success():
    s = _S(_R(200, [], {'x-requests-remaining': '490', 'x-requests-used': '10'}))
    data, usage = request_json(s, 'u', {}, 5, key_pool=_pool())
    assert data == [] and usage['credits_remaining'] == '490'


def test_401_invalid_key_names_the_real_reason_and_hides_key():
    s = _S(_err(401, 'INVALID_KEY', 'API key is not valid ' + K))
    with pytest.raises(OddsFeedError) as ei:
        request_json(s, 'u', {}, 5, key_pool=_pool())
    e = ei.value
    assert e.code == 'auth' and 'INVALID_KEY' in e.safe_message and K not in e.safe_message
    assert e.status['provider_error'] == 'INVALID_KEY'
    head, detail, kind = hpi.feed_reason(e.safe_message, e.status)
    assert head == 'Key rejected' and kind == 'auth' and K not in detail


def test_429_burst_then_success_with_second_pass():
    now = [100.0]
    pool = KeyPool(clock=lambda: now[0])
    pool.set_entries([{'value': K, 'where': 'x', 'name': 'ODDS_API_KEY', 'role': 'only'}])
    s = _S(_err(429, 'EXCEEDED_FREQ_LIMIT', headers={'x-requests-remaining': '400'}))
    with pytest.raises(OddsFeedError) as ei:
        request_json(s, 'u', {}, 5, key_pool=pool)
    assert ei.value.code == 'quota' and 'EXCEEDED_FREQ_LIMIT' in ei.value.safe_message
    assert 'No API key configured' not in ei.value.safe_message
    now[0] += 25   # after the ~20 s pause the key is tried again
    s2 = _S(_R(200, [{'id': 'e'}]))
    data, _ = request_json(s2, 'u', {}, 5, key_pool=pool)
    assert data == [{'id': 'e'}]


def test_out_of_credits_message():
    s = _S(_err(401, 'OUT_OF_USAGE_CREDITS', headers={'x-requests-remaining': '0'}))
    with pytest.raises(OddsFeedError) as ei:
        request_json(s, 'u', {}, 5, key_pool=_pool())
    head, _d, kind = hpi.feed_reason(ei.value.safe_message, ei.value.status)
    assert (head, kind) == ('Out of Odds API credits', 'credits')


def test_unknown_sport_and_invalid_market_are_not_key_problems():
    s = _S(_err(404, 'UNKNOWN_SPORT'))
    with pytest.raises(OddsFeedError) as ei:
        request_json(s, 'u', {}, 5, key_pool=_pool())
    assert 'UNKNOWN_SPORT' in ei.value.safe_message
    assert hpi.feed_reason(ei.value.safe_message, ei.value.status)[2] == 'season'
    s = _S(_err(422, 'INVALID_MARKET'))
    with pytest.raises(OddsFeedError) as ei:
        request_json(s, 'u', {}, 5, key_pool=_pool())
    assert ei.value.code == 'invalid' and 'INVALID_MARKET' in ei.value.safe_message
    assert hpi.feed_reason(ei.value.safe_message, ei.value.status)[2] == 'other'


def test_empty_response_is_empty_frame_not_error():
    s = _S(_R(200, []))
    frame, warnings = fetch_odds(K, session=s, key_pool=_pool())
    assert frame.empty


def test_non_json_error_body_still_gives_plain_text():
    s = _S(_R(503, None))
    with pytest.raises(OddsFeedError) as ei:
        request_json(s, 'u', {}, 5, key_pool=_pool())
    assert ei.value.code == 'unavailable' and 'HTTP 503' in ei.value.safe_message


@pytest.mark.parametrize('raw', [f'= "{K}"', f'ODDS_API_KEY = "{K}"', f' "{K}" ', f"'{K}'\n", f'="{K}"', K])
def test_pasted_syntax_is_forgiven(raw):
    assert clean_key(raw) == K


def test_real_looking_keys_are_untouched():
    assert clean_key('k-primary-0001') == 'k-primary-0001' and clean_key(None) == '' and clean_key('  ') == ''


def test_secret_pasted_with_equals_and_quotes_resolves_and_dedupes():
    secrets = {'ODDS_API_KEY': f'= "{K}"', 'PAID_ODDS_API_KEY': K}
    entries = di.odds_key_entries(secrets, environ={})
    assert [e['value'] for e in entries] == [K] and entries[0]['role'] == 'only'
    pool = KeyPool(); pool.set_entries([{'value': f'"{K}"'}, {'value': K}])
    assert pool.first_value() == K and len(pool.public_status()) == 1


def test_single_key_path_sends_cleaned_key():
    s = _S(_R(200, []))
    request_json(s, 'u', {}, 5, api_key=f'= "{K}"')
    assert s.calls[0][1]['params']['apiKey'] == K


def test_reasons_for_timeout_rate_and_html_is_escaped_and_value_free():
    assert hpi.feed_reason('t', {'state': 'timeout'})[2] == 'timeout'
    h, d, k = hpi.feed_reason('x', {'state': 'quota', 'retry_after_seconds': 20, 'credits_remaining': '300'})
    assert k == 'rate' and '20 seconds' in d
    html = hpi.feed_error_html('<script>x</script>', {'state': 'weird'})
    assert '<script>' not in html and 'np-feed-err' in html and 'overflow-wrap' in html
