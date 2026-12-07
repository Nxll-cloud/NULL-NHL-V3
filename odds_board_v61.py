"""V6.1 multi-book odds board (Odds tab). Display only: no model, ranking or scoring changes.

Same prop or game line across sportsbooks side by side (one row per line, one column per book), modeled on how
simpleodds.app lays out odds.

Data (no new provider for props):
  * Player props: the app's existing shared quotes (The Odds API anytime-goal fetch, 30-min QuoteCache, and/or the
    uploaded CSV, per the Odds source setting). Default view = tonight's full slate (every game, including started
    or finished ones), Yes side of anytime goal, no line, mapped to a unique slate game (home_pricegap_v61).
    A Game selectbox (default "All games") and a "Pre-game only" filter can narrow it; those are off the default.
  * Game lines (moneyline, puck line, total): fetched ONLY when a game-line market is selected, through the same
    QuoteCache (30 min healthy). The Odds API: one bulk /sports/icehockey_nhl/odds call for all events
    (markets=h2h,spreads,totals, region us; documented cost 1 credit per market per region = ~3 credits per refresh,
    cheaper than adding the markets to every per-event call). SportsGameOdds (only with SGO_API_KEY): documented
    /v2/events filtered to the six full-game oddIDs, header x-api-key, cached 30 min. Books from both are merged; when
    the same book appears in both, the most recently updated price wins.
  * Two The Odds API keys: the top-level ODDS_API_KEY is the paid key and is tried first. A backup-named key
    (PAID_ODDS_API_KEY / ODDS_API_KEY_2 / _BACKUP / ...) is the fallback, used only when the paid key is out of
    credits, rate-limited (429/quota), or rejected (401/403). A single key is used as before. Key values are never
    shown, logged or cached by value.

Cents: American odds mapped to a continuous scale where +100 and -100 are the same point (even money):
  s(a) = a - 100 for a >= +100,  s(a) = a + 100 for a <= -100.
  cents between two prices = |s(a) - s(b)|.  -110 vs -115 = 5 cents; -110 vs +110 = 20 cents; -105 vs +105 = 10.
  Row spread = max(s) - min(s) over the books quoting that row. Higher American price = better for the bettor
  on both sides of even money, so best = max(s), worst = min(s). Cents are linear in American points, so long-shot
  props (+300 and up) naturally show bigger cent spreads than lines near even money.
  TIGHT = 2+ books and spread < tight threshold (default 5). DISCREPANCY = 2+ books and spread > discrepancy
  threshold (default 20). Those row flags still feed the paper log and the Discrepancy filter; the board itself no
  longer shows cent numbers.
  Display: each book cell is classified against the other books on that row (see classify_books). Green / "Best" =
  the highest American payout for the bettor; ties all get it. Amber = a non-best book more than 20 cents off the
  median of the other books; red = more than 40 cents off. A best price stays green even when it is far from the
  others (possible value, not a warning).
"""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import html
import math
import re

import pandas as pd
import requests

import edgelab_prices_v60 as elp
import home_pricegap_v61 as hpg
from odds_api_v45 import (BASE, OddsFeedError, _items, _valid_price, _usage, query_scope, scope_credits,
                           split_scope, request_json, key_status_text, _role_label)
import odds_scorers_v59 as oddsc
from v55_ui import game_state

TIGHT_DEFAULT, DISC_DEFAULT, RED_DEFAULT = 5, 20, 40
GAME_MARKETS = 'h2h,spreads,totals'
SGO_BASE = 'https://api.sportsgameodds.com/v2'
SGO_ODD_IDS = ('points-home-game-ml-home', 'points-away-game-ml-away', 'points-home-game-sp-home',
               'points-away-game-sp-away', 'points-all-game-ou-over', 'points-all-game-ou-under')
# V6.3: SGO's documented anytime-goal market (Player Any Score Yes, PLAYER_ID = every skater) rides in the SAME
# /events request as the game lines (SGO bills per event object, not per market), so bet365, Pinnacle, Kalshi ... add no call.
SGO_PROP_ODD_ID = 'points-PLAYER_ID-game-yn-yes'
SGO_PROP_RE = re.compile(r'^points-(?!home-|away-|all-)([A-Za-z0-9_]+)-game-yn-yes$')
# V6.3: The Odds API regions for the shared anytime feed and the board's game lines. us2 adds Hard Rock Bet,
# theScore Bet (ex ESPN BET), Bally Bet, betPARX, Fliff ... Cost = markets x regions per request (us,us2 = 2x 'us').
DEFAULT_REGIONS = 'us,us2'
KNOWN_REGIONS = ('us', 'us2', 'us_ex', 'us_dfs', 'uk', 'eu', 'ca', 'au', 'fr', 'se', 'fi')
# Every US book The Odds API lists on us + us2, plus Pinnacle (eu). 25 keys = ceil(25/10) = 3 region-equivalents
# = 3 credits per event per market. Cheaper than regions=us,us2,eu (also 3 credits but pulls every EU book).
# State Hard Rock keys are only populated when they differ from hardrockbet; paid-only books (Caesars, Fanatics,
# Circa, Courtside, ReBet) are requested and simply omitted if the plan does not include them.
US_US2_PINNACLE_BOOKS = (
    'betonlineag', 'betmgm', 'betrivers', 'betus', 'bovada', 'williamhill_us',
    'circasports', 'draftkings', 'fanatics', 'fanduel', 'lowvig', 'mybookieag',
    'ballybet', 'betanysports', 'betparx', 'betwhale', 'courtside', 'espnbet',
    'fliff', 'hardrockbet', 'hardrockbet_az', 'hardrockbet_fl', 'hardrockbet_oh', 'rebet',
    'pinnacle',
)
DEFAULT_BOOKMAKERS = ','.join(US_US2_PINNACLE_BOOKS)
DEFAULT_SCOPE_CREDITS = 3   # scope_credits(bookmakers=DEFAULT_BOOKMAKERS)
PREFERRED = ('FanDuel', 'DraftKings', 'BetMGM', 'Caesars', 'Fanatics')
BOOK_NAMES = {'fanduel': 'FanDuel', 'draftkings': 'DraftKings', 'betmgm': 'BetMGM', 'caesars': 'Caesars',
              'williamhillus': 'Caesars', 'williamhill': 'Caesars', 'fanatics': 'Fanatics', 'espnbet': 'theScore Bet',
              'thescorebet': 'theScore Bet', 'betrivers': 'BetRivers', 'bovada': 'Bovada', 'betonlineag': 'BetOnline.ag',
              'betonline': 'BetOnline.ag', 'mybookieag': 'MyBookie.ag', 'lowvig': 'LowVig.ag', 'betus': 'BetUS',
              'ballybet': 'Bally Bet', 'hardrockbet': 'Hard Rock Bet', 'pinnacle': 'Pinnacle', 'circasports': 'Circa Sports',
              'betparx': 'betPARX', 'fliff': 'Fliff', 'pointsbetus': 'PointsBet', 'unibetus': 'Unibet', 'wynnbet': 'WynnBET',
              'superbook': 'SuperBook', 'novig': 'Novig', 'prophetexchange': 'ProphetX', 'betway': 'Betway',
              # V6.3: more book ids (The Odds API keys, SportsGameOdds bookmakerIDs) with readable titles
              'bet365': 'bet365', 'williamhillus2': 'Caesars', 'hardrock': 'Hard Rock Bet', 'betanysports': 'BetAnything',
              'betanything': 'BetAnything', 'betwhale': 'Betwhale', 'courtside': 'Courtside', 'rebet': 'ReBet',
              'prophetx': 'ProphetX', 'kalshi': 'Kalshi', 'polymarket': 'Polymarket', 'polymarketus': 'Polymarket (US)',
              'betopenly': 'BetOpenly', 'limitless': 'Limitless', 'prizepicks': 'PrizePicks', 'underdog': 'Underdog',
              'underdogfantasy': 'Underdog', 'pick6': 'DraftKings Pick6', 'parlayplay': 'ParlayPlay', 'sleeper': 'Sleeper',
              'espnbetus': 'theScore Bet', 'betfairexchange': 'Betfair Exchange', 'sporttrade': 'Sporttrade',
              'stake': 'Stake', 'sportsinteraction': 'Sports Interaction', 'bet99': 'BET99', 'proline': 'PROLINE',
              'betvictor': 'BetVictor', 'unibet': 'Unibet', 'williamhilluk': 'William Hill', 'onexbet': '1xBet'}
