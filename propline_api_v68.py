"""V6.8 PropLine client (https://prop-line.com): the app's ONE odds provider.

Everything that used to call The Odds API (anytime-goal props, first-goal props, game lines, the multi-book board,
Home price gap / price intelligence, EdgeLab prices, the paper log and the first-goal workflow log) goes through this
module. Docs: https://prop-line.com/llms-full.txt (the response format is Odds-API-compatible JSON).

Auth: the key from the Streamlit secret PROPLINE_API_KEY (any capitalisation; a [propline] section or the
PROPLINE_API_KEY environment variable also work) is sent ONLY as the HTTP header ``X-API-Key``. It is never put in a
URL or query string, never logged, never stored in a status dict, cache identity (only a sha256 fingerprint) or error.

Calls (free tier = 1,000 requests per UTC day; quota resets 00:00 UTC = 7 PM ET in winter):
  * GET /v1/sports                         sports list (cached for hours by the app)
  * GET /v1/sports/hockey_nhl/odds?markets=...   EVERY game on the slate in ONE request, player props included
    (``player_goals`` = anytime goal, ``player_first_goal``, ``h2h,spreads,totals``). No per-event fan-out.
Usage: every authenticated response carries X-Daily-Limit / X-Daily-Used / X-Daily-Remaining / X-Daily-Reset (plus
RateLimit-* spellings); they feed the status line and the daily budget guard.
Errors (``detail`` is an object with a stable ``error`` code): 401 missing_api_key / invalid_api_key, 403
upgrade_required, 404 unknown_sport, 429 burst_limit_exceeded / daily_limit_exceeded (Retry-After), 503 concurrency.

Schema mapping to the app's internal quote schema (odds_board_v61.COLUMNS, built by odds_api_v45.fetch_odds and
odds_board_v61.fetch_game_lines): PropLine market keys are renamed back to the app's internal keys (player_goals ->
player_goal_scorer_anytime, player_first_goal -> player_goal_scorer_first) and the three documented player-prop
outcome shapes (Over 0.5 / "1+ Goals" rung / YES-only list with the player as name) all become
{name: 'Yes', description: player, point: None}. Matching Under 0.5 / No prices are retained as metadata on the
same Yes quote for EV research only. Standalone No legs and other rungs remain excluded from the Odds board.
"""
from __future__ import annotations

from data_quality_v89 import quarantine_anytime_quotes
import team_names   # V8.4: canonical team abbreviations / names
from collections.abc import Mapping
from datetime import datetime, timezone
import json
import math
import os
import re
import threading
import time
from pathlib import Path

import requests

BASE = 'https://api.prop-line.com/v1'
SPORT = 'hockey_nhl'
PROVIDER = 'PropLine'
SECRET_NAME = 'PROPLINE_API_KEY'
KEY_NAMES = ('PROPLINE_API_KEY', 'PROP_LINE_API_KEY', 'PROPLINE_KEY', 'PROPLINEAPI_KEY')
SECTION_NAMES = ('PROPLINE', 'PROP_LINE', 'PROPLINE_API')
SECTION_KEYS = ('PROPLINE_API_KEY', 'API_KEY', 'KEY', 'APIKEY')
FREE_DAILY_LIMIT = 1000
UA = {'User-Agent': 'NULL-NHL-V3/6.8 (+propline)', 'Accept': 'application/json'}
MISSING_KEY_MSG = ('No PropLine key configured. Add PROPLINE_API_KEY to Streamlit secrets (or upload a CSV in Odds); '
                   'get a free key at prop-line.com.')

