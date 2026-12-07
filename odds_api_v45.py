"""Optional The Odds API v4 adapter. No credentials, no quotes; no fabricated prices."""
from datetime import datetime, timezone
from hashlib import sha256
import math
import re
import threading
import time
import requests
import pandas as pd

BASE = "https://api.the-odds-api.com/v4"
DEFAULT_MARKETS = "player_goal_scorer_anytime"

class OddsFeedError(RuntimeError):
    def __init__(self, message, code='unavailable', status=None):
        super().__init__(message)
        self.code, self.safe_message, self.status = code, message, status or {}


def _items(value):
    """Provider lists may be missing or null; only dict entries are usable."""
    return [v for v in value if isinstance(v,dict)] if isinstance(value,list) else []

def _valid_price(price):
    """American prices must be finite numbers outside (-100, 100); booleans are rejected."""
    if isinstance(price,bool) or not isinstance(price,(int,float)): return False
    if not math.isfinite(price): return False
    return price>=100 or price<=-100


def split_scope(regions='us', bookmakers=None):
    """-> (regions or None, bookmakers or None) for a The Odds API query.

    `regions` may also be a cache token ``bookmakers:key,key,...`` (from odds_board_v61.scope_token).
    An explicit bookmakers argument wins, matching the provider: if both are sent, bookmakers takes priority.
    """
    if bookmakers and str(bookmakers).strip() and not str(bookmakers).startswith('bookmakers:'):
        keys = ','.join(p.strip() for p in str(bookmakers).split(',') if p.strip())
        return None, keys or None
    r = str(regions or '').strip()
    if r.startswith('bookmakers:'):
        keys = ','.join(p.strip() for p in r.split(':', 1)[1].split(',') if p.strip())
        return None, keys or None
    return (r or 'us'), None


def query_scope(regions='us', bookmakers=None):
    """Query params that select books: either {'bookmakers': ...} or {'regions': ...}, never both."""
    rg, bk = split_scope(regions, bookmakers)
    return {'bookmakers': bk} if bk else {'regions': rg or 'us'}