MARKET_FILTERS = ('Anytime goal (Yes)', 'All player props', 'Moneyline', 'Puck line', 'Total', 'All game lines', 'Everything')
LINE_FILTERS = {'Moneyline': ('Moneyline',), 'Puck line': ('Puck line',), 'Total': ('Total',),
                'All game lines': ('Moneyline', 'Puck line', 'Total'), 'Everything': ('Moneyline', 'Puck line', 'Total')}
FLAG_FILTERS = ('All', 'Discrepancy')
GAME_ALL = 'All games'
STATE_FILTERS = (GAME_ALL, 'Pre-game only')
LINE_LABELS = {'h2h': 'Moneyline', 'spreads': 'Puck line', 'totals': 'Total'}
CAPTION = ('Green is the best payout for you (highest American odds). Ties all get green. Amber means that book '
           'differs from the middle of the other books; red means it is way off. A best price stays green even when it is '
           'far from the others — that can be value, not a warning. Display only: not a model signal, not expected value; '
           'prices can be stale between 30-minute refreshes.')


# ------------------------------------------------------------------ cents math

def american(value):
    """int American price or None (rejects bools, NaN, inf, strings that are not numbers, and (-100, 100))."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        n = float(str(value).strip().replace('\u2212', '-')) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(n) or not (n >= 100 or n <= -100):
        return None
    return int(round(n))


def cents_scale(price):
    """Continuous cents scale: +100 and -100 both map to 0. -110 -> -10, +110 -> +10."""
    a = american(price)
    if a is None:
        return None
    return a - 100 if a >= 100 else a + 100


def cents_gap(a, b):
    sa, sb = cents_scale(a), cents_scale(b)
    return None if sa is None or sb is None else abs(sa - sb)


def spread_cents(prices):
    vals = [s for s in (cents_scale(p) for p in prices) if s is not None]
    return (max(vals) - min(vals)) if len(vals) >= 2 else None


def flag(spread, n_books, tight=TIGHT_DEFAULT, disc=DISC_DEFAULT):
    """'tight' | 'disc' | '' (needs 2+ books)."""
    if spread is None or n_books < 2:
        return ''
    if spread < tight:
        return 'tight'
    if spread > disc:
        return 'disc'
    return ''


def best_worst(prices):
    """{book: price} -> (best books, worst books); empty sets when fewer than 2 books or all prices equal."""
    sc = {b: cents_scale(p) for b, p in prices.items()}
    sc = {b: s for b, s in sc.items() if s is not None}
    if len(sc) < 2 or max(sc.values()) == min(sc.values()):
        return set(), set()
    hi, lo = max(sc.values()), min(sc.values())
    return {b for b, s in sc.items() if s == hi}, {b for b, s in sc.items() if s == lo}


def _median(vals):
    """Median of a non-empty list of numbers; average of the two middle values when the count is even."""
    s = sorted(vals)
    n = len(s)
    if n == 0:
        return None
    mid = n // 2
    return s[mid] if n % 2 else (s[mid - 1] + s[mid]) / 2


def best_books(prices):
    """Books with the highest American payout for the bettor. Ties all included. Empty if fewer than 2 valid prices."""
    sc = {b: s for b, p in prices.items() if (s := cents_scale(p)) is not None}
    if len(sc) < 2:
        return set()
    hi = max(sc.values())
    return {b for b, s in sc.items() if s == hi}


def classify_books(prices, disc=DISC_DEFAULT, red=RED_DEFAULT):
    """Map each book with a valid price to 'best', 'amber', 'red', or ''.

    Best = highest American payout (cents_scale). Ties all get 'best'. A single valid price, or no valid
    prices, yields no colour ('' or an empty dict).

    A non-best book is compared to the median cents_scale of the *other* valid books, using the board's
    existing discrepancy threshold: distance > `disc` (default 20 cents) is 'amber'; distance > `red`
    (default 40 cents) is 'red'. Best always wins: a favorable outlier (possible value) stays 'best',
    never amber or red. Missing or invalid prices are omitted from the result.
    """
    sc = {b: s for b, p in prices.items() if (s := cents_scale(p)) is not None}
    if not sc:
        return {}
    marks = {b: '' for b in sc}
    if len(sc) < 2:
        return marks
    hi = max(sc.values())
    best = {b for b, s in sc.items() if s == hi}
    for b in best:
        marks[b] = 'best'
    amber_cut = DISC_DEFAULT if disc is None else disc
    red_cut = RED_DEFAULT if red is None else red
    for b, s in sc.items():
        if b in best:
            continue
        mid = _median([v for k, v in sc.items() if k != b])
        if mid is None:
            continue
        gap = abs(s - mid)
        if gap > red_cut:
            marks[b] = 'red'
        elif gap > amber_cut:
            marks[b] = 'amber'
    return marks


def book_name(value):
    """Readable book title. Known keys/ids -> brand name; an unknown machine id (lowercase, '_' / '-', e.g. an SGO
    bookmakerID) -> title case ('some_newbook' -> 'Some Newbook'); a provider's own title is kept as is."""
    raw = str(value or '').strip()
    k = re.sub(r'[^a-z0-9]', '', raw.casefold())
    if k in BOOK_NAMES:
        return BOOK_NAMES[k]
    if raw and re.fullmatch(r'[a-z0-9_\-]+', raw):
        return ' '.join(w.upper() if len(w) <= 2 and w.isalpha() else w.capitalize() for w in re.split(r'[_\-]+', raw) if w)
    return raw


def regions_from(value):
    """ODDS_API_REGIONS secret ('us,us2', 'us', 'us,us2,us_ex' ...) -> validated comma list; default us,us2."""
    parts = [p.strip().lower() for p in str(value or '').split(',') if p.strip()] if isinstance(value, str) else []
    parts = [p for i, p in enumerate(parts) if p in KNOWN_REGIONS and p not in parts[:i]]
    return ','.join(parts) or DEFAULT_REGIONS


def _bookmakers_from(value):
    """ODDS_API_BOOKMAKERS secret -> comma list of [a-z0-9_]+ keys, else ''."""
    if not isinstance(value, str):
        return ''
    parts = [re.sub(r'[^a-z0-9_]', '', p.strip().lower()) for p in value.split(',') if p.strip()]
    parts = [p for i, p in enumerate(parts) if p and p not in parts[:i]]
    return ','.join(parts)


def feed_scope(regions_secret=None, bookmakers_secret=None):
    """Which books to request. Optional secrets override the default.

    Priority (matches The Odds API: bookmakers wins over regions):
      1. ODDS_API_BOOKMAKERS if set (any region's keys, comma-separated)
      2. ODDS_API_REGIONS if set
      3. Default: all us + us2 keys plus Pinnacle, via the bookmakers parameter (3 credits / event / market)
    -> {'bookmakers': '...'} or {'regions': 'us,us2'}
    """
    bk = _bookmakers_from(bookmakers_secret)
    if bk:
        return {'bookmakers': bk}
    if isinstance(regions_secret, str) and regions_secret.strip():
        return {'regions': regions_from(regions_secret)}
    return {'bookmakers': DEFAULT_BOOKMAKERS}