# internal (app) market key -> PropLine market key
MARKET_MAP = {
    'player_goal_scorer_anytime': 'player_goals',
    'player_goal_scorer_first': 'player_first_goal',
    'player_shots_on_goal': 'player_shots_on_goal',
    'player_points': 'player_points',
    'player_assists': 'player_assists',
    'h2h': 'h2h', 'spreads': 'spreads', 'totals': 'totals',
}
YES_MARKETS = ('player_goal_scorer_anytime', 'player_goal_scorer_first')
GAME_LINE_MARKETS = ('h2h', 'spreads', 'totals')
# DFS pick'em books: not bettable two-way prices (PropLine docs: never compare them with sportsbook prices).
DFS_BOOKS = frozenset({'prizepicks', 'underdog', 'sleeper', 'dabble', 'parlayplay', 'pick6', 'betr_picks',
                       'chalkboard', 'boom', 'owlsinsight_dfs'})
_RUNG = re.compile(r'^\s*(\d+)\s*\+')
_NO_SCORER = re.compile(r'\bno\s+(goal|scorer|goalscorer)|\bnone\b', re.I)


class OddsFeedError(RuntimeError):
    """Feed error with a stable ``code`` and a ``safe_message`` that never contains a key."""

    def __init__(self, message, code='unavailable', status=None):
        super().__init__(message)
        self.code, self.safe_message, self.status = code, message, status or {}


# ------------------------------------------------------------------ key lookup

_NAME_PREFIX = re.compile(r'^[A-Za-z_][\w.\-]*\s*=\s*')
_HEX32 = re.compile(r'(?<![0-9A-Za-z])[0-9a-fA-F]{32}(?![0-9A-Za-z])')


def clean_key(value):
    """Forgive a key pasted with TOML/env syntax (`PROPLINE_API_KEY = "abc"`, quotes, spaces). '' for non-strings."""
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


def _items(m):
    try:
        return list(m.items())
    except Exception:   # st.secrets raises when no secrets file exists
        return []


def _norm(k):
    return str(k).strip().upper().replace('-', '_').replace(' ', '_')


def find_key(secrets=None, environ=None):
    """-> (value, where). PROPLINE_API_KEY at top level (any capitalisation), then a [propline] section, then any
    section holding PROPLINE_API_KEY, then the PROPLINE_API_KEY environment variable. `where` names the location only.
    A non-string top-level value is returned as-is so the caller can report a configuration error."""
    environ = os.environ if environ is None else environ
    top = _items(secrets) if secrets is not None else []
    for k, v in top:
        if _norm(k) == SECRET_NAME:
            if not isinstance(v, str):
                return v, f'secrets: top-level {k}'
            if clean_key(v):
                return clean_key(v), f'secrets: top-level {k}'
    for k, v in top:
        if _norm(k) in KEY_NAMES and isinstance(v, str) and clean_key(v):
            return clean_key(v), f'secrets: top-level {k}'
    for k, v in top:
        if isinstance(v, Mapping) and _norm(k) in SECTION_NAMES:
            for sk, sv in _items(v):
                if _norm(sk) in SECTION_KEYS + KEY_NAMES and isinstance(sv, str) and clean_key(sv):
                    return clean_key(sv), f'secrets: [{k}] {sk}'
    for k, v in top:
        if isinstance(v, Mapping):
            for sk, sv in _items(v):
                if _norm(sk) in KEY_NAMES and isinstance(sv, str) and clean_key(sv):
                    return clean_key(sv), f'secrets: [{k}] {sk}'
    for name in KEY_NAMES:
        v = environ.get(name) if hasattr(environ, 'get') else None
        if isinstance(v, str) and clean_key(v):
            return clean_key(v), f'environment: {name}'
    return '', None


def secret_name(where):
    """'secrets: top-level PROPLINE_API_KEY' -> 'PROPLINE_API_KEY'. Never a value."""
    if not where:
        return ''
    for prefix in ('secrets: top-level ', 'environment: ', 'secrets: '):
        if where.startswith(prefix):
            return where[len(prefix):]
    return where


