"""Odds feed adapter (V6.8: PropLine). No credentials in output, no fabricated prices.

The module name is historical: since V6.8 every request goes to PropLine through propline_api_v68 (key from the
PROPLINE_API_KEY secret, sent only as the X-API-Key header). This file keeps the app-facing helpers the rest of the
code imports (OddsFeedError, KeyPool status, fetch_odds -> the shared quote schema) so the UI is unchanged.
"""
import team_names   # V8.4: canonical team abbreviations / names
from datetime import datetime, timezone
from hashlib import sha256
import math
import threading
import time

import pandas as pd

import propline_api_v68 as pl
from propline_api_v68 import OddsFeedError, clean_key   # noqa: F401  (re-exported for older imports)

BASE = pl.BASE
PROVIDER = pl.PROVIDER
DEFAULT_MARKETS = "player_goal_scorer_anytime"


def _items(value):
    """Provider lists may be missing or null; only dict entries are usable."""
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _valid_price(price):
    """American prices must be finite numbers outside (-100, 100); booleans are rejected."""
    if isinstance(price, bool) or not isinstance(price, (int, float)):
        return False
    if not math.isfinite(price):
        return False
    return price >= 100 or price <= -100


def split_scope(regions=None, bookmakers=None):
    """-> (None, bookmakers or None). PropLine has no regions: no bookmakers filter = every book on the plan.

    `regions` may be a cache token ``bookmakers:key,key,...`` (odds_board_v61.scope_token); anything else = all books."""
    if bookmakers and str(bookmakers).strip() and not str(bookmakers).startswith('bookmakers:'):
        keys = ','.join(p.strip() for p in str(bookmakers).split(',') if p.strip())
        return None, keys or None
    r = str(regions or '').strip()
    if r.startswith('bookmakers:'):
        keys = ','.join(p.strip() for p in r.split(':', 1)[1].split(',') if p.strip())
        return None, keys or None
    return None, None


def query_scope(regions=None, bookmakers=None):
    """{'bookmakers': ...} when a book filter is set, else {} (every book)."""
    _rg, bk = split_scope(regions, bookmakers)
    return {'bookmakers': bk} if bk else {}


def scope_credits(regions=None, bookmakers=None, markets=1):
    """PropLine bills one request per call, whatever the markets or books."""
    return 1


def _usage(response):
    return pl.usage(response)


def _credits_int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


# How long to wait before probing a key that was rejected.
EXHAUST_RETRY_SEC = 300
# Shortest pause after a 429 (burst). A daily-cap 429 waits for Retry-After, capped at MAX_QUOTA_WAIT_SEC.
BURST_RETRY_SEC = 20
MAX_QUOTA_WAIT_SEC = 3600


def _role_label(role=None):
    return 'PropLine key'