def scope_token(params):
    """Cache / fetch identity for QuoteCache's regions slot: 'bookmakers:...' or a region list."""
    params = params or {}
    if params.get('bookmakers'):
        return 'bookmakers:' + params['bookmakers']
    return params.get('regions') or DEFAULT_REGIONS


# ------------------------------------------------------------------ fetchers (game lines)

def _get(session, url, params, headers, timeout, provider):
    usage = {}
    try:
        r = session.get(url, params=params, headers=headers, timeout=timeout)
        usage = _usage(r)
    except requests.Timeout as exc:
        raise OddsFeedError(f'{provider} request timed out.', code='timeout',
                            status={'state': 'timeout', 'provider': provider, **usage}) from None
    except requests.RequestException:
        raise OddsFeedError(f'Could not reach {provider}.', code='network',
                            status={'state': 'network', 'provider': provider, **usage}) from None
    if r.status_code in (401, 403):
        raise OddsFeedError(f'{provider} rejected credentials or market access (401/403).', code='auth',
                            status={'state': 'auth', 'provider': provider, **usage})
    if r.status_code == 429:
        raise OddsFeedError(f'{provider} rate limit or quota reached (429).', code='quota',
                            status={'state': 'quota', 'provider': provider, **usage})
    if r.status_code == 422:
        raise OddsFeedError(f'{provider} rejected the market or region (422).', code='invalid',
                            status={'state': 'invalid', 'provider': provider, **usage})
    if r.status_code != 200:
        raise OddsFeedError(f'{provider} returned HTTP {r.status_code}.', code='unavailable',
                            status={'state': 'unavailable', 'provider': provider, **usage})
    try:
        data = r.json()
    except ValueError:
        raise OddsFeedError(f'{provider} returned malformed JSON.', code='malformed',
                            status={'state': 'malformed', 'provider': provider, **usage}) from None
    return data, usage


COLUMNS = ['event_id', 'player', 'team', 'market', 'selection', 'line', 'sportsbook', 'american_odds', 'updated_at',
           'home_team', 'away_team', 'commence_time', 'source']


def _frame(rows, status):
    f = pd.DataFrame(rows, columns=COLUMNS)
    f.attrs['feed_status'] = status
    return f


def fetch_game_lines(api_key, *, regions='us', markets=GAME_MARKETS, timeout=12, session=None, event_cache=None, keep_event=None, key_pool=None):
    """The Odds API bulk NHL odds (h2h / spreads / totals) in the shared quote schema (player = '').
    One request for all events. Signature matches fetch_odds so QuoteCache.get can cache it.
    key_pool (optional): same paid-first rotation as fetch_odds."""
    pool = key_pool if (key_pool is not None and key_pool.has_keys()) else None
    if pool is None:
        if api_key is not None and not isinstance(api_key, str):
            raise OddsFeedError('ODDS_API_KEY must be a string in top-level Streamlit secrets.', code='configuration')
        if not api_key or not api_key.strip():
            raise OddsFeedError('No API key configured. Add ODDS_API_KEY (or PAID_ODDS_API_KEY) to Streamlit secrets or upload CSV.', code='missing_key')
    if any(m not in LINE_LABELS for m in str(markets).split(',')):
        raise OddsFeedError('Invalid markets configuration')
    s = session or requests.Session()
    scope = query_scope(regions)
    cost = scope_credits(markets=markets, **scope)
    if pool is not None:
        data, usage = request_json(s, BASE + '/sports/icehockey_nhl/odds',
                                   {**scope, 'markets': markets, 'oddsFormat': 'american', 'dateFormat': 'iso'},
                                   timeout, api_key=api_key, key_pool=pool, provider='The Odds API',
                                   min_credits=cost, scope=scope)
    else:
        data, usage = _get(s, BASE + '/sports/icehockey_nhl/odds', {**scope, 'markets': markets, 'oddsFormat': 'american',
                                                                    'dateFormat': 'iso', 'apiKey': api_key}, None, timeout, 'The Odds API')
    if not isinstance(data, list):
        raise OddsFeedError('Invalid event list from provider', code='malformed',
                            status={'state': 'malformed', 'provider': 'The Odds API', **scope, **usage})
    rows, fetched = [], datetime.now(timezone.utc).isoformat()
    for ev in _items(data):
        eid = str(ev.get('id') or '').strip()
        if not eid or (keep_event is not None and not keep_event(ev)):
            continue
        home, away = str(ev.get('home_team') or ''), str(ev.get('away_team') or '')
        for book in _items(ev.get('bookmakers')):
            for m in _items(book.get('markets')):
                key = str(m.get('key') or '')
                if key not in LINE_LABELS:
                    continue
                for o in _items(m.get('outcomes')):
                    name, price, point = str(o.get('name') or '').strip(), o.get('price'), o.get('point')
                    updated = m.get('last_update') or book.get('last_update')
                    if not name or not _valid_price(price) or not updated or (key != 'h2h' and point is None):
                        continue
                    rows.append({'event_id': eid, 'player': '', 'team': name if key != 'totals' else '', 'market': key,
                                 'selection': name, 'line': '' if point is None else str(point),
                                 'sportsbook': str(book.get('title') or book.get('key') or ''), 'american_odds': int(price),
                                 'updated_at': updated, 'home_team': home, 'away_team': away,
                                 'commence_time': str(ev.get('commence_time') or ''), 'source': 'The Odds API'})
    n_books = len({r['sportsbook'] for r in rows})
    keys = pool.public_status() if pool is not None else []
    return _frame(rows, {'state': 'ok' if rows else 'empty', 'provider': 'The Odds API', 'events': len(data),
                         'event_requests': 1, 'issues': {}, 'quotes': len(rows), 'fetched_at': fetched,
                         'books': n_books, **scope, **usage,
                         'keys': keys, 'key_line': key_status_text(keys) if keys else ''}), []


def fetch_sgo_lines(api_key, *, timeout=12, session=None, max_pages=3):
    """SportsGameOdds (documented v2 /events) NHL full-game moneyline / spread / total per bookmaker, unstarted
    events only, in the shared quote schema. Header auth (x-api-key), so the key never appears in a URL."""
    if not isinstance(api_key, str) or not api_key.strip():
        raise OddsFeedError('No SGO_API_KEY configured.', code='missing_key')
    s = session or requests.Session()
    params = {'leagueID': 'NHL', 'started': 'false', 'oddsAvailable': 'true', 'oddID': ','.join(SGO_ODD_IDS + (SGO_PROP_ODD_ID,)),
              'limit': 50}
    rows, events, pages, cursor = [], 0, 0, None
    while pages < max_pages:
        data, _usage_sgo = _get(s, SGO_BASE + '/events', dict(params, **({'cursor': cursor} if cursor else {})),
                    {'x-api-key': api_key.strip()}, timeout, 'SportsGameOdds')
        pages += 1
        if not isinstance(data, dict) or not isinstance(data.get('data'), list):
            raise OddsFeedError('SportsGameOdds returned an invalid event list.', code='malformed',
                                status={'state': 'malformed', 'provider': 'SportsGameOdds', **(_usage_sgo or {})})
        for ev in _items(data['data']):
            events += 1
            rows.extend(_sgo_rows(ev))
            rows.extend(_sgo_prop_rows(ev))   # V6.3: anytime-goal Yes per book, same response
        cursor = data.get('nextCursor')
        if not cursor or not data['data']:
            break
    return _frame(rows, {'state': 'ok' if rows else 'empty', 'provider': 'SportsGameOdds', 'events': events,
                         'event_requests': pages, 'issues': {}, 'quotes': len(rows),
                         'fetched_at': datetime.now(timezone.utc).isoformat()})