def key_entries(secrets=None, environ=None):
    """[{'value', 'where', 'name', 'role': 'propline'}] (empty when no key). One key: PropLine has no failover."""
    value, where = find_key(secrets, environ)
    value = clean_key(value) if isinstance(value, str) else ''
    if not value:
        return []
    return [{'value': value, 'where': where, 'name': secret_name(where) or SECRET_NAME, 'role': 'propline'}]


def missing_key_help(secrets=None, environ=None):
    """'No key' help listing recognised names and the secret NAMES present (never values)."""
    environ = os.environ if environ is None else environ
    present = []
    for k, v in (_items(secrets) if secrets is not None else []):
        present.append(f'[{k}] (' + ', '.join(str(sk) for sk, _ in _items(v)) + ')' if isinstance(v, Mapping) else str(k))
    env_hits = [n for n in KEY_NAMES if isinstance(environ.get(n), str) and environ.get(n).strip()]
    return ('No PropLine key found. Add PROPLINE_API_KEY (any capitalisation) at the top level of Streamlit secrets, '
            'e.g. PROPLINE_API_KEY = "yourkey". Secret names present in this app: '
            + (', '.join(present) if present else 'none') + '. Environment variables: '
            + (', '.join(env_hits) if env_hits else 'none') + '.')


# ------------------------------------------------------------------ usage headers

def _header(h, *names):
    get = h.get if hasattr(h, 'get') else (lambda *_: None)
    for n in names:
        v = get(n)
        if v is None and isinstance(h, dict):
            low = {str(k).lower(): val for k, val in h.items()}
            v = low.get(n.lower())
        if v is not None and str(v).strip() != '':
            return str(v).strip()
    return None


def _int(v):
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return None


def usage(response):
    """Daily request quota from a PropLine response's headers. Never includes the key or the URL.

    credits_used / credits_remaining are kept as aliases of requests_used / requests_remaining so older status code
    paths keep working; on PropLine one request = one unit, whatever the markets or books."""
    h = getattr(response, 'headers', None) or {}
    used = _header(h, 'X-Daily-Used')
    remaining = _header(h, 'X-Daily-Remaining', 'RateLimit-Remaining', 'X-RateLimit-Remaining')
    limit = _header(h, 'X-Daily-Limit', 'RateLimit-Limit', 'X-RateLimit-Limit')
    out = {
        'http_status': getattr(response, 'status_code', None),
        'requests_used': used, 'requests_remaining': remaining, 'requests_limit': limit,
        'requests_reset': _header(h, 'X-Daily-Reset', 'X-RateLimit-Reset'),
        'credits_used': used, 'credits_remaining': remaining,
    }
    ra = _int(_header(h, 'Retry-After'))
    if ra is not None:
        out['retry_after'] = ra
    return out


def usage_text(status):
    """'requests today: used 12, remaining 988 of 1000' or ''."""
    st = status or {}
    used = st.get('requests_used', st.get('credits_used'))
    rem = st.get('requests_remaining', st.get('credits_remaining'))
    lim = st.get('requests_limit')
    bits = []
    if used not in (None, ''):
        bits.append(f'used {used}')
    if rem not in (None, ''):
        bits.append(f'remaining {rem}' + (f' of {lim}' if lim not in (None, '') else ''))
    return ('requests today: ' + ', '.join(bits)) if bits else ''


# ------------------------------------------------------------------ daily budget guard

def _utc_day(ts=None):
    return datetime.fromtimestamp(ts if ts is not None else time.time(), timezone.utc).date().isoformat()