def scope_credits(regions='us', bookmakers=None, markets=1):
    """Estimated usage credits: markets x regions, or markets x ceil(n_bookmakers / 10)."""
    n_m = markets if isinstance(markets, int) else len([m for m in str(markets or '').split(',') if m.strip()])
    rg, bk = split_scope(regions, bookmakers)
    n_r = ((len([x for x in bk.split(',') if x.strip()]) + 9) // 10) if bk else len([x for x in (rg or 'us').split(',') if x.strip()])
    return max(1, n_m) * max(1, n_r)


def _usage(response):
    """Credits and HTTP status from a provider response. Never includes the key or the request URL."""
    h = getattr(response, 'headers', None) or {}
    def pick(*names):
        get = h.get if hasattr(h, 'get') else lambda *_: None
        for n in names:
            v = get(n)
            if v is not None and str(v).strip() != '':
                return str(v).strip()
        return None
    return {
        'http_status': getattr(response, 'status_code', None),
        'credits_remaining': pick('x-requests-remaining', 'X-Requests-Remaining'),
        'credits_used': pick('x-requests-used', 'X-Requests-Used'),
        'credits_last': pick('x-requests-last', 'X-Requests-Last'),
    }


def _error_status(code, usage=None, **extra):
    out = dict(usage or {}, state=code, provider='The Odds API')
    out.update(extra)
    return out


_NAME_PREFIX = re.compile(r'^[A-Za-z_][\w.\-]*\s*=\s*')
_HEX32 = re.compile(r'(?<![0-9A-Za-z])[0-9a-fA-F]{32}(?![0-9A-Za-z])')


def clean_key(value):
    """Forgive a key pasted with its TOML/env syntax: ` = "abc"`, `ODDS_API_KEY="abc"`, quotes, spaces, newlines.

    Returns the bare key (or '' for non-strings/blank). A real key is never altered: only wrapping punctuation,
    a leading `NAME =` and surrounding whitespace are removed; if what remains still is not a single token but holds
    exactly one 32-hex key, that key is used.
    """
    if not isinstance(value, str):
        return ''
    s = value.strip()
    for _ in range(3):
        before = s
        s = _NAME_PREFIX.sub('', s, count=1) if _NAME_PREFIX.match(s) else s
        if s.startswith('='):
            s = s[1:]
        s = s.strip().strip('\'"`').strip()
        if s == before:
            break
    if re.search(r'\s', s):
        found = _HEX32.findall(s)
        s = found[0] if len(found) == 1 else s
    return s


def provider_detail(response):
    """(error_code, message) from The Odds API's JSON error body, or (None, None). Never echoes a key."""
    try:
        body = response.json()
    except Exception:
        return None, None
    if not isinstance(body, dict):
        return None, None
    code = body.get('error_code')
    return (str(code)[:40] if isinstance(code, str) else None), (str(body.get('message'))[:200] if body.get('message') else None)


_DETAIL_TEXT = {
    'INVALID_KEY': ' The provider says the key itself is not valid (INVALID_KEY). Save only the 32-character key in Streamlit '
                   'secrets (no "=", no extra quotes, no spaces), or generate a new key on the-odds-api.com.',
    'MISSING_KEY': ' The provider received no key (MISSING_KEY).',
    'INACTIVE_KEY': ' The provider says this key is deactivated (INACTIVE_KEY); check your Odds API account.',
    'KEY_DISABLED': ' The provider says this key is disabled; check your Odds API account.',
    'OUT_OF_USAGE_CREDITS': ' Out of Odds API credits (OUT_OF_USAGE_CREDITS); check your usage balance.',
    'EXCEEDED_FREQ_LIMIT': ' Too many requests in a short burst (EXCEEDED_FREQ_LIMIT); it retries shortly.',
    'UNKNOWN_SPORT': ' The sport key is unknown or out of season (UNKNOWN_SPORT).',
    'INVALID_MARKET': ' The market is not offered for this sport (INVALID_MARKET).',
    'INVALID_REGION': ' The region is not valid (INVALID_REGION).',
    'INVALID_BOOKMAKER': ' A bookmaker key is not valid (INVALID_BOOKMAKER).',
    'EVENT_NOT_FOUND': ' The game is no longer listed (EVENT_NOT_FOUND).',
}


def _with_detail(base, error_code):
    return base + _DETAIL_TEXT.get(error_code or '', f' Provider code: {error_code}.' if error_code else '')


def _credits_int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


# How long to wait before probing a key that was exhausted or rejected, in case credits reset.
EXHAUST_RETRY_SEC = 300
# A 429 while credits remain (or are unknown) is usually a per-second rate burst, not an empty account: retry soon.
BURST_RETRY_SEC = 20


def _role_label(role):
    if role == 'paid':
        return 'Paid key (primary)'
    if role == 'backup':
        return 'Backup key (fallback)'
    return 'Odds key'


class KeyPool:
    """Process-local rotation across The Odds API keys. Never stores status text that includes a key value.

    Try order is the order of entries (paid ODDS_API_KEY first, backup-named key last).
    On 401/403 a key is rejected; on 429, quota, or remaining <= 0 (or below the next call's cost)
    it is exhausted. The next usable key is tried for that same request. A later response whose
    headers show remaining credits clears the exhausted/rejected flag.
    """

    def __init__(self, entries=None, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.RLock()
        self._entries = []
        self._active = None
        if entries:
            self.set_entries(entries)

    def set_entries(self, entries):
        """Update the key list. State is kept for keys whose values still match (compared privately)."""
        incoming = []
        for e in entries or []:
            value = e.get('value') if isinstance(e, dict) else (e[0] if e else '')
            value = clean_key(value)
            if not value:
                continue
            if any(i['value'] == value for i in incoming):
                continue   # same key under two names (or pasted two ways) = one key
            if isinstance(e, dict):
                where, name, role = e.get('where') or '', e.get('name') or '', e.get('role') or 'only'
            else:
                where, name, role = (e[1] if len(e) > 1 else ''), (e[2] if len(e) > 2 else ''), (e[3] if len(e) > 3 else 'only')
            incoming.append({'value': value, 'where': where, 'name': name or 'ODDS_API_KEY',
                             'role': role, 'fp': sha256(value.encode()).hexdigest()})
        with self.lock:
            prev = {e['fp']: e for e in self._entries}
            built = []
            for e in incoming:
                old = prev.get(e['fp'])
                built.append({
                    **e,
                    'state': old['state'] if old else 'unused',
                    'credits_remaining': old.get('credits_remaining') if old else None,
                    'credits_used': old.get('credits_used') if old else None,
                    'http_status': old.get('http_status') if old else None,
                    'blocked_until': old.get('blocked_until', 0) if old else 0,
                })
            self._entries = built
            if self._active not in {e['fp'] for e in built}:
                self._active = None

    def has_keys(self):
        return bool(self._entries)

    def cache_id(self):
        """Non-reversible cache identity covering every key in the pool (never the values)."""
        fps = ','.join(e['fp'] for e in self._entries)
        return 'pool:' + sha256(fps.encode()).hexdigest() if fps else ''

    def first_value(self):
        return self._entries[0]['value'] if self._entries else ''

    def _usable(self, e, now, skip):
        if e['fp'] in skip:
            return False
        if e['state'] in ('exhausted', 'rejected') and now < (e.get('blocked_until') or 0):
            return False
        return True

    def paused_error(self):
        """OddsFeedError for 'keys exist but every one is paused after an earlier failure'. Names and states only,
        never values. Not a 'no key configured' error: the key was found."""
        now = self.clock()
        with self.lock:
            parts, wait, code = [], None, 'quota'
            for e in self._entries:
                left = max(0, int((e.get('blocked_until') or 0) - now))
                wait = left if wait is None else min(wait, left)
                if e['state'] == 'rejected':
                    code = 'auth'
                    parts.append(f"{e['name']}: rejected by The Odds API (HTTP {e.get('http_status') or '401/403'})")
                else:
                    rem = e.get('credits_remaining')
                    parts.append(f"{e['name']}: out of credits or rate-limited" + (f' (remaining {rem})' if rem is not None else ''))
        msg = ('The Odds API key was found but is paused after an earlier failure: ' + '; '.join(parts)
               + f'. Retrying in about {wait or 0} s.')
        return OddsFeedError(msg, code=code, status=_error_status(code))

    def pick(self, skip=None):
        skip = set(skip or ())
        now = self.clock()
        with self.lock:
            for e in self._entries:
                if self._usable(e, now, skip):
                    return e
            return None

    def record(self, fingerprint, usage=None, error_code=None, min_credits=0):
        usage = usage or {}
        rem = _credits_int(usage.get('credits_remaining'))
        used = usage.get('credits_used')
        http = usage.get('http_status')
        with self.lock:
            for e in self._entries:
                if e['fp'] != fingerprint:
                    continue
                if rem is not None:
                    e['credits_remaining'] = str(rem)
                if used is not None and str(used).strip() != '':
                    e['credits_used'] = str(used).strip()
                if http is not None:
                    e['http_status'] = http
                if error_code == 'auth' or http in (401, 403):
                    e['state'] = 'rejected'
                    e['blocked_until'] = self.clock() + EXHAUST_RETRY_SEC
                elif (error_code == 'quota' or http == 429 or (rem is not None and rem <= 0)
                      or (rem is not None and min_credits and rem < min_credits)):
                    e['state'] = 'exhausted'
                    burst = (http == 429 or error_code == 'quota') and (rem is None or rem > max(min_credits, 0))
                    e['blocked_until'] = self.clock() + (BURST_RETRY_SEC if burst else EXHAUST_RETRY_SEC)
                else:
                    e['state'] = 'ok'
                    e['blocked_until'] = 0
                    if rem is not None and rem > 0:
                        pass  # credits visible again: cleared above
                self._active = fingerprint
                return e['state']
        return None

    def public_status(self):
        """UI rows: role, label, secret name, state, credits. Never the key value."""
        with self.lock:
            active = self._active
            return [{
                'role': e['role'],
                'label': _role_label(e['role']),
                'name': e['name'],
                'state': e['state'],
                'credits_remaining': e['credits_remaining'],
                'credits_used': e['credits_used'],
                'http_status': e['http_status'],
                'active': e['fp'] == active,
            } for e in self._entries]


def key_status_text(rows):
    """Status-line fragment for KeyPool.public_status rows. No values."""
    parts = []
    rows = rows or []
    active = next((r for r in rows if r.get('active')), None)
    if active:
        parts.append(f"Active: {_role_label(active['role'])}: {active['name']}")
    for r in rows:
        label = f"{_role_label(r['role'])}: {r['name']}"
        state = r.get('state') or 'unused'
        if state == 'unused':
            detail = 'not used yet'
        elif state == 'exhausted':
            detail = 'exhausted'
        elif state == 'rejected':
            detail = 'rejected'
        else:
            bits = []
            if r.get('credits_used') is not None:
                bits.append(f"used {r['credits_used']}")
            if r.get('credits_remaining') is not None:
                bits.append(f"remaining {r['credits_remaining']}")
            detail = ', '.join(bits) if bits else 'ok'
        if state == 'exhausted' and r.get('credits_remaining') is not None:
            detail = f"exhausted, remaining {r['credits_remaining']}"
            if r.get('credits_used') is not None:
                detail += f", used {r['credits_used']}"
        elif state == 'rejected' and r.get('http_status'):
            detail = f"rejected (HTTP {r['http_status']})"
        parts.append(f"{label}: {detail}")
    return ' · '.join(parts)


def _http_error(provider, response, code, usage, scope):
    """OddsFeedError for a non-200 response: the plain text first, then the provider's own reason (no key values)."""
    ec, _msg = provider_detail(response)
    base = {'auth': f'{provider} rejected credentials or market access (401/403).',
            'quota': f'{provider} rate limit or quota reached (429).',
            'invalid': f'{provider} rejected the market or region (422).'}.get(
        code, f'{provider} returned HTTP {response.status_code}.')
    status = _error_status(code, usage, **scope)
    if ec:
        status['provider_error'] = ec
    return OddsFeedError(_with_detail(base, ec), code=code, status=status)


def request_json(session, url, params, timeout, *, api_key=None, key_pool=None, headers=None,
                 provider='The Odds API', min_credits=0, scope=None):
    """GET JSON with optional KeyPool rotation. apiKey is only sent as a query param and never returned."""
    scope = scope or {}
    usage = {}
    if key_pool is not None and key_pool.has_keys():
        tried, last = [], None
        while True:
            entry = key_pool.pick(skip=tried)
            if entry is None:
                if last is not None:
                    raise last
                raise key_pool.paused_error()
            try:
                req = {'params': {**(params or {}), 'apiKey': entry['value']}, 'timeout': timeout}
                if headers is not None:
                    req['headers'] = headers
                response = session.get(url, **req)
                usage = _usage(response)
            except requests.Timeout as exc:
                raise OddsFeedError(f'{provider} request timed out.', code='timeout',
                                    status=_error_status('timeout', usage, **scope)) from exc
            except requests.RequestException as exc:
                raise OddsFeedError(f'Could not reach {provider}.', code='network',
                                    status=_error_status('network', usage, **scope)) from exc
            code = None
            if response.status_code in (401, 403):
                code = 'auth'
            elif response.status_code == 429:
                code = 'quota'
            elif response.status_code == 422:
                code = 'invalid'
            elif response.status_code != 200:
                code = 'unavailable'
            key_pool.record(entry['fp'], usage, error_code=code,
                            min_credits=0 if code is None and response.status_code == 200 else min_credits)
            # A successful response with too few credits left is kept, then the key is marked exhausted.
            if response.status_code == 200:
                if _credits_int(usage.get('credits_remaining')) is not None and min_credits:
                    rem = _credits_int(usage.get('credits_remaining'))
                    if rem is not None and rem < min_credits:
                        key_pool.record(entry['fp'], usage, error_code=None, min_credits=min_credits)
                try:
                    return response.json(), usage
                except ValueError as exc:
                    raise OddsFeedError(f'{provider} returned malformed JSON.', code='malformed',
                                        status=_error_status('malformed', usage, **scope)) from exc
            err = _http_error(provider, response, code, usage, scope)
            other = key_pool.pick(skip=tried + [entry['fp']])
            if code in ('auth', 'quota') and other is not None:
                tried.append(entry['fp'])
                last = err
                continue
            raise err
    # Single key, no pool
    api_key = clean_key(api_key)
    if not api_key:
        raise OddsFeedError('No API key configured. Add ODDS_API_KEY (or PAID_ODDS_API_KEY) to Streamlit secrets or upload CSV.',
                            code='missing_key')
    try:
        req = {'params': {**(params or {}), 'apiKey': api_key}, 'timeout': timeout}
        if headers is not None:
            req['headers'] = headers
        response = session.get(url, **req)
        usage = _usage(response)
    except requests.Timeout as exc:
        raise OddsFeedError(f'{provider} request timed out.', code='timeout',
                            status=_error_status('timeout', usage, **scope)) from exc
    except requests.RequestException as exc:
        raise OddsFeedError(f'Could not reach {provider}.', code='network',
                            status=_error_status('network', usage, **scope)) from exc
    if response.status_code != 200:
        raise _http_error(provider, response, {401: 'auth', 403: 'auth', 429: 'quota', 422: 'invalid'}.get(
            response.status_code, 'unavailable'), usage, scope)
    try:
        return response.json(), usage
    except ValueError as exc:
        raise OddsFeedError(f'{provider} returned malformed JSON.', code='malformed',
                            status=_error_status('malformed', usage, **scope)) from exc


def fetch_odds(api_key, *, regions="us", markets=DEFAULT_MARKETS, bookmakers=None, timeout=12, session=None, keep_event=None, event_cache=None, key_pool=None):
    """Fetch available NHL event-level player props, retaining source event IDs and timestamps.

    Provider coverage depends on subscription, region, market availability, and supported bookmakers.
    keep_event(event) -> bool (V6.0, optional): skip events before their odds call (saves credits).
    Cost = markets x regions, or markets x ceil(bookmakers/10) when a bookmakers list is used (token or argument).
    The API key is sent as a query param and is never stored on feed_status, warnings, or error messages.
    key_pool (optional KeyPool): try the paid ODDS_API_KEY first, then the backup-named key, and
    retry the same request on 401/429/quota before raising.
    """
    pool = key_pool if (key_pool is not None and key_pool.has_keys()) else None
    if pool is None:
        if api_key is not None and not isinstance(api_key,str):
            raise OddsFeedError("ODDS_API_KEY must be a string in top-level Streamlit secrets.", code="configuration")
        if not api_key or not str(api_key).strip():
            raise OddsFeedError("No API key configured. Add ODDS_API_KEY (or PAID_ODDS_API_KEY) to Streamlit secrets or upload CSV.", code="missing_key")
    if not markets or any(not m.replace('_','').isalnum() for m in markets.split(',')):
        raise OddsFeedError("Invalid markets configuration")
    scope = query_scope(regions, bookmakers)
    event_cost = scope_credits(markets=markets, **scope)
    usage = {}
    s = session or requests.Session()
    def get(path, params, min_credits=0):
        nonlocal usage
        data, usage = request_json(s, BASE+path, params, timeout, api_key=api_key, key_pool=pool,
                                   provider='The Odds API', min_credits=min_credits, scope=scope)
        return data
    events=get('/sports/icehockey_nhl/events',{}, min_credits=0)
    if not isinstance(events,list):
        raise OddsFeedError('Invalid event list from provider', code='malformed',
                            status=_error_status('malformed', usage, **scope))
    rows=[]; warnings=[]; issues={}; attempted=0; failed=0; event_requests=0
    fetched_at=datetime.now(timezone.utc).isoformat()
    for event in events:
        if not isinstance(event,dict) or not isinstance(event.get('id'),str) or not event['id'].strip():
            failed+=1; issues['malformed']=issues.get('malformed',0)+1
            continue
        eid=event['id']
        if keep_event is not None and not keep_event(event): continue
        attempted+=1
        try:
            def load_event():
                nonlocal event_requests
                event_requests+=1
                return get(f'/sports/icehockey_nhl/events/{eid}/odds',{**scope,'markets':markets,'oddsFormat':'american','dateFormat':'iso'}, min_credits=event_cost)
            data=event_cache(eid,load_event) if event_cache else load_event()
        except OddsFeedError as exc:
            warnings.append(f"Event {eid}: {exc.safe_message}")
            failed+=1; issues[exc.code]=issues.get(exc.code,0)+1
            if exc.status:
                usage = {k: exc.status.get(k, usage.get(k)) for k in
                         ('http_status', 'credits_remaining', 'credits_used', 'credits_last')} or usage
            continue
        if not isinstance(data,dict):
            warnings.append(f"Event {eid}: invalid odds payload")
            failed+=1; issues['malformed']=issues.get('malformed',0)+1
            continue
        for book in _items(data.get('bookmakers')):
            for market in _items(book.get('markets')):
                for outcome in _items(market.get('outcomes')):
                    player=str(outcome.get('description') or '').strip()
                    if not player: continue # exclude team odds and unidentifiable props
                    selection=str(outcome.get('name') or '').strip()
                    price=outcome.get('price')
                    if not selection or not _valid_price(price): continue
                    updated=market.get('last_update') or book.get('last_update')
                    if not updated: continue
                    rows.append({'event_id':str(eid),'player':player,'team':'',
                        'market':str(market.get('key','')),'selection':selection,
                        'line':str(outcome.get('point')) if outcome.get('point') is not None else '',
                        'sportsbook':str(book.get('title') or book.get('key') or ''),
                        'american_odds':int(price),'updated_at':updated,
                        'home_team':str(data.get('home_team') or event.get('home_team') or ''),'away_team':str(data.get('away_team') or event.get('away_team') or ''),
                        'commence_time':str(data.get('commence_time') or event.get('commence_time') or ''),'source':'The Odds API'})
    columns=['event_id','player','team','market','selection','line','sportsbook','american_odds','updated_at','home_team','away_team','commence_time','source']
    frame=pd.DataFrame(rows,columns=columns)
    n_books = int(frame['sportsbook'].nunique()) if not frame.empty else 0
    state = 'partial' if failed else 'ok' if rows else 'empty'
    keys = pool.public_status() if pool is not None else []
    frame.attrs['feed_status']={
        'state': state, 'provider': 'The Odds API', 'events': len(events),
        'attempted_events': attempted, 'failed_events': failed, 'event_requests': event_requests,
        'issues': issues, 'quotes': len(rows), 'fetched_at': fetched_at, 'books': n_books,
        **scope, **usage,
        'keys': keys,
        'key_line': key_status_text(keys) if keys else '',
    }
    return frame,warnings