def _sgo_rows(ev):
    st = ev.get('status') if isinstance(ev.get('status'), dict) else {}
    if st.get('started') or st.get('ended') or st.get('cancelled') or st.get('live'):
        return []
    teams = ev.get('teams') if isinstance(ev.get('teams'), dict) else {}
    nm = lambda side: ((teams.get(side) or {}).get('names') or {}) if isinstance(teams.get(side), dict) else {}
    home, away = nm('home').get('long') or nm('home').get('short') or '', nm('away').get('long') or nm('away').get('short') or ''
    out = []
    odds = ev.get('odds') if isinstance(ev.get('odds'), dict) else {}
    for oid in SGO_ODD_IDS:
        o = odds.get(oid)
        if not isinstance(o, dict) or o.get('started') or o.get('ended') or o.get('cancelled'):
            continue
        stat, ent, period, bet, side = oid.split('-')
        market = {'ml': 'h2h', 'sp': 'spreads', 'ou': 'totals'}[bet]
        for bk, q in (o.get('byBookmaker') or {}).items() if isinstance(o.get('byBookmaker'), dict) else ():
            if not isinstance(q, dict) or q.get('available') is False:
                continue
            price = american(q.get('odds'))
            line = q.get('spread') if bet == 'sp' else q.get('overUnder') if bet == 'ou' else None
            if price is None or (bet != 'ml' and american_line(line) is None):
                continue
            sel = (home if side == 'home' else away) if bet != 'ou' else side.title()
            out.append({'event_id': 'sgo:' + str(ev.get('eventID') or ''), 'player': '', 'team': sel if bet != 'ou' else '',
                        'market': market, 'selection': sel, 'line': '' if line is None else str(american_line(line)),
                        'sportsbook': book_name(bk), 'american_odds': price,
                        'updated_at': q.get('lastUpdatedAt') or st.get('startsAt') or '', 'home_team': home, 'away_team': away,
                        'commence_time': str(st.get('startsAt') or ''), 'source': 'SportsGameOdds'})
    return out


def _sgo_player_name(ev, pid):
    players = ev.get('players') if isinstance(ev.get('players'), dict) else {}
    p = players.get(pid) if isinstance(players.get(pid), dict) else {}
    name = elp.text(p.get('name')) or ' '.join(x for x in (elp.text(p.get('firstName')), elp.text(p.get('lastName'))) if x)
    if name:
        return name
    parts = [w for w in str(pid).split('_') if w]          # CONNOR_MCDAVID_1_NHL -> Connor Mcdavid (last resort)
    while parts and (parts[-1].isdigit() or parts[-1] in ('NHL',)):
        parts.pop()
    return ' '.join(w.capitalize() for w in parts)


def _sgo_prop_rows(ev):
    """SportsGameOdds Player Any Score Yes (anytime goal) per bookmaker -> shared schema rows (unstarted events)."""
    st = ev.get('status') if isinstance(ev.get('status'), dict) else {}
    if st.get('started') or st.get('ended') or st.get('cancelled') or st.get('live'):
        return []
    teams = ev.get('teams') if isinstance(ev.get('teams'), dict) else {}
    nm = lambda side: ((teams.get(side) or {}).get('names') or {}) if isinstance(teams.get(side), dict) else {}
    home, away = nm('home').get('long') or nm('home').get('short') or '', nm('away').get('long') or nm('away').get('short') or ''
    out = []
    odds = ev.get('odds') if isinstance(ev.get('odds'), dict) else {}
    for oid, o in odds.items():
        m = SGO_PROP_RE.match(str(oid))
        if not m or not isinstance(o, dict) or o.get('started') or o.get('ended') or o.get('cancelled'):
            continue
        player = _sgo_player_name(ev, o.get('playerID') or o.get('statEntityID') or m.group(1))
        if not player:
            continue
        for bk, q in (o.get('byBookmaker') or {}).items() if isinstance(o.get('byBookmaker'), dict) else ():
            if not isinstance(q, dict) or q.get('available') is False:
                continue
            price = american(q.get('odds'))
            if price is None:
                continue
            out.append({'event_id': 'sgo:' + str(ev.get('eventID') or ''), 'player': player, 'team': '',
                        'market': 'player_goal_scorer_anytime', 'selection': 'Yes', 'line': '', 'sportsbook': book_name(bk),
                        'american_odds': price, 'updated_at': q.get('lastUpdatedAt') or st.get('startsAt') or '',
                        'home_team': home, 'away_team': away, 'commence_time': str(st.get('startsAt') or ''),
                        'source': 'SportsGameOdds'})
    return out


def american_line(value):
    try:
        v = float(str(value).replace('\u2212', '-'))
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def key_id(value):
    """Short non-reversible id for cache identities (never the key itself)."""
    return sha256(str(value or '').encode()).hexdigest()[:16]


def with_failover(get, keys, *args):
    """get(key, *args) with [(key, where), ...] in the given order; the next key is tried only on auth/quota errors.
    Callers that have both keys should pass the paid ODDS_API_KEY first. -> (result, where_used).
    Re-raises the last error when every key fails."""
    last = None
    for i, (key, where) in enumerate([k for k in keys if k and k[0]]):
        try:
            return get(key, *args), where
        except OddsFeedError as exc:
            last = exc
            if exc.code not in ('auth', 'quota'):
                raise
    if last is not None:
        raise last
    raise OddsFeedError('No API key configured.', code='missing_key')


# ------------------------------------------------------------------ normalize + rows

def _fmt_line(v, signed):
    f = american_line(v)
    if f is None:
        return ''
    s = f'{f:g}'
    return ('+' + s if f > 0 else s) if signed else s


def game_choices(games):
    """Selectbox labels for the Game filter: All games first, then each slate matchup."""
    out, seen = [GAME_ALL], {GAME_ALL}
    for s in hpg._slate_games(games):
        label = f"{s['away']} @ {s['home']}"
        if label in seen:
            label = f"{label} ({s['key']})"
        seen.add(label)
        out.append(label)
    return out


def game_key_for(games, choice):
    """Slate game_key for a game_choices() label, or '' for All games / an unknown label."""
    if not choice or choice == GAME_ALL:
        return ''
    for s in hpg._slate_games(games):
        label = f"{s['away']} @ {s['home']}"
        if choice in (label, f"{label} ({s['key']})"):
            return s['key']
    return ''