class Budget:
    """Daily request guard, per UTC day (PropLine's quota day).

    * cap: at most this many requests from THIS caller per UTC day (process-local for the app; file-backed for the
      GitHub workflow, see WorkflowBudget).
    * reserve: stop when the provider's own X-Daily-Remaining (shared by every caller of the key) would drop below
      this, leaving room for the other caller (app vs workflow).
    check() raises OddsFeedError(code='quota', provider_error='budget_guard') BEFORE a request is sent."""

    def __init__(self, cap=600, reserve=150, clock=time.time):
        self.cap, self.reserve, self.clock = int(cap), int(reserve), clock
        self.lock = threading.RLock()
        self.day, self.count, self.remaining, self.limit = _utc_day(clock()), 0, None, None

    def _roll(self):
        today = _utc_day(self.clock())
        if today != self.day:
            self.day, self.count, self.remaining = today, 0, None

    def check(self, n=1):
        with self.lock:
            self._roll()
            if self.cap and self.count + n > self.cap:
                raise self._error(f'the app\u2019s daily PropLine budget ({self.cap} requests per UTC day) is used up')
            if self.remaining is not None and self.remaining - n < self.reserve:
                raise self._error(f'only {self.remaining} PropLine requests are left today; the last {self.reserve} '
                                  'are kept in reserve')

    def _error(self, why):
        return OddsFeedError(f'PropLine calls paused: {why}. Prices come back after the quota resets at 00:00 UTC '
                             '(7 PM ET; 8 PM ET in summer).', code='quota',
                             status={'state': 'quota', 'provider': PROVIDER, 'provider_error': 'budget_guard',
                                     'requests_remaining': self.remaining, 'budget_used': self.count,
                                     'budget_cap': self.cap})

    def note(self, use=None):
        """Count one sent request and learn the provider's remaining quota from its headers."""
        with self.lock:
            self._roll()
            self.count += 1
            rem = _int((use or {}).get('requests_remaining'))
            if rem is not None:
                self.remaining = rem
            lim = _int((use or {}).get('requests_limit'))
            if lim is not None:
                self.limit = lim

    def snapshot(self):
        with self.lock:
            self._roll()
            return {'day': self.day, 'used': self.count, 'cap': self.cap, 'reserve': self.reserve,
                    'remaining': self.remaining, 'limit': self.limit}


class WorkflowBudget(Budget):
    """Budget persisted in a small JSON file (snapshots/propline/budget.json, committed by the workflow with the
    other snapshots), so the */30 cron and the extra crons share one daily count across runs."""

    def __init__(self, path=None, cap=None, reserve=None, clock=time.time):
        cap = cap if cap is not None else _int(os.environ.get('PROPLINE_WORKFLOW_DAILY_CAP')) or 250
        reserve = reserve if reserve is not None else _int(os.environ.get('PROPLINE_WORKFLOW_RESERVE')) or 100
        super().__init__(cap=cap, reserve=reserve, clock=clock)
        here = Path(__file__).resolve().parent
        self.path = Path(path or os.environ.get('PROPLINE_BUDGET_FILE') or here / 'snapshots' / 'propline' / 'budget.json')
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict) and data.get('day') == self.day:
            self.count = _int(data.get('used')) or 0
            self.remaining = _int(data.get('remaining'))
            self.limit = _int(data.get('limit'))

    def note(self, use=None):
        super().note(use)
        self.save()

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            snap = self.snapshot()
            self.path.write_text(json.dumps({'day': snap['day'], 'used': snap['used'], 'remaining': snap['remaining'],
                                             'limit': snap['limit']}, sort_keys=True) + '\n', encoding='utf-8')
        except OSError:
            pass


def _env_int(name, default):
    v = _int(os.environ.get(name))
    return v if v is not None and v >= 0 else default


# Shared by every Streamlit session in this server process (module state survives reruns).
APP_BUDGET = Budget(cap=_env_int('PROPLINE_APP_DAILY_CAP', 600), reserve=_env_int('PROPLINE_APP_RESERVE', 150))


# ------------------------------------------------------------------ transport