class KeyPool:
    """Process-local state for the PropLine key (one entry). Never stores or returns the key in status text.

    On 401/403 the key is 'rejected' for EXHAUST_RETRY_SEC; on 429 (or 0 remaining requests) it is 'exhausted' until
    Retry-After (at least BURST_RETRY_SEC, at most MAX_QUOTA_WAIT_SEC). While paused, no request is sent."""

    def __init__(self, entries=None, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.RLock()
        self._entries = []
        self._active = None
        if entries:
            self.set_entries(entries)

    def set_entries(self, entries):
        incoming = []
        for e in entries or []:
            value = e.get('value') if isinstance(e, dict) else (e[0] if e else '')
            value = clean_key(value)
            if not value or any(i['value'] == value for i in incoming):
                continue
            if isinstance(e, dict):
                where, name = e.get('where') or '', e.get('name') or ''
            else:
                where, name = (e[1] if len(e) > 1 else ''), (e[2] if len(e) > 2 else '')
            incoming.append({'value': value, 'where': where, 'name': name or pl.SECRET_NAME, 'role': 'propline',
                             'fp': sha256(value.encode()).hexdigest()})
        incoming = incoming[:1]   # PropLine: one key, no failover
        with self.lock:
            prev = {e['fp']: e for e in self._entries}
            built = []
            for e in incoming:
                old = prev.get(e['fp']) or {}
                built.append({**e, 'state': old.get('state', 'unused'),
                              'credits_remaining': old.get('credits_remaining'), 'credits_used': old.get('credits_used'),
                              'requests_limit': old.get('requests_limit'),
                              'http_status': old.get('http_status'), 'blocked_until': old.get('blocked_until', 0)})
            self._entries = built
            if self._active not in {e['fp'] for e in built}:
                self._active = None

    def has_keys(self):
        return bool(self._entries)

    def cache_id(self):
        fps = ','.join(e['fp'] for e in self._entries)
        return 'pool:' + sha256(fps.encode()).hexdigest() if fps else ''

    def first_value(self):
        return self._entries[0]['value'] if self._entries else ''

    def pick(self, skip=None):
        skip = set(skip or ())
        now = self.clock()
        with self.lock:
            for e in self._entries:
                if e['fp'] in skip:
                    continue
                if e['state'] in ('exhausted', 'rejected') and now < (e.get('blocked_until') or 0):
                    continue
                return e
            return None

    def paused_error(self):
        now = self.clock()
        with self.lock:
            parts, wait, code = [], None, 'quota'
            for e in self._entries:
                left = max(0, int((e.get('blocked_until') or 0) - now))
                wait = left if wait is None else min(wait, left)
                if e['state'] == 'rejected':
                    code = 'auth'
                    parts.append(f"{e['name']}: rejected by PropLine (HTTP {e.get('http_status') or '401/403'})")
                else:
                    rem = e.get('credits_remaining')
                    parts.append(f"{e['name']}: daily request limit or rate limit reached"
                                 + (f' (remaining {rem})' if rem is not None else ''))
        msg = ('The PropLine key was found but is paused after an earlier failure: ' + '; '.join(parts)
               + f'. Retrying in about {wait or 0} s.')
        return OddsFeedError(msg, code=code, status={'state': code, 'provider': PROVIDER})

    def record(self, fingerprint, usage=None, error_code=None, min_credits=0):
        usage = usage or {}
        rem = _credits_int(usage.get('requests_remaining', usage.get('credits_remaining')))
        used = usage.get('requests_used', usage.get('credits_used'))
        http = usage.get('http_status')
        retry = _credits_int(usage.get('retry_after'))
        with self.lock:
            for e in self._entries:
                if e['fp'] != fingerprint:
                    continue
                if rem is not None:
                    e['credits_remaining'] = str(rem)
                if used is not None and str(used).strip() != '':
                    e['credits_used'] = str(used).strip()
                if usage.get('requests_limit') not in (None, ''):
                    e['requests_limit'] = str(usage['requests_limit'])
                if http is not None:
                    e['http_status'] = http
                if error_code == 'auth' or http in (401, 403):
                    e['state'] = 'rejected'
                    e['blocked_until'] = self.clock() + EXHAUST_RETRY_SEC
                elif error_code == 'quota' and usage.get('provider_error') == 'budget_guard':
                    pass   # our own guard stopped the call; the key itself is fine
                elif error_code == 'quota' or http == 429 or (rem is not None and rem <= 0):
                    e['state'] = 'exhausted'
                    wait = retry if retry is not None else (BURST_RETRY_SEC if (rem is None or rem > 0) else MAX_QUOTA_WAIT_SEC)
                    e['blocked_until'] = self.clock() + min(MAX_QUOTA_WAIT_SEC, max(BURST_RETRY_SEC, wait))
                else:
                    e['state'] = 'ok'
                    e['blocked_until'] = 0
                self._active = fingerprint
                return e['state']
        return None

    def public_status(self):
        """UI rows: label, secret name, state, requests used / remaining. Never the key value."""
        with self.lock:
            return [{'role': e['role'], 'label': _role_label(e['role']), 'name': e['name'], 'state': e['state'],
                     'credits_remaining': e['credits_remaining'], 'credits_used': e['credits_used'],
                     'requests_limit': e.get('requests_limit'), 'http_status': e['http_status'],
                     'active': e['fp'] == self._active} for e in self._entries]


def key_status_text(rows):
    """Status-line fragment for KeyPool.public_status rows. No values."""
    parts = []
    for r in rows or []:
        state = r.get('state') or 'unused'
        if state == 'unused':
            detail = 'not used yet'
        elif state == 'rejected':
            detail = f"rejected (HTTP {r['http_status']})" if r.get('http_status') else 'rejected'
        else:
            bits = []
            if r.get('credits_used') is not None:
                bits.append(f"used {r['credits_used']}")
            if r.get('credits_remaining') is not None:
                bits.append(f"remaining {r['credits_remaining']}" + (f" of {r['requests_limit']}" if r.get('requests_limit') else ''))
            detail = ('requests today: ' + ', '.join(bits)) if bits else 'ok'
            if state == 'exhausted':
                detail = 'limit reached' + (f" ({', '.join(bits)})" if bits else '')
        parts.append(f"{_role_label(r.get('role'))} ({r.get('name') or pl.SECRET_NAME}): {detail}")
    return ' · '.join(parts)


def request_json(session, path, params, timeout, *, api_key=None, key_pool=None, budget=None, **_ignored):
    """GET a PropLine path (BASE-relative, e.g. '/sports/hockey_nhl/odds') with the key in the X-API-Key header.
    -> (json, usage). With a KeyPool, a paused key raises at once (no request) and the result is recorded."""
    if key_pool is not None and key_pool.has_keys():
        entry = key_pool.pick()
        if entry is None:
            raise key_pool.paused_error()
        try:
            data, use = pl.request(session, path, params, api_key=entry['value'], timeout=timeout, budget=budget)
        except OddsFeedError as exc:
            if exc.code in ('auth', 'quota'):
                key_pool.record(entry['fp'], exc.status, error_code=exc.code)
            raise
        key_pool.record(entry['fp'], use)
        return data, use
    if api_key is not None and not isinstance(api_key, str):
        raise OddsFeedError('PROPLINE_API_KEY must be a string in Streamlit secrets.', code='configuration')
    return pl.request(session, path, params, api_key=api_key, timeout=timeout, budget=budget)


def fetch_events(api_key, markets, *, regions=None, bookmakers=None, timeout=15, session=None, key_pool=None, budget=None):
    """One bulk PropLine call for every NHL game -> (normalized events, usage, scope). Raises OddsFeedError."""
    pool = key_pool if (key_pool is not None and key_pool.has_keys()) else None
    if pool is None:
        if api_key is not None and not isinstance(api_key, str):
            raise OddsFeedError('PROPLINE_API_KEY must be a string in Streamlit secrets.', code='configuration')
        if not api_key or not str(api_key).strip():
            raise OddsFeedError(pl.MISSING_KEY_MSG, code='missing_key')
    pm, back = pl.provider_markets(markets)
    scope = query_scope(regions, bookmakers)
    params = {'markets': pm, **scope}
    data, use = request_json(session, f'/sports/{pl.SPORT}/odds', params, timeout, api_key=api_key, key_pool=pool,
                             budget=budget)
    if not isinstance(data, list):
        raise OddsFeedError('Invalid event list from PropLine', code='malformed',
                            status={'state': 'malformed', 'provider': PROVIDER, **scope, **use})
    events = [pl.normalize_event(e, back) for e in data if isinstance(e, dict) and str(e.get('id') or '').strip()]
    return events, use, scope


COLUMNS = ['event_id', 'player', 'team', 'market', 'selection', 'line', 'sportsbook', 'american_odds', 'updated_at',
           'home_team', 'away_team', 'commence_time', 'source']


def ev_quote_key(row):
    """Exact quote identity for optional quote metadata; the shared DataFrame schema stays unchanged."""
    return tuple(str(row.get(k) or '') for k in ('event_id', 'player', 'sportsbook', 'american_odds', 'updated_at'))


def fetch_odds(api_key, *, regions=None, markets=DEFAULT_MARKETS, bookmakers=None, timeout=15, session=None,
               keep_event=None, event_cache=None, key_pool=None, budget=None):
    """NHL player props for every game on the slate in ONE PropLine request, in the shared quote schema.

    keep_event(event) -> bool (optional): drop events locally (no request is saved: the bulk call covers all games).
    event_cache: accepted for the QuoteCache signature; unused (no per-event requests any more).
    budget (optional propline_api_v68.Budget): daily request guard, checked before the call.
    The key is sent only as the X-API-Key header and is never stored on feed_status, warnings or errors."""
    from odds_scorers_v59 import book_player_name

    events, use, scope = fetch_events(api_key, markets, regions=regions, bookmakers=bookmakers, timeout=timeout,
                                      session=session, key_pool=key_pool, budget=budget)
    pool = key_pool if (key_pool is not None and key_pool.has_keys()) else None
    rows, warnings, attempted = [], [], 0
    ev_no_prices = {}
    quarantined = 0
    fetched_at = datetime.now(timezone.utc).isoformat()
    for event in events:
        if keep_event is not None and not keep_event(event):
            continue
        attempted += 1
        quarantined += int(event.get('quarantined_anytime_quotes') or 0)
        for book in _items(event.get('bookmakers')):
            for market in _items(book.get('markets')):
                for outcome in _items(market.get('outcomes')):
                    player = str(outcome.get('description') or '').strip()
                    if not player:
                        continue   # exclude team odds and unidentifiable props
                    # Preserve identity before flattening the provider quote. Only known NHL
                    # IDs are recognized by the two-Pettersson disambiguator.
                    if 'pettersson' in player.casefold():
                        canonical = book_player_name(player, player_id=outcome.get('player_id'))
                        if canonical in ('Elias Nils Pettersson', 'Elias Pettersson (C)'):
                            player = canonical
                    selection = str(outcome.get('name') or '').strip()
                    price = outcome.get('price')
                    if not selection or not _valid_price(price):
                        continue
                    updated = market.get('last_update') or book.get('last_update')
                    if not updated:
                        continue
                    rows.append({'event_id': str(event['id']), 'player': player, 'team': '',
                                 'market': str(market.get('key', '')), 'selection': selection,
                                 'line': str(outcome.get('point')) if outcome.get('point') is not None else '',
                                 'sportsbook': str(book.get('title') or book.get('key') or ''),
                                 'american_odds': int(price), 'updated_at': updated,
                                 'home_team': team_names.canonical_name(event.get('home_team')), 'away_team': team_names.canonical_name(event.get('away_team')),
                                 'commence_time': str(event.get('commence_time') or ''), 'source': PROVIDER})
                    no = outcome.get('no_american_odds')
                    if market.get('key') == DEFAULT_MARKETS and selection.casefold() == 'yes' and _valid_price(no):
                        k = ev_quote_key(rows[-1])
                        ev_no_prices[k] = int(no) if k not in ev_no_prices or ev_no_prices[k] == int(no) else None
    if quarantined:
        warnings.append(f'{quarantined} anomalous anytime-goal quote(s) quarantined; no price inferred.')
    frame = pd.DataFrame(rows, columns=COLUMNS)
    if ev_no_prices:
        frame.attrs['ev_no_prices'] = ev_no_prices
    n_books = int(frame['sportsbook'].nunique()) if not frame.empty else 0
    keys = pool.public_status() if pool is not None else []
    frame.attrs['feed_status'] = {
        'state': 'ok' if rows else 'empty', 'provider': PROVIDER, 'events': len(events),
        'attempted_events': attempted, 'failed_events': 0, 'event_requests': 1,
        'issues': {'quarantined_anytime_quotes': quarantined} if quarantined else {}, 'quotes': len(rows), 'fetched_at': fetched_at, 'books': n_books,
        **scope, **use, 'keys': keys, 'key_line': key_status_text(keys) if keys else '',
    }
    from frame_attrs_v79 import share_attrs   # V7.9: pandas deep-copies attrs on every derived frame; share them instead
    return share_attrs(frame), warnings