def normalize(quotes, games, day, now=None, market_filter=MARKET_FILTERS[0]):
    """Shared-schema quotes -> canonical rows for the board, scoped to the slate date (every game).
    Started and finished games stay in; the optional Pre-game only filter drops them later.
    -> (list of dicts, report)."""
    now = now or datetime.now(timezone.utc)
    report = {'received': len(quotes) if isinstance(quotes, pd.DataFrame) else 0, 'excluded': Counter()}
    out = []
    if not isinstance(quotes, pd.DataFrame) or quotes.empty:
        return out, report
    slate = hpg._slate_games(games)
    want_lines = LINE_FILTERS.get(market_filter, ())
    want_props = market_filter in ('Anytime goal (Yes)', 'All player props', 'Everything')
    for q in quotes.to_dict('records'):
        mk = elp.text(q.get('market'))
        is_line = mk in LINE_LABELS and not elp.text(q.get('player'))
        if is_line and LINE_LABELS[mk] not in want_lines:
            continue
        if not is_line and not want_props:
            continue
        price = american(q.get('american_odds'))
        book = book_name(q.get('sportsbook'))
        if price is None or not book:
            report['excluded']['invalid price or book'] += 1
            continue
        anytime = elp.name_key(mk) in hpg.ANYTIME
        sel = elp.text(q.get('selection'))
        if not is_line:
            if market_filter == 'Anytime goal (Yes)' and not anytime:
                continue
            if anytime and (sel.casefold() != 'yes' or elp.ident(q.get('line'))):
                report['excluded']['not the Yes side of anytime goal'] += 1
                continue
            if not elp.text(q.get('player')):
                report['excluded']['no player name'] += 1
                continue
        s, reason = hpg._map(q, slate, day)
        if reason:
            report['excluded'][reason] += 1
            continue
        state = game_state(s['game'], now)
        team_code = hpg._team(q.get('team')) or ''
        player = elp.text(q.get('player'))
        if is_line:
            market = LINE_LABELS[mk]
            if mk == 'totals':
                label, order = f'{sel.title()} {_fmt_line(q.get("line"), False)}', (2, sel.casefold() != 'over', american_line(q.get('line')) or 0)
            else:
                code = hpg._team(sel) or sel.upper()
                if code not in (s['away'], s['home']):
                    report['excluded']['line team not in this game'] += 1
                    continue
                side = 0 if code == s['away'] else 1
                label = f'{code} ML' if mk == 'h2h' else f'{code} {_fmt_line(q.get("line"), True)}'
                order = (0 if mk == 'h2h' else 1, side, american_line(q.get('line')) or 0)
            line = elp.text(q.get('line'))
            ident = (s['key'], market, label.casefold(), line)
        else:
            mname = 'Anytime goal' if anytime else (elp.text(mk).replace('player_', '').replace('_', ' ').title())
            market = mname
            ln = elp.text(q.get('line'))
            label = player + ('' if anytime else f' · {sel}{" " + ln if ln else ""}')
            nkey = oddsc.norm_name(player) or elp.name_key(player)
            order = (3, mname, nkey, sel.casefold(), american_line(ln) or 0)
            line = ln
            # Key on normalized name + team so Stützle/Stutzle and J.T./JT merge; team keeps
            # two different players on opposite sides of the game from collapsing.
            ident = (s['key'], market, nkey, team_code, line)
        out.append({'game_key': s['key'], 'away': s['away'], 'home': s['home'], 'start': s['game'].get('start') or s['game'].get('Start (UTC)'),
                    'kind': 'line' if is_line else 'prop', 'market': market, 'label': label, 'order': order,
                    'ident': ident, 'book': book, 'price': price, 'player': player, 'team_code': team_code, 'line': line,
                    'updated': elp.text(q.get('updated_at')), 'source': elp.text(q.get('source')) or 'CSV',
                    'state': state})
    report['excluded'] = dict(report['excluded'])
    return out, report


def _newer_price(old_when, new_when):
    return old_when == 'missing' or (new_when is not None and (old_when is None or new_when > old_when))


def _put_price(g, book, price, when, source):
    old = g['when'].get(book, 'missing')
    if _newer_price(old, when):
        g['prices'][book], g['when'][book], g['src'][book] = price, when, source


def _merge_alias_groups(groups):
    """Second pass: merge prop groups whose names are aliases (Mitch/Mitchell) on the same game + market + line.
    Teams must be compatible (same code, or one missing). Line markets are left alone."""
    items = list(groups.items())
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, (_, a) in enumerate(items):
        ca = a['c']
        if ca['kind'] == 'line' or not (ca.get('player') or ca.get('label')):
            continue
        for j in range(i + 1, len(items)):
            cb = items[j][1]['c']
            if cb['kind'] == 'line':
                continue
            if ca['game_key'] != cb['game_key'] or ca['market'] != cb['market'] or (ca.get('line') or '') != (cb.get('line') or ''):
                continue
            ta, tb = ca.get('team_code') or '', cb.get('team_code') or ''
            if ta and tb and ta != tb:
                continue
            if oddsc.names_alias(ca.get('player') or ca['label'], cb.get('player') or cb['label']):
                parent[find(j)] = find(i)
    merged = {}
    for i, (ident, g) in enumerate(items):
        r = find(i)
        if r == i:
            merged[ident] = g
            continue
        root = merged[items[r][0]]
        root['names'] = list(root.get('names') or []) + list(g.get('names') or [])
        names = root['names'] or [root['c'].get('player') or root['c']['label'], g['c'].get('player') or g['c']['label']]
        shown = oddsc.display_name(*names)
        root['c'] = dict(root['c'], player=shown or root['c'].get('player'),
                         label=shown or root['c']['label'],
                         team_code=root['c'].get('team_code') or g['c'].get('team_code') or '')
        for book, price in g['prices'].items():
            _put_price(root, book, price, g['when'].get(book), g['src'].get(book, ''))
    return merged


def build_rows(canon, tight=TIGHT_DEFAULT, disc=DISC_DEFAULT):
    """Canonical rows -> board rows (one per identical line), newest price per book wins.
    Player props are keyed on norm_name + team, then alias-merged (Mitch/Mitchell) within a game."""
    groups = {}
    for c in canon:
        g = groups.setdefault(c['ident'], {'c': c, 'prices': {}, 'when': {}, 'src': {}, 'names': []})
        if c.get('player') or c.get('label'):
            g['names'].append(c.get('player') or c['label'])
        w = pd.to_datetime(c['updated'], utc=True, errors='coerce')
        w = None if pd.isna(w) else w
        _put_price(g, c['book'], c['price'], w, c['source'])
    groups = _merge_alias_groups(groups)
    rows = []
    for g in groups.values():
        c, prices = g['c'], g['prices']
        if c['kind'] != 'line' and g.get('names'):
            shown = oddsc.display_name(*g['names'], c.get('player'), c.get('label'))
            if shown:
                c = dict(c, label=shown, player=shown)
        sp = spread_cents(prices.values())
        best, worst = best_books(prices), best_worst(prices)[1]
        rows.append({'game_key': c['game_key'], 'away': c['away'], 'home': c['home'], 'start': c['start'], 'kind': c['kind'],
                     'market': c['market'], 'label': c['label'], 'order': c['order'], 'prices': prices, 'sources': g['src'],
                     'n': len(prices), 'spread': sp, 'flag': flag(sp, len(prices), tight, disc), 'best': best, 'worst': worst,
                     'state': c.get('state') or 'pre'})
    rows.sort(key=lambda r: (str(r['start'] or ''), r['game_key'], r['order'], r['label']))
    return rows


def books(rows):
    """Preferred books first (FanDuel, DraftKings, BetMGM, Caesars, Fanatics) when quoted, then others by row count."""
    cnt = Counter(b for r in rows for b in r['prices'])
    return [b for b in PREFERRED if b in cnt] + sorted((b for b in cnt if b not in PREFERRED), key=lambda b: (-cnt[b], b))


def _row_has_disc(prices, disc=DISC_DEFAULT, red=RED_DEFAULT):
    """True when any book on the row is amber or red (off the other books)."""
    return any(m in ('amber', 'red') for m in classify_books(prices, disc=disc, red=red).values())


def filter_rows(rows, flag_filter='All', search='', game_key='', pregame_only=False):
    want_disc = flag_filter == 'Discrepancy'
    want_tight = flag_filter == 'Tight'   # kept so older callers still work; the UI no longer offers it
    q = str(search or '').strip().casefold()
    want_game = str(game_key or '')
    out = []
    for r in rows:
        if pregame_only and r.get('state') != 'pre':
            continue
        if want_game and r.get('game_key') != want_game:
            continue
        if want_disc and not _row_has_disc(r['prices']):
            continue
        if want_tight and r['flag'] != 'tight':
            continue
        if q:
            names = ' '.join([r['away'], r['home'], f"{r['away']}@{r['home']}", f"{r['away']} @ {r['home']}", r['label'],
                              elp.TEAM_NAMES.get(r['away'], ''), elp.TEAM_NAMES.get(r['home'], '')]).casefold()
            if q not in names:
                continue
        out.append(r)
    return out