def _detail(response):
    """(error_code, message, retry_after_seconds) from PropLine's JSON error body. Never echoes a key."""
    try:
        body = response.json()
    except Exception:
        return None, None, None
    d = body.get('detail') if isinstance(body, dict) else None
    if isinstance(d, dict):
        code = d.get('error')
        msg = d.get('message')
        ra = _int(d.get('retry_after_seconds'))
        return (str(code)[:40] if isinstance(code, str) else None), (str(msg)[:200] if msg else None), ra
    if isinstance(d, str):
        return None, d[:200], None
    if isinstance(body, dict) and isinstance(body.get('error'), str):
        return body['error'][:40], (str(body.get('message'))[:200] if body.get('message') else None), None
    return None, None, None


_DETAIL_TEXT = {
    'missing_api_key': ' PropLine received no key (missing_api_key). Add PROPLINE_API_KEY to Streamlit secrets.',
    'invalid_api_key': ' PropLine says the key is not valid (invalid_api_key). Save only the key itself as '
                       'PROPLINE_API_KEY in Streamlit secrets (no extra quotes or spaces), or get a new key at prop-line.com.',
    'upgrade_required': ' This PropLine feature needs a paid plan (upgrade_required).',
    'burst_limit_exceeded': ' Too many PropLine requests in a short burst (burst_limit_exceeded); it retries shortly.',
    'daily_limit_exceeded': ' The PropLine daily request limit is used up (daily_limit_exceeded); it resets at 00:00 UTC (7 PM ET).',
    'unknown_sport': ' PropLine does not list this sport key (unknown_sport).',
}


def _key_safe(text, key):
    t = str(text or '')
    return t.replace(key, '[key]') if key else t


def request(session, path, params=None, *, api_key, timeout=12, budget=None):
    """GET BASE+path with the key in the X-API-Key header only. -> (json, usage). Raises OddsFeedError."""
    key = clean_key(api_key) if isinstance(api_key, str) else ''
    if api_key is not None and not isinstance(api_key, str):
        raise OddsFeedError('PROPLINE_API_KEY must be a string in Streamlit secrets.', code='configuration')
    if not key:
        raise OddsFeedError(MISSING_KEY_MSG, code='missing_key')
    if budget is not None:
        budget.check()
    clean = {k: v for k, v in (params or {}).items()
             if v is not None and str(k).lower().replace('_', '') not in ('apikey', 'key')}
    s = session or requests.Session()
    use = {}
    try:
        r = s.get(BASE + path, params=clean, headers={**UA, 'X-API-Key': key}, timeout=timeout)
        use = usage(r)
    except requests.Timeout:
        raise OddsFeedError('PropLine request timed out.', code='timeout',
                            status={'state': 'timeout', 'provider': PROVIDER}) from None
    except requests.RequestException:
        raise OddsFeedError('Could not reach PropLine.', code='network',
                            status={'state': 'network', 'provider': PROVIDER}) from None
    if budget is not None:
        budget.note(use)
    code_http = getattr(r, 'status_code', None)
    if code_http == 200:
        try:
            return r.json(), use
        except ValueError:
            raise OddsFeedError('PropLine returned malformed JSON.', code='malformed',
                                status={'state': 'malformed', 'provider': PROVIDER, **use}) from None
    ec, msg, ra = _detail(r)
    if ra is not None and use.get('retry_after') is None:
        use['retry_after'] = ra
    if code_http in (401, 403):
        code = 'auth'
        base = ('PropLine rejected the key (401).' if code_http == 401
                else 'PropLine says this needs a paid plan (403).')
    elif code_http == 429:
        code = 'quota'
        base = 'PropLine rate limit or daily quota reached (429).'
    elif code_http == 404:
        code = 'invalid'
        base = 'PropLine does not list this sport or game (404).'
    elif code_http == 422:
        code = 'invalid'
        base = 'PropLine rejected the request parameters (422).'
    else:
        code = 'unavailable'
        base = f'PropLine returned HTTP {code_http}.'
    text = base + _DETAIL_TEXT.get(ec or '', f' Provider code: {ec}.' if ec else '')
    status = {'state': code, 'provider': PROVIDER, **use}
    if ec:
        status['provider_error'] = ec
    raise OddsFeedError(_key_safe(text, key), code=code, status=status)