# ------------------------------------------------------------------ empty states

def empty_reason(market_filter, source, has_key, live_error, shared_error, quotes, report, games, now=None, lines_error=None,
                 n_rows_unfiltered=0, pregame_only=False):
    """(title, body) when the board has no rows; reuses the Home price-gap reasons for the prop feed."""
    now = now or datetime.now(timezone.utc)
    slate = [g for g in (games or []) if isinstance(g, dict)]
    if not slate:
        return 'No games on this slate', 'There are no NHL games on the selected date, so there is nothing to compare.'
    if pregame_only and all(game_state(g, now) != 'pre' for g in slate):
        return ('Every game has started',
                'All of tonight’s games have started or finished. Switch Games shown to All games to see prices '
                'on started games, or come back for the next slate.')
    if n_rows_unfiltered:
        return 'No lines match these filters', 'Try All, turn off the Discrepancy filter, or clear the search.'
    lines = market_filter in LINE_FILTERS
    if lines and lines_error:
        return 'Game lines unavailable', f'{lines_error} No prices are shown; nothing is invented.'
    if lines and not has_key:
        return hpg.empty_reason('Automatic API', False, None, None, pd.DataFrame(), {}, pd.DataFrame(), False)
    if not lines:
        t, b = hpg.empty_reason(source, has_key, live_error, shared_error, quotes, report, None, False)
        if t == 'No pre-game price gap tonight':
            return ('No comparable prices', 'No line on tonight’s unstarted games has a price at a sportsbook yet.'
                    + (b.split('books.', 1)[1] if 'books.' in b else ''))
        if t:
            return t, b
    ex = (report or {}).get('excluded') or {}
    detail = '; '.join(f'{k} ({v})' for k, v in sorted(ex.items(), key=lambda kv: -kv[1])[:3])
    return 'No comparable prices', 'The feed has no prices for this market on tonight’s unstarted games.' + (f' Excluded: {detail}.' if detail else '')


# ------------------------------------------------------------------ html

def _p(a):
    return f'+{a}' if a > 0 else str(a)


def _time(iso):
    t = elp.stamp(iso)
    if t is None:
        return ''
    t = t.tz_convert(elp.ET)
    return t.strftime('%-I:%M %p ET')


def _http_label(status):
    code = (status or {}).get('http_status')
    state = str((status or {}).get('state') or '')
    if code in (401, 403) or state == 'auth':
        return f'HTTP {code or "401/403"} (invalid or rejected key)'
    if code == 429 or state == 'quota':
        return f'HTTP {code or 429} (rate limit or quota exceeded)'
    if code == 422 or state == 'invalid':
        return f'HTTP {code or 422} (bad market or region)'
    if state == 'empty' or (code == 200 and int((status or {}).get('quotes') or 0) == 0 and int((status or {}).get('books') or 0) == 0):
        return f'HTTP {code or 200} (empty market)'
    if code:
        return f'HTTP {code}' + (f' ({state})' if state and state not in ('ok', 'partial', 'empty') else '')
    if state and state not in ('ok', 'partial', 'missing_key'):
        return state.replace('_', ' ')
    return ''


def _scope_label(status):
    st = status or {}
    if st.get('bookmakers'):
        n = len([b for b in str(st['bookmakers']).split(',') if b.strip()])
        cred = scope_credits(bookmakers=st['bookmakers'])
        return f'bookmakers ({n} keys, {cred} credit{"" if cred == 1 else "s"}/event)'
    if st.get('regions'):
        cred = scope_credits(regions=st['regions'])
        return f'regions {st["regions"]} ({cred} credit{"" if cred == 1 else "s"}/event)'
    return ''


def diag_caption(status, *, used=None, books=None, key_where=None):
    """One-line Odds-tab diagnostic. Locations and counts only: never the API key or its value."""
    st = dict(status or {})
    parts = []
    src = st.get('provider') or ('The Odds API' if st.get('state') not in ('missing_key', None, '') else '')
    if used:
        parts.append('Source: ESPN (DraftKings fallback)')
    elif src:
        parts.append(f'Source: {src}')
    elif st.get('state') == 'missing_key':
        parts.append('Source: none (no odds key found)')
    http = _http_label(st)
    if http:
        parts.append(http)
    elif st.get('state') == 'ok':
        parts.append('HTTP 200')
    n_books = len(books) if books is not None else st.get('books')
    if n_books is not None and n_books != '':
        try:
            parts.append(f'{int(n_books)} book{"s" if int(n_books) != 1 else ""} returned')
        except (TypeError, ValueError):
            pass
    if st.get('quotes') not in (None, ''):
        try:
            parts.append(f'{int(st["quotes"]):,} quote{"s" if int(st["quotes"]) != 1 else ""}')
        except (TypeError, ValueError):
            pass
    scope = _scope_label(st)
    if scope:
        parts.append('requested ' + scope)
    keys = st.get('keys') or []
    dual = len(keys) >= 2 and any(r.get('role') in ('paid', 'free') for r in keys)
    key_line = st.get('key_line') or (key_status_text(keys) if dual else '')
    if dual and key_line:
        parts.append(key_line)
    else:
        rem, used_c = st.get('credits_remaining'), st.get('credits_used')
        if rem is not None or used_c is not None:
            bits = []
            if used_c is not None:
                bits.append(f'used {used_c}')
            if rem is not None:
                bits.append(f'remaining {rem}')
            parts.append('credits ' + ', '.join(bits))
        if key_where:
            parts.append(f'key from {key_where}')
        elif st.get('state') == 'missing_key':
            parts.append('key not found in Streamlit secrets')
    if st.get('cached'):
        parts.append('cached')
    text = ' · '.join(parts) if parts else 'Odds feed status is not available.'
    # Belt and suspenders: never leak a credential-looking token.
    for bad in ('apiKey=', 'api_key=', 'x-api-key'):
        if bad.lower() in text.lower():
            text = 'Odds feed status is available, but it was hidden because it looked like it might contain a credential.'
            break
    return text


_MARK_LABEL = {'best': '✓ Best', 'amber': 'Off', 'red': 'Way off'}


def _cell_title(book, source, mark, price, prices):
    """Hover text: book, source, and optional cents gap from the other books."""
    bits = [str(book or '')]
    if source:
        bits.append(str(source))
    if mark == 'best':
        bits.append('best price')
    elif mark in ('amber', 'red'):
        sc, others = cents_scale(price), [cents_scale(p) for k, p in prices.items() if k != book]
        others = [s for s in others if s is not None]
        mid = _median(others)
        if sc is not None and mid is not None:
            gap = int(round(abs(sc - mid)))
            side = 'above' if sc > mid else 'below'
            bits.append(f'{gap}¢ {side} the other books')
    return ' · '.join(b for b in bits if b)