# ------------------------------------------------------------------ endpoints

def fetch_sports(api_key, *, session=None, timeout=12, budget=None):
    """GET /v1/sports -> ([{'key','title','active'}], usage). One request; the app caches it for hours."""
    data, use = request(session, '/sports', None, api_key=api_key, timeout=timeout, budget=budget)
    if not isinstance(data, list):
        raise OddsFeedError('Invalid sports list from PropLine', code='malformed',
                            status={'state': 'malformed', 'provider': PROVIDER, **use})
    out = [{'key': str(s.get('key')), 'title': str(s.get('title') or s.get('key')), 'active': bool(s.get('active', True))}
           for s in data if isinstance(s, dict) and s.get('key')]
    return out, use


def provider_markets(markets):
    """'player_goal_scorer_anytime,h2h' -> ('player_goals,h2h', {'player_goals': 'player_goal_scorer_anytime', ...})."""
    req, back = [], {}
    for m in [p.strip() for p in str(markets or '').split(',') if p.strip()]:
        if not m.replace('_', '').isalnum():
            raise OddsFeedError('Invalid markets configuration', code='invalid')
        pm = MARKET_MAP.get(m, m)
        if pm not in back:
            req.append(pm)
            back[pm] = m
    if not req:
        raise OddsFeedError('Invalid markets configuration', code='invalid')
    return ','.join(req), back


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def yes_outcome(outcome):
    """One PropLine anytime / first-goal outcome -> (player, price) for the YES side, or None.

    Shapes (PropLine docs, OutcomeOut.name): (1) two-way Over/Under or Yes/No with the player in description and the line
    in point: only Over 0.5 (or Yes) counts; (2) "1+ Goals" rung, player in description, point null; (3) YES-only list
    where name is the player (usually equal to description)."""
    if not isinstance(outcome, dict):
        return None
    name = str(outcome.get('name') or '').strip()
    desc = str(outcome.get('description') or '').strip()
    point = _num(outcome.get('point'))
    low = name.casefold()
    if low in ('under', 'no'):
        return None
    if low in ('over', 'yes'):
        if not desc or (low == 'over' and point is not None and point != 0.5) or (low == 'yes' and point not in (None, 0.5)):
            return None
        return desc, outcome.get('price')
    m = _RUNG.match(name)
    if m:
        return (desc, outcome.get('price')) if desc and m.group(1) == '1' else None
    player = desc or name
    if not player or _NO_SCORER.search(player) or (point is not None and point != 0.5):
        return None
    return player, outcome.get('price')


def _keep_line_market(market):
    if market.get('period') or market.get('team') or market.get('suspended_at'):
        return False
    return str(market.get('line_type') or 'main') == 'main'


def paired_no_price(yes, outcomes, player):
    """Only pair a unique complementary quote from the same bookmaker and market."""
    found = []
    for no in outcomes:
        if not isinstance(no, dict) or no.get('suspended_at'):
            continue
        side = str(no.get('name') or '').strip().casefold()
        point = _num(no.get('point'))
        if not ((side == 'under' and point == 0.5) or (side == 'no' and point in (None, 0.5))):
            continue
        if str(no.get('description') or '').strip().casefold() != player.casefold():
            continue
        if any(yes.get(k) and no.get(k) and str(yes[k]).casefold() != str(no[k]).casefold()
               for k in ('player_id', 'player_team', 'last_update', 'updated_at')):
            continue
        if str(no.get('line_type') or 'main') != 'main':
            continue
        price = _num(no.get('price'))
        if price is not None and abs(price) >= 100:
            found.append(price)
    return int(found[0]) if found and len(set(found)) == 1 else None