def table_html(rows, book_cols, tight=TIGHT_DEFAULT, disc=DISC_DEFAULT, empty=None, note='', banner='', diag='', red=RED_DEFAULT):
    e = lambda x: html.escape(str(x))
    legend = ('<p class="obd-leg-txt">Green = best price · Amber = differs from other books · Red = way off. '
              'A best price stays green even when it is far from the others.</p>'
              '<div class="obd-leg"><span class="obd-k best">Best price</span><span class="obd-k amber">Differs</span>'
              '<span class="obd-k red">Way off</span><span class="obd-k na">— no price</span></div>')
    head = ('<div class="sh"><h3>Multi-book odds board</h3><p>Same line, every book, side by side · '
            'tonight’s slate · all games · display only</p></div>')
    if diag:
        head += f'<p class="obd-diag">{e(diag)}</p>'
    if empty:
        body = f'<div class="obd-empty"><b>{e(empty[0])}</b><p>{e(empty[1])}</p></div>'
    else:
        ncol = len(book_cols) + 1
        th = ''.join(f'<th class="obd-b">{e(b)}</th>' for b in book_cols)
        trs, last = [], None
        for r in rows:
            if r['game_key'] != last:
                last = r['game_key']
                trs.append(f'<tr class="obd-g"><th class="obd-s" scope="rowgroup">{e(r["away"])} @ {e(r["home"])}'
                           f'<small>{e(_time(r["start"]))}</small></th><td colspan="{ncol - 1}"></td></tr>')
            marks = classify_books(r['prices'], disc=disc, red=red)
            cells = []
            for b in book_cols:
                if b not in r['prices']:
                    cells.append('<td class="obd-na">—</td>')
                    continue
                mark = marks.get(b, '')
                title = e(_cell_title(b, r['sources'].get(b, ''), mark, r['prices'][b], r['prices']))
                label = _MARK_LABEL.get(mark, '')
                badge = f'<span class="obd-mark">{e(label)}</span>' if label else ''
                cls = mark or 'obd-px'
                cells.append(f'<td class="{cls}" title="{title}">{e(_p(r["prices"][b]))}{badge}</td>')
            row_cls = 'disc' if any(m in ('amber', 'red') for m in marks.values()) else ''
            trs.append(f'<tr class="obd-r {e(row_cls)}"><th class="obd-s" scope="row"><span class="obd-l">{e(r["label"])}</span>'
                       f'<small>{e(r["market"])} · {r["n"]} book{"s" if r["n"] != 1 else ""}</small></th>{"".join(cells)}</tr>')
        body = (f'<div class="obd-w"><table class="obd-t"><thead><tr><th class="obd-s">Line</th>{th}</tr></thead>'
                f'<tbody>{"".join(trs)}</tbody></table></div>')
    banner = f'<p class="obd-note obd-fb"><b>{e(banner)}</b></p>' if banner else ''   # V6.2: fallback reason, above the table
    return (f'<section class="sec v61-obd" aria-label="Multi-book odds board">{head}{banner}{legend}{body}'
            + (f'<p class="obd-note">{e(note)}</p>' if note else '') + f'<p class="obd-note">{e(CAPTION)}</p></section>')


def sgo_for_cache(api_key, regions=None, markets=None, event_cache=None, keep_event=None):
    """fetch_sgo_lines with the fetch_odds signature, so the shared QuoteCache (30 min healthy, short error cooldowns)
    can hold it under its own identity (regions='sgo')."""
    return fetch_sgo_lines(api_key), []


SGO_IDENTITY = 'lines+props'   # V6.3: one cached SGO /events response serves game lines AND anytime props


def load_sgo_props(cache_get, extra):
    """Anytime-goal props from the SAME cached SportsGameOdds response as the game lines (no extra request when the
    game lines were loaded in the last 30 min). -> (frame, note or None, error or None). No SGO key -> empty."""
    if not (extra or {}).get('sgo'):
        return pd.DataFrame(columns=COLUMNS), None, None
    try:
        f, _w = cache_get(sgo_for_cache, extra['sgo'][0], 'sgo', SGO_IDENTITY)
    except OddsFeedError as exc:
        return pd.DataFrame(columns=COLUMNS), None, f'SportsGameOdds: {exc.safe_message}'
    if not isinstance(f, pd.DataFrame) or f.empty or 'player' not in f:
        return pd.DataFrame(columns=COLUMNS), 'SportsGameOdds: 0 prop quotes', None
    f = f[f['player'].fillna('').astype(str).str.strip() != '']
    return f, f'SportsGameOdds: {len(f)} prop quotes', None


def restrict_books(rows, selected, tight=TIGHT_DEFAULT, disc=DISC_DEFAULT):
    """Board rows limited to the selected books (V6.3 book picker): prices, count, spread, flag and best / worst are
    recomputed over the kept books; rows left with no price are dropped. selected=None -> rows unchanged."""
    if selected is None:
        return rows
    keep = set(selected)
    out = []
    for r in rows:
        prices = {b: p for b, p in r['prices'].items() if b in keep}
        if not prices:
            continue
        if len(prices) == len(r['prices']):
            out.append(r)
            continue
        sp = spread_cents(prices.values())
        best, worst = best_books(prices), best_worst(prices)[1]
        out.append(dict(r, prices=prices, sources={b: v for b, v in r['sources'].items() if b in keep}, n=len(prices),
                        spread=sp, flag=flag(sp, len(prices), tight, disc), best=best, worst=worst))
    return out


def _odds_api_key_list(primary, extra):
    """Paid ODDS_API_KEY first, backup-named key second. Skips blanks and duplicate values."""
    paid = (primary, 'paid ODDS_API_KEY') if primary else None
    backup = (extra or {}).get('backup')
    fallback = (backup[0], 'backup Odds API key') if backup and backup[0] else None
    keys = []
    for item in (paid, fallback):
        if item and item[0] and item[0] not in {k for k, _ in keys}:
            keys.append(item)
    return keys


def load_lines(cache_get, primary, extra, regions='us', *, key_pool=None):
    """Game-line quotes from every configured source. cache_get(fetch, key, regions, markets) -> (frame, warnings).
    -> (frame, notes, error). The Odds API: paid ODDS_API_KEY first, backup-named key on auth/quota. SportsGameOdds: merged when keyed."""
    frames, notes, errors = [], [], []
    if key_pool is not None and key_pool.has_keys():
        try:
            def _fetch(k, **kw):
                return fetch_game_lines(key_pool.first_value(), key_pool=key_pool, **kw)
            f, _w = cache_get(_fetch, key_pool.cache_id(), regions, GAME_MARKETS)
            frames.append(f)
            rows = key_pool.public_status()
            active = next((r for r in rows if r.get('active')), rows[0] if rows else None)
            used = f"{_role_label(active['role'])}: {active['name']}" if active else 'Odds API key'
            notes.append(f'The Odds API ({used}): {len(f)} quotes')
        except OddsFeedError as exc:
            errors.append(f'The Odds API: {exc.safe_message}')
    else:
        keys = _odds_api_key_list(primary, extra)
        if any(k for k, _ in keys):
            try:
                (f, _w), used = with_failover(lambda k: cache_get(fetch_game_lines, k, regions, GAME_MARKETS), keys)
                frames.append(f)
                notes.append(f'The Odds API ({used}): {len(f)} quotes')
            except OddsFeedError as exc:
                errors.append(f'The Odds API: {exc.safe_message}')
    if (extra or {}).get('sgo'):
        try:
            f, _w = cache_get(sgo_for_cache, extra['sgo'][0], 'sgo', SGO_IDENTITY)
            f = f[f['player'].fillna('').astype(str).str.strip() == ''] if isinstance(f, pd.DataFrame) and 'player' in f else f
            frames.append(f)
            notes.append(f'SportsGameOdds: {len(f)} quotes')
        except OddsFeedError as exc:
            errors.append(f'SportsGameOdds: {exc.safe_message}')
    frames = [f for f in frames if isinstance(f, pd.DataFrame) and not f.empty]
    frame = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLUMNS)
    return frame, notes, ('; '.join(errors) if errors and frame.empty else None)


# ------------------------------------------------------------------ V6.2 free fallback (ESPN, DraftKings only)
# The board used to depend only on The Odds API / SportsGameOdds / CSV. With no usable key (not found, rejected,
# out of quota) or a feed that returned nothing for tonight, it stayed empty while the rest of the Odds tab already
# showed ESPN's free DraftKings prices. When the keyed sources give NO row for the selected market group, the board now
# shows ESPN's DraftKings prices instead (one book, clearly labelled), and says why the multi-book feed is empty.
# Display only; nothing here changes the model, rankings or scores. Never raises.

ESPN_SOURCE = 'ESPN (DraftKings)'
ESPN_SCOREBOARD = 'https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard?dates={}'
ESPN_ABBR = {'TB': 'TBL', 'LA': 'LAK', 'SJ': 'SJS', 'NJ': 'NJD', 'UTAH': 'UTA', 'WAS': 'WSH', 'MON': 'MTL'}
PROP_FILTERS = ('Anytime goal (Yes)', 'All player props', 'Everything')


def espn_prop_frame(quotes, games):
    """odds_scorers_v59.fetch_espn quotes ({player, team, game 'AWY @ HOM', book, american, updated}) -> shared schema
    (Yes side of anytime goal). The slate's start time fills commence_time so the board's date / pre-game checks apply."""
    starts = {f"{s['away']} @ {s['home']}": s['game'].get('start') or s['game'].get('Start (UTC)') or ''
              for s in hpg._slate_games(games)}
    rows = []
    for q in quotes or []:
        if not isinstance(q, dict):
            continue
        game = elp.text(q.get('game'))
        away, _, home = game.partition(' @ ')
        price = american(q.get('american'))
        if not elp.text(q.get('player')) or price is None or not away or not home:
            continue
        rows.append({'event_id': 'espn:' + game, 'player': elp.text(q.get('player')), 'team': elp.text(q.get('team')),
                     'market': 'player_goal_scorer_anytime', 'selection': 'Yes', 'line': '', 'sportsbook': 'DraftKings',
                     'american_odds': price, 'updated_at': elp.text(q.get('updated')), 'home_team': home, 'away_team': away,
                     'commence_time': str(starts.get(game) or ''), 'source': ESPN_SOURCE})
    return _frame(rows, {'state': 'ok' if rows else 'empty', 'provider': ESPN_SOURCE, 'quotes': len(rows)})


def _espn_side(node):
    node = node if isinstance(node, dict) else {}
    close = node.get('close') if isinstance(node.get('close'), dict) else {}
    return close or (node.get('open') if isinstance(node.get('open'), dict) else {})


def espn_lines_frame(scoreboard, fetched_at=None):
    """ESPN NHL scoreboard JSON -> DraftKings moneyline / puck line / total quotes (shared schema), unstarted games only."""
    fetched_at = fetched_at or datetime.now(timezone.utc).isoformat()
    rows = []
    for ev in _items((scoreboard or {}).get('events') if isinstance(scoreboard, dict) else None):
        try:
            comp = ev['competitions'][0]
            if ((comp.get('status') or {}).get('type') or {}).get('state', 'pre') != 'pre':
                continue
            teams = {c['homeAway']: c['team'] for c in comp['competitors']}
            code = {k: ESPN_ABBR.get(v.get('abbreviation'), v.get('abbreviation')) for k, v in teams.items()}
            home, away = code['home'], code['away']
        except (KeyError, IndexError, TypeError, AttributeError):
            continue
        start = str(ev.get('date') or comp.get('date') or '')
        for o in _items(comp.get('odds')):
            book = book_name(((o.get('provider') or {}).get('name')) if isinstance(o.get('provider'), dict) else '') or 'DraftKings'

            def add(market, sel, price, line=''):
                p = american(price)
                if p is None or (market != 'h2h' and american_line(line) is None):
                    return
                rows.append({'event_id': 'espn:' + str(ev.get('id') or ''), 'player': '', 'team': sel if market != 'totals' else '',
                             'market': market, 'selection': sel, 'line': '' if market == 'h2h' else str(american_line(line)),
                             'sportsbook': book, 'american_odds': p, 'updated_at': fetched_at, 'home_team': home,
                             'away_team': away, 'commence_time': start, 'source': ESPN_SOURCE})
            ml = o.get('moneyline') if isinstance(o.get('moneyline'), dict) else {}
            ps = o.get('pointSpread') if isinstance(o.get('pointSpread'), dict) else {}
            tot = o.get('total') if isinstance(o.get('total'), dict) else {}
            for side, team in (('away', away), ('home', home)):
                add('h2h', team, _espn_side(ml.get(side)).get('odds'))
                s = _espn_side(ps.get(side))
                add('spreads', team, s.get('odds'), s.get('line'))
            for side in ('over', 'under'):
                s = _espn_side(tot.get(side))
                add('totals', side.title(), s.get('odds'), str(s.get('line') or '').lstrip('ou'))
    return _frame(rows, {'state': 'ok' if rows else 'empty', 'provider': ESPN_SOURCE, 'quotes': len(rows),
                         'fetched_at': fetched_at})


def fetch_espn_lines(day, getter=None, timeout=12):
    """Free ESPN scoreboard (one request) -> (frame, error or None). Never raises."""
    get = getter or requests.get
    try:
        r = get(ESPN_SCOREBOARD.format(str(day).replace('-', '')), timeout=timeout, headers={'User-Agent': 'NullsPlaybook/6.2'})
        if getattr(r, 'status_code', 200) != 200:
            return _frame([], {'state': 'unavailable'}), f'ESPN returned HTTP {r.status_code}.'
        return espn_lines_frame(r.json()), None
    except Exception as exc:   # offline / blocked / malformed: no data, honest reason
        return _frame([], {'state': 'network'}), f'ESPN unavailable ({type(exc).__name__}).'


def with_espn_fallback(quotes, games, day, market_filter, source, espn_props=None, espn_lines=None, now=None):
    """Add ESPN DraftKings quotes for each market group (player props / game lines) that has NO board row from the
    keyed sources. espn_props() -> list of fetch_espn quotes; espn_lines() -> (frame, error). Called lazily, only for an
    empty group. -> (quotes, used: list of 'props'/'lines', notes). Only for the Automatic API / Combine both sources."""
    used, notes = [], []
    if source not in ('Automatic API', 'Combine both'):
        return quotes, used, notes
    canon, _rep = normalize(quotes, games, day, now=now, market_filter=market_filter)
    kinds = {c['kind'] for c in canon}
    parts = [quotes] if isinstance(quotes, pd.DataFrame) and not quotes.empty else []
    if market_filter in PROP_FILTERS and 'prop' not in kinds and espn_props is not None:
        try:
            f = espn_prop_frame(espn_props(), games)
        except Exception as exc:
            f = pd.DataFrame(columns=COLUMNS)
            notes.append(f'ESPN props unavailable ({type(exc).__name__})')
        if not f.empty:
            parts.append(f)
            used.append('props')
    if market_filter in LINE_FILTERS and 'line' not in kinds and espn_lines is not None:
        try:
            f, err = espn_lines()
        except Exception as exc:
            f, err = pd.DataFrame(columns=COLUMNS), f'ESPN unavailable ({type(exc).__name__}).'
        if err:
            notes.append(f'ESPN game lines: {err}')
        if isinstance(f, pd.DataFrame) and not f.empty:
            parts.append(f)
            used.append('lines')
    if not used:
        return quotes, used, notes
    return pd.concat(parts, ignore_index=True), used, notes


def fallback_note(used, primary_reason):
    """Why the board shows one book: the multi-book feed's own empty reason, never a generic message."""
    what = ' and '.join({'props': 'anytime-goal prices', 'lines': 'game lines'}[u] for u in used)
    why = f' Multi-book feed: {primary_reason[0]}. {primary_reason[1]}' if primary_reason and primary_reason[0] else ''
    return (f'Only DraftKings is available right now: showing ESPN’s free DraftKings {what} (1 book), because the paid '
            f'multi-book feed has no price for this market on tonight’s unstarted games. Every other book (FanDuel, BetMGM, '
            f'Caesars, Fanatics, Hard Rock, theScore Bet …) appears as its own column once that feed works.{why}')