def normalize_event(event, back):
    """PropLine event -> Odds-API-shaped event holding only requested markets, keyed by the app's market names."""
    out_books = []
    for book in (event.get('bookmakers') or []):
        if not isinstance(book, dict) or str(book.get('key') or '').lower() in DFS_BOOKS:
            continue
        markets = []
        seen = set()
        for market in (book.get('markets') or []):
            if not isinstance(market, dict):
                continue
            internal = back.get(str(market.get('key') or ''))
            if not internal:
                continue
            if internal in GAME_LINE_MARKETS:
                if not _keep_line_market(market):
                    continue
                outs = [dict(o) for o in (market.get('outcomes') or [])
                        if isinstance(o, dict) and str(o.get('line_type') or 'main') == 'main']
            elif internal in YES_MARKETS:
                if market.get('period') or market.get('suspended_at'):
                    continue
                outs = []
                for o in (market.get('outcomes') or []):
                    got = yes_outcome(o)
                    if not got or (internal, got[0].casefold()) in seen:
                        continue
                    seen.add((internal, got[0].casefold()))
                    quote = {'name': 'Yes', 'description': got[0], 'price': got[1], 'point': None,
                             'player_team': o.get('player_team'), 'player_id': o.get('player_id')}
                    if internal == 'player_goal_scorer_anytime' and _keep_line_market(market) and not o.get('suspended_at') and str(o.get('line_type') or 'main') == 'main':
                        no = paired_no_price(o, market.get('outcomes') or [], got[0])
                        if no is not None:
                            quote['no_american_odds'] = no
                    outs.append(quote)
            else:
                if market.get('period') or market.get('suspended_at'):
                    continue
                outs = [dict(o) for o in (market.get('outcomes') or []) if isinstance(o, dict)]
            if outs:
                markets.append({'key': internal, 'last_update': market.get('last_update') or book.get('last_update'),
                                'outcomes': outs})
        if markets:
            out_books.append({'key': book.get('key'), 'title': book.get('title') or book.get('key'),
                              'last_update': book.get('last_update'), 'markets': markets})
    quarantined = quarantine_anytime_quotes(out_books)
    return {'quarantined_anytime_quotes': quarantined, 'id': str(event.get('id') or ''), 'sport_key': event.get('sport_key') or SPORT,
            'home_team': team_names.canonical_name(event.get('home_team')), 'away_team': team_names.canonical_name(event.get('away_team')),
            'commence_time': event.get('commence_time') or '', 'live': bool(event.get('live')),
            'bookmakers': out_books}


def fetch_slate(api_key, markets, *, bookmakers=None, session=None, timeout=15, budget=None):
    """ONE bulk request for every NHL game: GET /v1/sports/hockey_nhl/odds?markets=... -> (events, usage).

    `markets` uses the app's internal keys; events come back normalized (see module doc). bookmakers: optional
    comma list of PropLine book keys (default: every book PropLine carries on this plan)."""
    pm, back = provider_markets(markets)
    params = {'markets': pm}
    if bookmakers and str(bookmakers).strip():
        params['bookmakers'] = ','.join(p.strip() for p in str(bookmakers).split(',') if p.strip())
    data, use = request(session, f'/sports/{SPORT}/odds', params, api_key=api_key, timeout=timeout, budget=budget)
    if not isinstance(data, list):
        raise OddsFeedError('Invalid event list from PropLine', code='malformed',
                            status={'state': 'malformed', 'provider': PROVIDER, **use})
    events = [normalize_event(e, back) for e in data if isinstance(e, dict) and str(e.get('id') or '').strip()]
    return events, use


def bookmakers_from(value):
    """PROPLINE_BOOKMAKERS secret -> comma list of [a-z0-9_]+ keys, else '' (= every book)."""
    if not isinstance(value, str):
        return ''
    parts = [re.sub(r'[^a-z0-9_]', '', p.strip().lower()) for p in value.split(',') if p.strip()]
    return ','.join(p for i, p in enumerate(parts) if p and p not in parts[:i])


