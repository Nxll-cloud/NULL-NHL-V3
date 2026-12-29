"""V6.1 multi-book odds board (Odds tab). Display only: no model, ranking or scoring changes.

Same prop or game line across sportsbooks side by side (one row per line, one column per book), modeled on how
simpleodds.app lays out odds.

Data (V6.8: PropLine, key PROPLINE_API_KEY, header X-API-Key; see propline_api_v68):
  * Player props: the app's existing shared quotes (one bulk PropLine /sports/hockey_nhl/odds?markets=player_goals
    call for every game, 30-min QuoteCache, and/or the uploaded CSV, per the Odds source setting). Default view =
    tonight's full slate (every game, including started or finished ones), Yes side of anytime goal, no line, mapped
    to a unique slate game (home_pricegap_v61). A Game selectbox (default "All games", one option per slate matchup
    with start time ET, built from the schedule or date-scoped odds rows) and an optional Team selectbox can narrow it to one
    game; a "Pre-game only" filter can hide started games. Those are off the default.
  * Game lines (moneyline, puck line, total): fetched ONLY when a game-line market is selected, through the same
    QuoteCache (30 min healthy): ONE bulk PropLine call (markets=h2h,spreads,totals) = 1 request per refresh. Main
    full-game lines only (alternate lines, team totals and period lines are dropped). SportsGameOdds (only with
    SGO_API_KEY): documented /v2/events filtered to the six full-game oddIDs, header x-api-key, cached 30 min. Books
    from both are merged; when the same book appears in both, the most recently updated price wins.
  * Books: every book PropLine carries on the key's plan (DFS pick'em apps dropped). The optional PROPLINE_BOOKMAKERS
    secret (comma-separated PropLine book keys, not a credential) narrows it. Key values are never shown, logged or
    cached by value.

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
  the highest American payout for the bettor; ties all get it. The sticky line column also names the best book(s).
  Amber = a non-best book more than 20 cents off the median of the other books; red = more than 40 cents off. A best
  price stays green even when it is far from the others (possible value, not a warning).
  The full grid always renders every sportsbook column (a dash if that book has no price). On narrow screens the
  grid scrolls sideways and the player column stays sticky; book columns are never dropped. A Tight badge and row
  tint mark every line whose books form a tight cluster (TIGHT_CLUSTER: 3+ books and implied-probability spread of
  5 percentage points or less, about 20 cents near even money; longshots are compared in probability). The Show
  filter has a Tight only option. Callouts are unchanged.
  Callouts (scoped to the current Game / Team filter): Tightest consensus = the line whose books have the smallest
  cents spread (2+ books); Shortest-priced favorite = the shortest consensus price, labeled "Based on odds"; Outliers
  lists the biggest amber/red gaps (player, book, price, consensus, difference). Interesting discrepancies (separate
  from Outliers and Tight) lists only notable best-to-worst implied-chance gaps: at least 8 percentage points, with a
  tier-one book on the line, ranked largest first, top 3 per game (INTERESTING). Those rows get a small ⚡ marker.
  A gap of 25 pp or more is labelled "check line" rather than hidden.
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
import odds_api_v45 as oapi
import propline_api_v68 as pl
from odds_api_v45 import (OddsFeedError, _items, _valid_price, _usage, scope_credits, key_status_text, _role_label)
import odds_scorers_v59 as oddsc
import team_names   # V8.4: canonical team abbreviations / names
from v55_ui import game_state

TIGHT_DEFAULT, DISC_DEFAULT, RED_DEFAULT = 5, 20, 40
# Visual Tight badge on the full grid (separate from flag() / TIGHT_DEFAULT=5, which the paper log still uses).
# One constant: (minimum books, max implied-probability spread). 0.05 = 5 percentage points, about 20 cents
# near even money (-110 vs -130 is 4.1pp). Longshots are compared in probability, so a larger cent spread can still count as Tight.
TIGHT_CLUSTER = (3, 0.05)
# One constant for Interesting discrepancies: (min implied-probability gap, per-game cap,
# check-line gap, tier-one books). A line flags when its best minus worst implied chance
# across books is at least 8 percentage points AND at least one price is from a tier-one
# book (keys and titles, case-insensitive; William Hill maps to Caesars, ESPN Bet to
# theScore Bet). Survivors are ranked by gap, largest first, and only the top 3 per game
# are shown. Gaps at or above 25 pp are still shown and labelled "check line", never hidden.
INTERESTING = (0.08, 3, 0.25, (
    'FanDuel', 'DraftKings', 'BetMGM', 'Caesars', 'Fanatics',
    'ESPN Bet', 'theScore Bet', 'bet365', 'BetRivers',
))
GAME_MARKETS = 'h2h,spreads,totals'
SGO_BASE = 'https://api.sportsgameodds.com/v2'
SGO_ODD_IDS = ('points-home-game-ml-home', 'points-away-game-ml-away', 'points-home-game-sp-home',
               'points-away-game-sp-away', 'points-all-game-ou-over', 'points-all-game-ou-under')
# V6.3: SGO's documented anytime-goal market (Player Any Score Yes, PLAYER_ID = every skater) rides in the SAME
# /events request as the game lines (SGO bills per event object, not per market), so bet365, Pinnacle, Kalshi ... add no call.
SGO_PROP_ODD_ID = 'points-PLAYER_ID-game-yn-yes'
SGO_PROP_RE = re.compile(r'^points-(?!home-|away-|all-)([A-Za-z0-9_]+)-game-yn-yes$')
# V6.8: PropLine has no regions. No book filter = every book on the plan (DFS pick'em apps are dropped in
# propline_api_v68). PROPLINE_BOOKMAKERS (optional secret) narrows the books; the cost is 1 request either way.
DEFAULT_BOOKMAKERS = ''
ALL_BOOKS_TOKEN = 'all'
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
              'betvictor': 'BetVictor', 'unibet': 'Unibet', 'williamhilluk': 'William Hill', 'onexbet': '1xBet',
              'circa': 'Circa Sports', 'hardrockbet_az': 'Hard Rock Bet', 'tabau': 'TAB'}
ANYTIME_GOAL = 'Anytime goal (Yes)'
FIRST_GOAL = 'First goal scorer (Yes)'   # V7.4: PropLine player_first_goal (internally player_goal_scorer_first)
MARKET_FILTERS = (ANYTIME_GOAL, FIRST_GOAL, 'All player props', 'Moneyline', 'Puck line', 'Total', 'All game lines', 'Everything')
FIRST_GOAL_KEYS = {elp.name_key(m) for m in ('player_goal_scorer_first', 'player_first_goal', 'first goal scorer', 'first goalscorer')}
MARKET_TITLES = {ANYTIME_GOAL: 'Anytime goal', FIRST_GOAL: 'First goal scorer', 'All player props': 'Player props',
                 'Moneyline': 'Moneyline', 'Puck line': 'Puck line', 'Total': 'Total', 'All game lines': 'Game lines',
                 'Everything': ''}


def market_title(market_filter):
    """Short plain name of the selected market for captions and cards ('' when it is a mix)."""
    return MARKET_TITLES.get(market_filter, '')
LINE_FILTERS = {'Moneyline': ('Moneyline',), 'Puck line': ('Puck line',), 'Total': ('Total',),
                'All game lines': ('Moneyline', 'Puck line', 'Total'), 'Everything': ('Moneyline', 'Puck line', 'Total')}
MGM_333_FILTER = 'BetMGM +333'
FLAG_FILTERS = ('All', 'Discrepancy', 'Tight only', MGM_333_FILTER)
GAME_ALL = 'All games'
TEAM_ALL = 'All teams'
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


def implied_prob(price):
    """Raw implied probability from an American price, or None if the price is invalid."""
    a = american(price)
    if a is None:
        return None
    return 100.0 / (a + 100.0) if a >= 100 else (-a) / ((-a) + 100.0)


def _price_list(prices):
    return list(prices.values()) if isinstance(prices, dict) else list(prices or [])


def prob_spread(prices):
    """max - min implied probability across valid prices, or None with fewer than 2."""
    vals = [p for p in (implied_prob(x) for x in _price_list(prices)) if p is not None]
    return (max(vals) - min(vals)) if len(vals) >= 2 else None


def is_tight_cluster(prices, cluster=TIGHT_CLUSTER):
    """True when the line has enough books and they agree within TIGHT_CLUSTER's probability spread.

    `cluster` is (min_books, max_implied_prob_spread). Two books, or a single price, is never Tight.
    Ties (every book the same price) are Tight once the book count is met. Longshots are judged by
    implied probability, not raw cents, so +400/+450/+480 can be Tight even when the cent spread is large.
    """
    min_books, max_pp = cluster if cluster is not None else TIGHT_CLUSTER
    vals = [p for p in (implied_prob(x) for x in _price_list(prices)) if p is not None]
    if len(vals) < int(min_books):
        return False
    return (max(vals) - min(vals)) <= float(max_pp)


def _interesting_rule(rule=None):
    """Unpack INTERESTING: (min_gap, per_game_cap, check_line_gap, tier_one_books)."""
    min_gap, cap, check_at, tier = rule if rule is not None else INTERESTING
    return float(min_gap), int(cap), float(check_at), tuple(tier)


def _norm_book(value):
    """Lowercase alphanumerics only, for case-insensitive key/title matching."""
    return re.sub(r'[^a-z0-9]', '', str(value or '').casefold())


def is_tier_one(book, names=None):
    """True when `book` is a tier-one key or title (case-insensitive).

    Matches the raw key or title against INTERESTING's list, and also the resolved
    book_name() title so PropLine keys such as williamhill_us (Caesars) and espnbet
    (theScore Bet / ESPN Bet) count. A soft book such as Bovada or Fliff does not.
    """
    _, _, _, tier = _interesting_rule()
    wanted = {_norm_book(n) for n in (names if names is not None else tier)}
    raw = str(book or '').strip()
    if not raw:
        return False
    if _norm_book(raw) in wanted:
        return True
    return _norm_book(book_name(raw)) in wanted


def line_has_tier_one(prices, names=None):
    """True when at least one valid price on the line comes from a tier-one book."""
    for book, price in (prices or {}).items():
        if implied_prob(price) is None:
            continue
        if is_tier_one(book, names=names):
            return True
    return False


def interesting_gap(prices):
    """Best minus worst implied chance across valid prices, or None with fewer than 2."""
    return prob_spread(prices)


def interesting_candidate(prices, rule=None):
    """Describe a qualifying line, or None if it should not flag.

    Qualifies only when there are at least two valid prices, the best-to-worst implied
    chance is at least INTERESTING's 8 pp, and at least one of those prices is from a
    tier-one book. A soft-book-only cluster never flags, even if the gap is large.
    Does not apply the per-game cap (see list_interesting).
    """
    min_gap, _cap, check_at, tier = _interesting_rule(rule)
    vals = []
    for book, price in (prices or {}).items():
        ip = implied_prob(price)
        if ip is None:
            continue
        vals.append((book, price, ip))
    if len(vals) < 2:
        return None
    if not any(is_tier_one(book, names=tier) for book, _price, _ip in vals):
        return None
    short = max(vals, key=lambda t: (t[2], t[0]))   # highest implied chance (shortest price)
    long = min(vals, key=lambda t: (t[2], t[0]))    # lowest implied chance (longest / best payout)
    gap = short[2] - long[2]
    if gap < min_gap:
        return None
    return {
        'gap': gap,
        'short_book': short[0], 'short_price': short[1], 'short_prob': short[2],
        'long_book': long[0], 'long_price': long[1], 'long_prob': long[2],
        'check_line': gap >= check_at,
        'n': len(vals),
        'prices': {b: p for b, p, _ip in vals},
    }


def list_interesting(rows, rule=None):
    """Interesting discrepancies on `rows`, ranked by gap (largest first), top N per game.

    Respects whatever Game / Team filter already narrowed `rows`. Lines that do not
    meet the 8 pp + tier-one rule are omitted. The cap (3) is per game_key. A 25 pp+
    gap is still included and marked check_line=True rather than dropped.
    """
    _min_gap, cap, _check_at, _tier = _interesting_rule(rule)
    cands = []
    for r in (rows or []):
        item = interesting_candidate(r.get('prices') or {}, rule=rule)
        if item is None:
            continue
        cands.append({
            **item,
            'label': r.get('label') or '',
            'market': r.get('market') or '',
            'away': r.get('away') or '',
            'home': r.get('home') or '',
            'start': r.get('start') or '',
            'game_key': r.get('game_key') or '',
        })
    cands.sort(key=lambda x: (-x['gap'], str(x['label']), str(x['game_key']), str(x['market'])))
    kept, counts = [], {}
    for c in cands:
        g = c['game_key']
        if counts.get(g, 0) >= cap:
            continue
        counts[g] = counts.get(g, 0) + 1
        kept.append(c)
    return kept


def interesting_row_keys(items):
    """Identity set used to mark ⚡ on grid rows that made the per-game cap."""
    return {(i.get('game_key') or '', i.get('label') or '', i.get('market') or '') for i in (items or [])}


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


def feed_scope(bookmakers_secret=None, **_ignored):
    """Which books to request: {'bookmakers': '...'} from the optional PROPLINE_BOOKMAKERS secret, else {} (all)."""
    bk = pl.bookmakers_from(bookmakers_secret)
    return {'bookmakers': bk} if bk else {}


def scope_token(params):
    """Cache / fetch identity for QuoteCache's regions slot: 'bookmakers:...' or 'all'."""
    params = params or {}
    if params.get('bookmakers'):
        return 'bookmakers:' + params['bookmakers']
    return ALL_BOOKS_TOKEN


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
    from frame_attrs_v79 import share_attrs   # V7.9: O(1) attrs propagation
    share_attrs(f)
    return f


def fetch_game_lines(api_key, *, regions=None, markets=GAME_MARKETS, timeout=15, session=None, event_cache=None,
                     keep_event=None, key_pool=None, budget=None):
    """PropLine bulk NHL game lines (h2h / spreads / totals, main full-game lines) in the shared quote schema
    (player = ''). ONE request for all events. Signature matches fetch_odds so QuoteCache.get can cache it."""
    if any(m not in LINE_LABELS for m in str(markets).split(',')):
        raise OddsFeedError('Invalid markets configuration')
    data, usage, scope = oapi.fetch_events(api_key, markets, regions=regions, timeout=timeout, session=session,
                                           key_pool=key_pool, budget=budget)
    rows, fetched = [], datetime.now(timezone.utc).isoformat()
    for ev in _items(data):
        eid = str(ev.get('id') or '').strip()
        if not eid or (keep_event is not None and not keep_event(ev)):
            continue
        home, away = team_names.canonical_name(ev.get('home_team')), team_names.canonical_name(ev.get('away_team'))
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
                                 'commence_time': str(ev.get('commence_time') or ''), 'source': pl.PROVIDER})
    n_books = len({r['sportsbook'] for r in rows})
    keys = key_pool.public_status() if (key_pool is not None and key_pool.has_keys()) else []
    return _frame(rows, {'state': 'ok' if rows else 'empty', 'provider': pl.PROVIDER, 'events': len(data),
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


# ------------------------------------------------------------------ normalize + rows

def _fmt_line(v, signed):
    f = american_line(v)
    if f is None:
        return ''
    s = f'{f:g}'
    return ('+' + s if f > 0 else s) if signed else s


def _game_start(game):
    """ISO start time from a slate game dict (schedule or odds-row shape)."""
    if not isinstance(game, dict):
        return ''
    return elp.text(game.get('Start (UTC)') or game.get('start') or game.get('commence_time') or '')


def _quote_games(quotes, day=None):
    """Unique matchups taken from odds rows (home/away + commence_time), so the dropdown still fills when the schedule is empty."""
    out, seen = [], set()
    if not isinstance(quotes, pd.DataFrame) or quotes.empty:
        return out
    for q in quotes.to_dict('records'):
        start = next((v for k in ('commence_time', 'Start (UTC)', 'start') if (v := elp.text(q.get(k)))), '')
        if day is not None:
            # Establish the slate date before deduplication: the same teams can meet again on another day.
            at = elp.stamp(start) if start else None
            quote_day = (at.tz_convert(elp.ET).date().isoformat() if at is not None
                         else elp.text(q.get('game_date')) or elp.text(q.get('slate_date')))
            if quote_day != str(day):
                continue
        away = next((team for k in ('away_team', 'Away', 'away') if (team := hpg._team(q.get(k)))), '')
        home = next((team for k in ('home_team', 'Home', 'home') if (team := hpg._team(q.get(k)))), '')
        if not away or not home or (away, home) in seen:
            continue
        seen.add((away, home))
        key = elp.ident(q.get('event_id') or q.get('game_id') or q.get('Game ID')) or f'{away}@{home}'
        out.append({'away': away, 'home': home, 'start': start, 'key': key,
                    'game': {'Away': away, 'Home': home, 'Start (UTC)': start, 'Game ID': key}})
    return out


def board_slate(games, quotes=None):
    """Unique slate games from the schedule plus any matchups found in odds rows, sorted by start time."""
    primary, have = [], set()
    for s in hpg._slate_games(games):
        start = _game_start(s.get('game')) or elp.text(s.get('start') or '')
        entry = {'away': s['away'], 'home': s['home'], 'key': s['key'], 'start': start, 'game': s.get('game') or {}}
        primary.append(entry)
        have.add((entry['away'], entry['home']))
    for s in _quote_games(quotes):
        pair = (s['away'], s['home'])
        if pair in have:
            for p in primary:
                if (p['away'], p['home']) == pair and not p.get('start') and s.get('start'):
                    p['start'] = s['start']
            continue
        primary.append(s)
        have.add(pair)
    primary.sort(key=lambda s: (s.get('start') or '9999', s['away'], s['home'], str(s.get('key') or '')))
    return primary


def game_label(entry):
    """'AWAY @ HOME · start time ET', or 'AWAY @ HOME' when the start time is unknown."""
    base = f"{entry['away']} @ {entry['home']}"
    t = _time(entry.get('start') or _game_start(entry.get('game')))
    return f'{base} · {t}' if t else base


def labeled_slate(games, quotes=None):
    """[(selectbox label, slate entry), ...] in start-time order. Labels are unique."""
    out, seen = [], {GAME_ALL}
    for s in board_slate(games, quotes):
        label = game_label(s)
        if label in seen:
            label = f"{label} ({s['key']})"
        seen.add(label)
        out.append((label, s))
    return out


def _aliases(label, entry):
    """Labels that should resolve to this matchup, including the older 'AWAY @ HOME' form without a time."""
    bare = f"{entry['away']} @ {entry['home']}"
    keyed = f"{bare} ({entry['key']})"
    return (label, bare, keyed, f"{label} ({entry['key']})")


def canonical_game_choice(choice, games, quotes=None):
    """Map a stored or typed label (with or without a start time) to the current selectbox label, or All games."""
    if not choice or choice == GAME_ALL:
        return GAME_ALL
    want = elp.text(choice)
    for label, s in labeled_slate(games, quotes):
        if want in _aliases(label, s) or want.casefold() == label.casefold():
            return label
    return GAME_ALL


def game_choices(games, quotes=None):
    """Selectbox labels for the Game filter: All games first, then each slate matchup sorted by start time."""
    return [GAME_ALL] + [label for label, _s in labeled_slate(games, quotes)]


def game_key_for(games, choice, quotes=None):
    """Slate game_key for a game_choices() label, or '' for All games / an unknown label."""
    if not choice or choice == GAME_ALL:
        return ''
    want = elp.text(choice)
    for label, s in labeled_slate(games, quotes):
        if want in _aliases(label, s) or want.casefold() == label.casefold():
            return s['key']
    return ''


def games_from_quotes(quotes, day=None):
    """Schedule-shaped game dicts taken from odds rows (home/away + commence_time).

    Used when the saved slate snapshot is missing, so a working PropLine feed is not wiped
    with "event not on this slate" / "No games on this slate". When day is supplied,
    an Eastern start date or explicit matching date is required.
    """
    return [{'Game ID': s['key'], 'Away': s['away'], 'Home': s['home'],
             'Start (UTC)': s.get('start') or '', 'Status': 'FUT'}
            for s in _quote_games(quotes, day)]


def merge_slate_games(games, quotes=None):
    """Snapshot/schedule games plus any matchups found only in the odds rows, in that order."""
    out = [g for g in (games or []) if isinstance(g, dict)]
    have = {(s['away'], s['home']) for s in hpg._slate_games(out)}
    for g in games_from_quotes(quotes):
        if (g['Away'], g['Home']) not in have:
            out.append(g)
            have.add((g['Away'], g['Home']))
    return out


def team_choices(games, quotes=None):
    """Selectbox labels for the Team filter: All teams first, then every team on the slate, A–Z by code."""
    codes = sorted({t for s in board_slate(games, quotes) for t in (s['away'], s['home'])})
    out = [TEAM_ALL]
    for c in codes:
        name = team_names.canonical_name(c) if team_names.is_team(c) else (elp.TEAM_NAMES.get(c) or '')
        out.append(f'{c} · {name}' if name else c)
    return out


def team_code_for(choice):
    """Team code for a team_choices() label, or '' for All teams / an unknown label."""
    if not choice or choice == TEAM_ALL:
        return ''
    raw = elp.text(choice)
    code = raw.split('·', 1)[0].strip().upper()
    mapped = hpg._team(code) or hpg._team(raw)
    return mapped or (code if code.isalpha() and 2 <= len(code) <= 3 else '')


def canonical_team_choice(choice, games, quotes=None):
    """Map a stored code or label to the current Team selectbox label, or All teams."""
    code = team_code_for(choice)
    if not code:
        return TEAM_ALL
    for label in team_choices(games, quotes):
        if team_code_for(label) == code:
            return label
    return TEAM_ALL


def game_choice_for_team(team_choice, games, quotes=None):
    """The one matchup on the slate that includes this team, or All games if none or more than one."""
    code = team_code_for(team_choice)
    if not code:
        return GAME_ALL
    hits = [(label, s) for label, s in labeled_slate(games, quotes) if code in (s['away'], s['home'])]
    return hits[0][0] if len(hits) == 1 else GAME_ALL


def sync_game_and_team(game_choice, team_choice, games, quotes=None, changed='game'):
    """Keep the Game and Team selectboxes in agreement. The game is the only filter path.

    changed='team': picking a team sets the game to that team's matchup (All teams leaves the game as-is).
    changed='game': picking All games clears the team; picking a matchup that does not include the current
    team clears the team. Returns (canonical game label, canonical team label).
    """
    game_choice = canonical_game_choice(game_choice, games, quotes)
    team_choice = canonical_team_choice(team_choice, games, quotes)
    if changed == 'team':
        if team_choice == TEAM_ALL:
            return game_choice, TEAM_ALL
        return game_choice_for_team(team_choice, games, quotes), team_choice
    # changed == 'game' (default)
    if game_choice == GAME_ALL:
        return GAME_ALL, TEAM_ALL
    code = team_code_for(team_choice)
    if code:
        key = game_key_for(games, game_choice, quotes)
        entry = next((s for label, s in labeled_slate(games, quotes) if label == game_choice or s['key'] == key), None)
        if entry is None or code not in (entry['away'], entry['home']):
            return game_choice, TEAM_ALL
    return game_choice, team_choice


def migrate_board_filters(state, games, quotes=None):
    """Update leftover session_state from older board filters. Drops the free-text search key.

    If v61_obd_search held a team code/name or a matchup label, that selection is applied (team wins when both
    could match, then game). Stale game labels without a start time are upgraded. Missing or unknown values
    fall back to All games / All teams. Mutates `state` and returns it.
    """
    if state is None:
        return state
    search = elp.text(state.pop('v61_obd_search', None) or '')
    if search:
        team_hit = canonical_team_choice(search, games, quotes)
        game_hit = canonical_game_choice(search, games, quotes)
        if team_hit != TEAM_ALL and 'v61_obd_team' not in state:
            state['v61_obd_team'] = team_hit
            g, t = sync_game_and_team(state.get('v61_obd_game', GAME_ALL), team_hit, games, quotes, changed='team')
            state['v61_obd_game'], state['v61_obd_team'] = g, t
        elif game_hit != GAME_ALL and not state.get('v61_obd_game'):
            state['v61_obd_game'] = game_hit
    if 'v61_obd_game' in state:
        state['v61_obd_game'] = canonical_game_choice(state.get('v61_obd_game'), games, quotes)
    if 'v61_obd_team' in state:
        state['v61_obd_team'] = canonical_team_choice(state.get('v61_obd_team'), games, quotes)
    return state



def normalize(quotes, games, day, now=None, market_filter=MARKET_FILTERS[0]):
    """Shared-schema quotes -> canonical rows for the board, scoped to the slate date (every game).
    Started and finished games stay in; the optional Pre-game only filter drops them later.
    A missing snapshot is not fatal: matchups are taken from the odds rows themselves.
    -> (list of dicts, report)."""
    now = now or datetime.now(timezone.utc)
    report = {'received': len(quotes) if isinstance(quotes, pd.DataFrame) else 0, 'excluded': Counter()}
    out = []
    if not isinstance(quotes, pd.DataFrame) or quotes.empty:
        return out, report
    # Only fill the slate from odds rows when no schedule/snapshot games were given. A provided
    # slate still filters out off-slate events (test_started_games_and_off_slate_events_are_excluded).
    slate = hpg._slate_games(games)
    if not slate:
        slate = hpg._slate_games(games_from_quotes(quotes, day))
    want_lines = LINE_FILTERS.get(market_filter, ())
    want_props = market_filter in (ANYTIME_GOAL, FIRST_GOAL, 'All player props', 'Everything')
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
        first = elp.name_key(mk) in FIRST_GOAL_KEYS
        sel = elp.text(q.get('selection'))
        if not is_line:
            if market_filter == ANYTIME_GOAL and not anytime:
                continue
            if market_filter == FIRST_GOAL and not first:
                continue   # First goal is its own market: never mixed with Anytime goal
            if (anytime or first) and (sel.casefold() != 'yes' or elp.ident(q.get('line'))):
                report['excluded']['not the Yes side of ' + ('first goal' if first else 'anytime goal')] += 1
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
        quote_jersey = None
        if not is_line:
            # Strip trailing '(COL)' / '#25' from the name; use the suffix as team only when none was given.
            clean, suffix_team, quote_jersey = oddsc.parse_name_suffix(player)
            player = oddsc.book_player_name(player, player_id=elp.text(q.get('player_id'))) or clean or player
            if not team_code:
                team_code = suffix_team or ''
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
            mname = 'Anytime goal' if anytime else ('First goal' if first else elp.text(mk).replace('player_', '').replace('_', ' ').title())
            market = mname
            ln = elp.text(q.get('line'))
            label = player + ('' if (anytime or first) else f' · {sel}{" " + ln if ln else ""}')
            nkey = oddsc.norm_name(player) or elp.name_key(player)
            order = (3, mname, nkey, sel.casefold(), american_line(ln) or 0)
            line = ln
            # Key on normalized name + team so Stützle/Stutzle and J.T./JT merge; team keeps
            # two different players on opposite sides of the game from collapsing.
            ident = (s['key'], market, nkey, team_code, sel.casefold(), line, quote_jersey)
        out.append({'game_key': s['key'], 'away': s['away'], 'home': s['home'], 'start': s['game'].get('start') or s['game'].get('Start (UTC)'),
                    'kind': 'line' if is_line else 'prop', 'market': market, 'label': label, 'order': order,
                    'ident': ident, 'book': book, 'price': price, 'player': player, 'team_code': team_code, 'line': line,
                    'updated': elp.text(q.get('updated_at')), 'source': elp.text(q.get('source')) or 'CSV',
                    'state': state, 'quote_jersey': quote_jersey, 'selection': sel})
    report['excluded'] = dict(report['excluded'])
    return out, report


def _newer_price(old_when, new_when):
    return old_when == 'missing' or (new_when is not None and (old_when is None or new_when > old_when))


def _put_price(g, book, price, when, source):
    old = g['when'].get(book, 'missing')
    if _newer_price(old, when):
        g['prices'][book], g['when'][book], g['src'][book] = price, when, source


def jersey_index(rankings, roster_maps=None):
    """Name+team -> sweater number, from the same source the Numbers / Life Path tab uses.

    `rankings` is the slate snapshot's ranked-player list (Jersey / Player / Team columns, already
    filled from the public NHL roster feed). Optional `roster_maps` ({team: {pid: n}}, the
    v55_rosters_cached shape) fills any still-missing numbers. No paid API calls.
    """
    import jersey_v61 as jy
    recs = [dict(r) for r in (rankings or []) if isinstance(r, dict)]
    if roster_maps:
        recs = jy.fill_records(recs, jy.merge_maps(roster_maps))
    out = []
    for r in recs:
        name = str(r.get('Player') or r.get('player') or '').strip()
        num = jy.norm(r.get('Jersey') if 'Jersey' in r else r.get('jersey'))
        if not name or num is None:
            continue
        team = (hpg._team(r.get('Team') or r.get('team')) or str(r.get('Team') or r.get('team') or '').strip().upper())
        raw_pid = r.get('Player ID') if 'Player ID' in r else r.get('player_id')
        try:
            pid = int(float(raw_pid)) if raw_pid is not None and str(raw_pid).strip() != '' else None
        except (TypeError, ValueError):
            pid = None
        name = oddsc.book_player_name(name, jersey=num, player_id=pid)
        out.append({'name': name, 'nkey': oddsc.norm_name(name), 'team': team, 'jersey': num, 'pid': pid})
    return out


def _roster_hits(player, team, index, game_teams=()):
    """Matching jersey_index entries for player (+ optional team / game_teams)."""
    if not index or not player:
        return []
    team = (hpg._team(team) or str(team or '').strip().upper())
    nkey = oddsc.norm_name(player)
    parts = nkey.split()
    last = parts[-1] if len(parts) >= 2 else ''
    hits = []
    for e in index:
        ek = e.get('nkey')
        if not ek:
            continue
        if ek != nkey:
            ep = ek.split()
            # Fast surname skip: names_alias() requires matching surname (or spaced apostrophe particle).
            if not last or len(ep) < 2 or (ep[-1] != last and not last.endswith(ep[-1]) and not ep[-1].endswith(last)):
                continue
            if not oddsc.names_alias(player, e.get('name') or ''):
                continue
        if team and e.get('team') and team != e['team']:
            continue
        hits.append(e)
    if team:
        scoped = [e for e in hits if e.get('team') == team]
        hits = scoped or []
    elif game_teams:
        scoped = [e for e in hits if e.get('team') in game_teams]
        if scoped:
            hits = scoped
    return hits


def lookup_jersey(player, team, index):
    """Sweater number for this player+team, or None when unknown or ambiguous."""
    hits = _roster_hits(player, team, index)
    nums = {e['jersey'] for e in hits if e.get('jersey') is not None}
    return nums.pop() if len(nums) == 1 else None


def _roster_identity(player, team, index, game_teams=()):
    """Resolve player (+ optional team / game_teams) to a unique jersey_index entry, or None."""
    if not index or not player:
        return None
    ri = index if isinstance(index, oddsc.RosterIndex) else oddsc.RosterIndex(index)
    return ri.resolve(player, team, game_teams=game_teams)


def _lookup_official_name(player, team, index, game_teams=()):
    """Official NHL roster spelling from jersey_index when uniquely matched, else ''."""
    entry = _roster_identity(player, team, index, game_teams=game_teams)
    return entry.get('name') or '' if entry else ''


def _initial_roster_ambiguous(pa, pb, team, index, game_teams=()):
    """True when jersey_index shows >1 distinct player on the team/game sharing this initial + surname."""
    if not index:
        return False
    ka, kb = oddsc.norm_name(pa), oddsc.norm_name(pb)
    parts_a, parts_b = ka.split(), kb.split()
    if len(parts_a) < 2 or len(parts_b) < 2:
        return False
    init = parts_a[0][0]
    surname = parts_a[1:]
    team = (hpg._team(team) or str(team or '').strip().upper())
    matched_keys = set()
    for e in index:
        ek = e.get('nkey') or ''
        ep = ek.split()
        if len(ep) < 2 or ep[1:] != surname or not ep[0].startswith(init):
            continue
        et = e.get('team') or ''
        if team and et and et != team:
            continue
        if not team and game_teams and et and et not in game_teams:
            continue
        matched_keys.add((ek, et))
    return len(matched_keys) > 1


def _quote_jersey(c):
    try:
        import jersey_v61 as jy
        return jy.norm(c.get('quote_jersey') if isinstance(c, dict) else None)
    except Exception:
        j = (c or {}).get('quote_jersey') if isinstance(c, dict) else None
        return int(j) if isinstance(j, int) or (isinstance(j, str) and j.isdigit()) else None


def _jersey_conflict(a, b, index, memo=None):
    """True when two alias-compatible groups carry conflicting jersey numbers.

    A matching number is a confirming signal only: it never merges groups on its own.
    Quote suffixes and roster numbers are both consulted; a mismatch blocks the merge.
    """
    qa, qb = _quote_jersey(a), _quote_jersey(b)
    if qa is not None and qb is not None and qa != qb:
        return True
    # V7.9: ``memo`` ({(player, team): jersey}, one per merge pass over the same index) skips repeat index scans.
    look = lookup_jersey if memo is None else (lambda p, t, i: memo[(p, t)] if (p, t) in memo
                                                else memo.setdefault((p, t), lookup_jersey(p, t, i)))
    ra = look(a.get('player') or a.get('label'), a.get('team_code'), index)
    rb = look(b.get('player') or b.get('label'), b.get('team_code'), index)
    if ra is not None and rb is not None and ra != rb:
        return True
    if qa is not None and rb is not None and qa != rb:
        return True
    if qb is not None and ra is not None and qb != ra:
        return True
    return False


def _merge_alias_groups(groups, jerseys=None, _ri=None):
    """Second pass: merge prop groups whose names are aliases (Mitch/Mitchell), unique initial+surname,
    or resolve to the same NHL roster identity on the same game + market + line.
    Teams must be compatible (same code, or one missing). Conflicting jersey numbers block the merge.
    Line markets are left alone."""
    by_market, merged = {}, {}
    _jersey_memo = {}   # V7.9: lookup_jersey results for this pass (same index throughout)
    ri = _ri if _ri is not None else (oddsc.RosterIndex(jerseys) if jerseys else None)
    for ident, g in groups.items():
        c = g['c']
        if c['kind'] == 'line':
            merged[ident] = g
            continue
        scope = (c['game_key'], c['market'], (c.get('selection') or '').casefold(), c.get('line') or '')
        by_market.setdefault(scope, []).append((ident, g))

    def _fold_into(root, g):
        root['names'].extend(g['names'])
        qa, qb = _quote_jersey(root['c']), _quote_jersey(g['c'])
        root['c'] = dict(root['c'], team_code=root['c'].get('team_code') or g['c'].get('team_code') or '',
                         quote_jersey=qa if qa is not None else qb)
        for book, price in g['prices'].items():
            _put_price(root, book, price, g['when'].get(book), g['src'].get(book, ''))

    def compatible(a, b):
        ca, cb = a[1]['c'], b[1]['c']
        ta, tb = ca.get('team_code'), cb.get('team_code')
        if ta and tb and ta != tb:
            return False
        pa, pb = ca.get('player') or ca['label'], cb.get('player') or cb['label']
        game_teams = tuple(t for t in (ca.get('away'), ca.get('home')) if t)
        if oddsc.names_alias(pa, pb):
            matched = True
        elif oddsc.initial_surname_match(pa, pb):
            matched = not (ri and ri.initial_ambiguous(pa, pb, ta or tb, game_teams=game_teams))
        elif ri:
            ra = ri.resolve(pa, ta, game_teams=game_teams)
            rb = ri.resolve(pb, tb, game_teams=game_teams)
            matched = (ra is not None and rb is not None and oddsc._entry_id(ra) == oddsc._entry_id(rb))
        else:
            matched = False
        return matched and not _jersey_conflict(ca, cb, jerseys, memo=_jersey_memo)

    for candidates in by_market.values():
        scope_roots = []
        for cluster in oddsc.name_groups(candidates, compatible):
            ident, root = cluster[0]
            for _, g in cluster[1:]:
                _fold_into(root, g)
            scope_roots.append((ident, root))
        # Cheap runtime guard: any two rows in the same scope resolving to the same roster identity merge.
        if ri and len(scope_roots) > 1:
            by_rid = {}
            for ident, root in scope_roots:
                rc = root['c']
                gt = tuple(t for t in (rc.get('away'), rc.get('home')) if t)
                entry = ri.resolve(rc.get('player') or rc['label'], rc.get('team_code'), game_teams=gt)
                if entry is not None:
                    rid = oddsc._entry_id(entry)
                    prev = by_rid.get(rid)
                    if prev is not None and not _jersey_conflict(prev['c'], rc, jerseys, memo=_jersey_memo):
                        ta, tb = prev['c'].get('team_code'), rc.get('team_code')
                        if not ta or not tb or ta == tb:
                            _fold_into(prev, root)
                            continue
                    by_rid[rid] = root
                merged[ident] = root
        else:
            for ident, root in scope_roots:
                merged[ident] = root
    return merged


def build_rows(canon, tight=TIGHT_DEFAULT, disc=DISC_DEFAULT, jerseys=None):
    """Canonical rows -> board rows (one per identical line), newest price per book wins.
    Player props are keyed on norm_name + team, then alias-merged (Mitch/Mitchell) within a game.
    jerseys: optional jersey_index(...) from snapshot rankings; attached as row['jersey'] (None if unknown)."""
    groups = {}
    for c in canon:
        g = groups.setdefault(c['ident'], {'c': c, 'prices': {}, 'when': {}, 'src': {}, 'names': []})
        if c.get('player') or c.get('label'):
            g['names'].append(c.get('player') or c['label'])
        w = elp.stamp(c['updated'])   # V7.9: memoized pd.to_datetime(utc, coerce) (same Timestamp / None)
        _put_price(g, c['book'], c['price'], w, c['source'])
    ri = oddsc.RosterIndex(jerseys) if jerseys else None
    groups = _merge_alias_groups(groups, jerseys, _ri=ri)
    rows = []
    for g in groups.values():
        c, prices = g['c'], g['prices']
        game_teams = tuple(t for t in (c.get('away'), c.get('home')) if t)
        roster_entry = None
        if c['kind'] != 'line' and g.get('names'):
            shown = oddsc.display_name(*g['names'], c.get('player') or c.get('label'))
            if shown and ri:
                roster_entry = ri.resolve(shown, c.get('team_code'), game_teams=game_teams)
                official = roster_entry.get('name') if roster_entry else ''
                if official:
                    # Prefer official NHL spelling (e.g. 'Mike Matheson' over 'Michael Matheson'),
                    # while preserving quote diacritics when the match key is already identical
                    # (e.g. 'Frédérick Gaudreau' vs ASCII 'Frederick Gaudreau').
                    if oddsc.norm_name(official) != oddsc.norm_name(shown) or sum(ord(ch) > 127 for ch in official) >= sum(ord(ch) > 127 for ch in shown):
                        shown = official
            if shown:
                team_filled = c.get('team_code') or (roster_entry.get('team') if roster_entry else '') or ''
                c = dict(c, label=shown + c['label'][len(c['player']):], player=shown, team_code=team_filled)
        sp = spread_cents(prices.values())
        best, worst = best_books(prices), best_worst(prices)[1]
        jersey = None if c.get('kind') == 'line' else (
            lookup_jersey(c.get('player') or c.get('label'), c.get('team_code'), jerseys)
            or (roster_entry.get('jersey') if roster_entry else None)
        )
        rows.append({'game_key': c['game_key'], 'away': c['away'], 'home': c['home'], 'start': c['start'], 'kind': c['kind'],
                     'market': c['market'], 'label': c['label'], 'order': c['order'], 'prices': prices, 'sources': g['src'],
                     'n': len(prices), 'spread': sp, 'flag': flag(sp, len(prices), tight, disc), 'best': best, 'worst': worst,
                     'state': c.get('state') or 'pre', 'team_code': c.get('team_code') or '', 'jersey': jersey})
    rows.sort(key=lambda r: (str(r['start'] or ''), r['game_key'], r['order'], r['label']))
    return rows


def audit_duplicates(rows, jerseys=None):
    """Audit rendered board rows across all games/markets/lines for remaining same-player duplicates.

    Pre-indexes the roster once (O(1) lookup) and groups by (game, market, line_suffix, folded surname)
    and by resolved roster ID so auditing a full 9,000-row multi-market slate takes milliseconds.
    """
    ri = oddsc.RosterIndex(jerseys) if jerseys else None
    by_rid = {}
    by_surname = {}
    findings = []
    seen_pairs = set()

    def _record(gk, mk, suf, reason, pa, ra, pb, rb):
        pk = (gk, mk, suf, tuple(sorted((pa, pb))))
        if pk in seen_pairs:
            return
        seen_pairs.add(pk)
        findings.append({
            'game_key': gk, 'market': mk, 'line_suffix': suf, 'reason': reason,
            'a': pa, 'b': pb, 'team_a': ra.get('team_code') or '', 'team_b': rb.get('team_code') or '',
            'jersey_a': ra.get('jersey'), 'jersey_b': rb.get('jersey'),
        })

    for r in rows or []:
        if r.get('kind') != 'prop':
            continue
        parts = str(r.get('label') or '').split(' · ', 1)
        pname, suf = parts[0], (parts[1] if len(parts) > 1 else '')
        gk, mk = r.get('game_key'), r.get('market')
        ta = r.get('team_code') or ''
        gt = tuple(t for t in (r.get('away'), r.get('home')) if t)
        if ri:
            entry = ri.resolve(pname, ta, game_teams=gt)
            if entry is not None:
                rk = (gk, mk, suf, oddsc._entry_id(entry))
                prev = by_rid.get(rk)
                if prev is not None:
                    pp, pr = prev
                    tb = pr.get('team_code') or ''
                    ja, jb = r.get('jersey'), pr.get('jersey')
                    if (not ta or not tb or ta == tb) and (ja is None or jb is None or ja == jb):
                        _record(gk, mk, suf, 'same_roster_id', pp, pr, pname, r)
                else:
                    by_rid[rk] = (pname, r)
        toks = oddsc.norm_name(pname).split()
        if len(toks) >= 2:
            by_surname.setdefault((gk, mk, suf, toks[-1]), []).append((pname, toks, r))

    for (gk, mk, suf, _last), items in by_surname.items():
        if len(items) < 2:
            continue
        for i in range(len(items)):
            pa, ka, ra = items[i]
            for j in range(i + 1, len(items)):
                pb, kb, rb = items[j]
                ta, tb = ra.get('team_code') or '', rb.get('team_code') or ''
                if ta and tb and ta != tb:
                    continue
                ja, jb = ra.get('jersey'), rb.get('jersey')
                if ja is not None and jb is not None and ja != jb:
                    continue
                if oddsc.names_alias(pa, pb):
                    _record(gk, mk, suf, 'names_alias', pa, ra, pb, rb)
                elif (ka[1:] == kb[1:] and len(ka[0]) >= 4 and len(kb[0]) >= 4 and ka[0][0] == kb[0][0]
                        and frozenset({ka[0], kb[0]}) not in oddsc.GUARDED_FIRST_PAIRS
                        and oddsc.edit_distance_one(ka[0], kb[0])):
                    _record(gk, mk, suf, 'first_name_edit1', pa, ra, pb, rb)
    return findings


def books(rows):
    """Preferred books first (FanDuel, DraftKings, BetMGM, Caesars, Fanatics) when quoted, then others by row count."""
    cnt = Counter(b for r in rows for b in r['prices'])
    return [b for b in PREFERRED if b in cnt] + sorted((b for b in cnt if b not in PREFERRED), key=lambda b: (-cnt[b], b))


def _row_has_disc(prices, disc=DISC_DEFAULT, red=RED_DEFAULT):
    """True when any book on the row is amber or red (off the other books)."""
    return any(m in ('amber', 'red') for m in classify_books(prices, disc=disc, red=red).values())


def is_mgm_333(row):
    return row.get('kind') == 'prop' and (row.get('prices') or {}).get('BetMGM') == 333


def filter_rows(rows, flag_filter='All', search='', game_key='', pregame_only=False):
    want_disc = flag_filter == 'Discrepancy'
    want_legacy_tight = flag_filter == 'Tight'   # paper-log / older callers: flag() with TIGHT_DEFAULT
    want_tight = flag_filter == 'Tight only'     # board UI: is_tight_cluster (TIGHT_CLUSTER)
    q = str(search or '').strip().casefold()
    want_game = str(game_key or '')
    out = []
    for r in rows:
        if pregame_only and r.get('state') != 'pre':
            continue
        if want_game and r.get('game_key') != want_game:
            continue
        if flag_filter == MGM_333_FILTER and not is_mgm_333(r):
            continue
        if want_disc and not _row_has_disc(r['prices']):
            continue
        if want_legacy_tight and r['flag'] != 'tight':
            continue
        if want_tight and not is_tight_cluster(r['prices']):
            continue
        if q:
            names = ' '.join([r['away'], r['home'], f"{r['away']}@{r['home']}", f"{r['away']} @ {r['home']}", r['label'],
                              team_names.canonical_name(r['away']), team_names.canonical_name(r['home'])]).casefold()
            if q not in names:
                continue
        out.append(r)
    return out


# ------------------------------------------------------------------ empty states

def empty_reason(market_filter, source, has_key, live_error, shared_error, quotes, report, games, now=None, lines_error=None,
                 n_rows_unfiltered=0, pregame_only=False, game_key='', n_game_rows=None, game_label=''):
    """(title, body) when the board has no rows; reuses the Home price-gap reasons for the prop feed."""
    now = now or datetime.now(timezone.utc)
    slate = [g for g in (games or []) if isinstance(g, dict)]
    if not slate:
        return 'No games on this slate', 'There are no NHL games on the selected date, so there is nothing to compare.'
    if pregame_only and all(game_state(g, now) != 'pre' for g in slate):
        return ('Every game has started',
                'All of tonight’s games have started or finished. Switch Games shown to All games to see prices '
                'on started games, or come back for the next slate.')
    if game_key and n_game_rows == 0:
        named = elp.text(game_label) or 'this game'
        return ('No odds yet for this game',
                f'No sportsbook prices are in yet for {named}. The game is on the slate; check back after the next '
                '30-minute refresh.')
    if n_rows_unfiltered:
        return 'No lines match these filters', 'Try All, or turn off the Discrepancy or Tight only filter.'
    lines = market_filter in LINE_FILTERS
    if market_filter == FIRST_GOAL:
        if not has_key and source != 'Uploaded CSV':
            return ('First-goal prices need an odds key',
                    'First goal scorer prices come from PropLine. Add PROPLINE_API_KEY in app secrets to load them; nothing is invented.')
        if live_error:
            return 'First-goal prices unavailable', f'{live_error} No prices are shown; nothing is invented.'
        return ('No first-goal prices yet',
                'The feed has no first-goal prices for tonight’s games yet. Books often post this market closer to puck drop. '
                'Nothing is invented; check back after the next 30-minute refresh, or switch Market to Anytime goal.')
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


# ------------------------------------------------------------------ callouts (tightest / favorite / outliers)

def _american_from_scale(s):
    """Inverse of cents_scale, rounded to an American price. 0 -> +100 (even money)."""
    if s is None:
        return None
    if s > 0:
        return int(round(s + 100))
    if s < 0:
        return int(round(s - 100))
    return 100


def _best_posted(prices):
    """(book, price) for the highest American payout; stable alphabetical book name on a tie. None if empty."""
    books = best_books(prices) or {b for b, p in prices.items() if cents_scale(p) is not None}
    if not books:
        return None, None
    book = sorted(books)[0]
    return book, prices[book]


def tightest_consensus(rows):
    """Line whose books agree most closely: smallest spread_cents among rows with 2+ books, else None.

    Ties go to more books, then earlier start, then the player/line label. Includes the best available price.
    """
    cands = [r for r in (rows or []) if int(r.get('n') or 0) >= 2 and r.get('spread') is not None]
    if not cands:
        return None
    cands.sort(key=lambda r: (r['spread'], -int(r.get('n') or 0), str(r.get('start') or ''), str(r.get('label') or '')))
    r = cands[0]
    book, price = _best_posted(r['prices'])
    return {'label': r['label'], 'market': r.get('market') or '', 'away': r.get('away') or '', 'home': r.get('home') or '',
            'start': r.get('start') or '', 'game_key': r.get('game_key') or '', 'spread': r['spread'],
            'n': r['n'], 'best_book': book, 'best_price': price, 'row': r}


def shortest_favorite(rows):
    """Most likely outcome on the current board by consensus (median cents_scale), else None.

    Shortest-priced = lowest median American payout (highest implied chance). Display-only and based on odds,
    not the model. Tie-break: more books, then earlier start, then label. The posted shortest price is also
    included so the card can name a book.
    """
    best = None
    for r in (rows or []):
        scs = [cents_scale(p) for p in (r.get('prices') or {}).values()]
        scs = [s for s in scs if s is not None]
        if not scs:
            continue
        mid = _median(scs)
        if mid is None:
            continue
        key = (mid, -int(r.get('n') or 0), str(r.get('start') or ''), str(r.get('label') or ''))
        if best is None or key < best[0]:
            book = min((b for b in r['prices'] if cents_scale(r['prices'][b]) is not None),
                       key=lambda b: (cents_scale(r['prices'][b]), b))
            best = (key, r, mid, book, r['prices'][book])
    if best is None:
        return None
    _key, r, mid, book, price = best
    return {'label': r['label'], 'market': r.get('market') or '', 'away': r.get('away') or '', 'home': r.get('home') or '',
            'start': r.get('start') or '', 'game_key': r.get('game_key') or '', 'consensus': _american_from_scale(mid),
            'best_book': book, 'best_price': price, 'n': r.get('n') or 0, 'based_on': 'odds', 'row': r}


def _row_id(r):
    return (r.get('game_key') or '', r.get('label') or '', r.get('market') or '')


def per_game_marks(rows):
    """Per-game 🎯 tightest consensus and ⭐ shortest-priced favorite, same rules as the top cards.

    Grouped by (game_key, market) so Anytime and First goal stay separate. At most one of each
    mark per group. Tightest needs 2+ books, so a game with too few books gets no 🎯. Ties use
    the same deterministic order as tightest_consensus / shortest_favorite.
    -> {row_id: set of 'cons' and/or 'fav'}
    """
    groups = {}
    for r in rows or []:
        groups.setdefault((r.get('game_key') or '', r.get('market') or ''), []).append(r)
    out = {}
    for group in groups.values():
        tight = tightest_consensus(group)
        fav = shortest_favorite(group)
        if tight and tight.get('row') is not None:
            out.setdefault(_row_id(tight['row']), set()).add('cons')
        if fav and fav.get('row') is not None:
            out.setdefault(_row_id(fav['row']), set()).add('fav')
    return out


def list_outliers(rows, disc=DISC_DEFAULT, red=RED_DEFAULT, limit=8):
    """Biggest off-consensus books (amber > 20¢, red > 40¢ from the median of the other books).

    Each item: label, book, price, consensus (median of the others as an American price), gap (cents), mark.
    Sorted by gap descending. Best-price cells are never outliers (they stay green).
    """
    out = []
    for r in (rows or []):
        prices = r.get('prices') or {}
        marks = classify_books(prices, disc=disc, red=red)
        for book, mark in marks.items():
            if mark not in ('amber', 'red'):
                continue
            price = prices[book]
            sc = cents_scale(price)
            others = [cents_scale(p) for k, p in prices.items() if k != book]
            others = [s for s in others if s is not None]
            mid = _median(others)
            gap = None if sc is None or mid is None else abs(sc - mid)
            out.append({'label': r.get('label') or '', 'market': r.get('market') or '',
                        'away': r.get('away') or '', 'home': r.get('home') or '',
                        'book': book, 'price': price, 'consensus': _american_from_scale(mid),
                        'gap': gap, 'mark': mark, 'game_key': r.get('game_key') or ''})
    out.sort(key=lambda x: (-(x['gap'] if x['gap'] is not None else -1), x['label'], x['book']))
    return out[: max(0, int(limit))]



def _ico():
    return '<span class="obd-call-ico" aria-hidden="true"></span>'


def _sym(emoji):
    """Decorative card/legend emoji; hidden from the accessibility tree. Heading text stays visible."""
    return f'<span class="obd-sym" aria-hidden="true">{emoji}</span>'


def _none():
    return '<p class="obd-none">None tonight</p>'


def _interesting_html(items, e=None):
    """Interesting discrepancies card. Always rendered; muted 'None tonight' when empty."""
    e = e or (lambda x: html.escape(str(x)))
    head = f'<h4>{_ico()}Interesting discrepancies</h4>'
    if not items:
        body = _none()
    else:
        int_items = []
        for o in items:
            gap_txt = f'{o["gap"] * 100:.1f} pp'
            long_p = _p(o['long_price'])
            short_p = _p(o['short_price'])
            why = (f'{e(o["long_book"])} {e(long_p)} ({o["long_prob"] * 100:.1f}%) vs '
                   f'{e(o["short_book"])} {e(short_p)} ({o["short_prob"] * 100:.1f}%) · {e(gap_txt)} gap')
            check = ' · check line' if o.get('check_line') else ''
            cls = ' class="obd-int-check"' if o.get('check_line') else ''
            int_items.append(
                f'<li{cls}><span class="obd-li-name">{e(o["label"])}</span>'
                f'<span class="obd-li-meta">{e(o["market"])} · {e(o["away"])} @ {e(o["home"])}</span>'
                f'<span class="obd-li-stat">{why}{e(check)}</span></li>'
            )
        body = f'<ul class="obd-call-list">{"".join(int_items)}</ul>'
    return f'<article class="obd-call obd-int" aria-label="Interesting discrepancies">{head}{body}</article>'


def _outliers_html(outs, e=None):
    """Outliers card. Always rendered; muted 'None tonight' when empty."""
    e = e or (lambda x: html.escape(str(x)))
    head = f'<h4>{_ico()}Outliers</h4>'
    if not outs:
        body = _none()
    else:
        items = []
        for o in outs:
            gap = '—' if o['gap'] is not None and o['gap'] != o['gap'] else (
                f'{int(round(o["gap"]))}¢' if o['gap'] is not None else '—')
            kind = 'way off' if o['mark'] == 'red' else 'off'
            cons = _p(o['consensus']) if o.get('consensus') is not None else '—'
            items.append(
                f'<li class="obd-out-{e(o["mark"])}"><span class="obd-li-name">{e(o["label"])}</span>'
                f'<span class="obd-li-stat">{e(o["book"])} {e(_p(o["price"]))}'
                f' vs consensus {e(cons)} · {e(gap)} {e(kind)}</span></li>'
            )
        body = f'<ul class="obd-call-list">{"".join(items)}</ul>'
    return f'<article class="obd-call obd-out" aria-label="Outliers">{head}{body}</article>'


def _lead(text, market='', tag='p'):
    """One-line section lead-in; names the selected market when there is one ('Where books agree · First goal scorer.')."""
    body = html.escape(text) + (f' · {html.escape(market)}' if market else '') + '.'
    return f'<{tag} class="obd-lead">{body}</{tag}>'


def _section(kind, title, market, inner):
    """One bordered section box with the narrative lead as its header."""
    label = html.escape(title)
    return (f'<section class="obd-sec obd-sec-{kind}" aria-label="{label}">'
            f'{_lead(title, market, tag="h3")}{inner}</section>')


def callouts_html(rows, disc=DISC_DEFAULT, red=RED_DEFAULT, interesting=None, market=''):
    """Four labeled cards: Tightest consensus, Shortest-priced favorite, Interesting discrepancies, Outliers.

    Tightest consensus, Shortest-priced favorite and Outliers stay based on `rows` (the current
    board view). The Interesting list may be passed in separately so it can be computed from
    the game/team-scoped lines, not the Show filter. Cards stay visible when a section is
    empty (muted "None tonight"), except this block is omitted entirely when there are no
    rows and no interesting lines (the board is already in its empty state).
    """
    if interesting is None:
        interesting = list_interesting(rows)
    if not rows and not interesting:
        return ''
    e = lambda x: html.escape(str(x))
    tight = tightest_consensus(rows) if rows else None
    fav = shortest_favorite(rows) if rows else None
    outs = list_outliers(rows, disc=disc, red=red) if rows else []
    if tight:
        spread = tight['spread']
        spread_txt = f'{int(round(spread))}¢' if spread is not None else '—'
        tight_card = (
            f'<article class="obd-call" aria-label="Tightest consensus"><h4>{_sym("🎯")}Tightest consensus</h4>'
            f'<p class="obd-call-name">{e(tight["label"])}</p>'
            f'<p class="obd-call-meta">{e(tight["away"])} @ {e(tight["home"])} · {e(tight["market"])}</p>'
            f'<p class="obd-call-stat">Books are {e(spread_txt)} apart'
            f' ({tight["n"]} book{"s" if tight["n"] != 1 else ""})'
            + (f' · Best {e(_p(tight["best_price"]))} at {e(tight["best_book"])}' if tight.get('best_book') is not None else '')
            + '</p></article>'
        )
    else:
        tight_card = (f'<article class="obd-call obd-call-empty" aria-label="Tightest consensus">'
                      f'<h4>{_sym("🎯")}Tightest consensus</h4>'
                      '<p>Need prices from at least two books on the same line to measure agreement.</p></article>')
    if fav:
        fav_card = (
            f'<article class="obd-call" aria-label="Shortest-priced favorite"><h4>{_sym("⭐")}Shortest-priced favorite</h4>'
            f'<p class="obd-based">Based on odds</p>'
            f'<p class="obd-call-name">{e(fav["label"])}</p>'
            f'<p class="obd-call-meta">{e(fav["away"])} @ {e(fav["home"])} · {e(fav["market"])}</p>'
            f'<p class="obd-call-stat">{e(_p(fav["best_price"]))} at {e(fav["best_book"])}'
            f' · shortest consensus on this board</p></article>'
        )
    else:
        fav_card = (f'<article class="obd-call obd-call-empty" aria-label="Shortest-priced favorite">'
                    f'<h4>{_sym("⭐")}Shortest-priced favorite</h4><p class="obd-based">Based on odds</p>'
                    '<p>No prices on this board to pick a favorite.</p></article>')
    int_html = _interesting_html(interesting, e)
    out_html = _outliers_html(outs, e)
    agree = _section('agree', 'Where books agree', market,
                     f'<div class="obd-calls">{tight_card}{fav_card}</div>')
    disagree = _section('disc', 'Where they disagree in a way worth a look', market, int_html)
    pack = _section('out', 'Single books far off the pack', market, out_html)
    # The wrapper carries the board's CSS scope (.v61-obd): the Odds tab renders these cards in their own html_block,
    # outside the table's <section class="v61-obd">, and without it none of the card styling applied in the live app.
    return f'<div class="v61-obd obd-callwrap">{agree}{disagree}{pack}</div>'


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
    if (status or {}).get('provider_error') == 'budget_guard':
        return 'paused by the app\u2019s daily request budget'
    if code == 403:
        return 'HTTP 403 (needs a paid PropLine plan)'
    if code == 401 or state == 'auth':
        return f'HTTP {code or 401} (invalid or rejected key)'
    if code == 429 or state == 'quota':
        return f'HTTP {code or 429} (rate limit or daily request limit reached)'
    if code in (404, 422) or state == 'invalid':
        return f'HTTP {code or 422} (bad sport, market or game)'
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
        return f'{n} PropLine book key{"" if n == 1 else "s"} (1 request per refresh)'
    return ''


def diag_caption(status, *, used=None, books=None, key_where=None):
    """One-line Odds-tab diagnostic. Locations and counts only: never the API key or its value."""
    st = dict(status or {})
    parts = []
    src = st.get('provider') or (pl.PROVIDER if st.get('state') not in ('missing_key', None, '') else '')
    if used:
        parts.append('Source: ESPN (DraftKings fallback)')
    elif src:
        parts.append(f'Source: {src}')
    elif st.get('state') == 'missing_key':
        parts.append('Source: none (no PROPLINE_API_KEY found)')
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
    use = pl.usage_text(st)
    if use:
        parts.append(use)
    if key_where:
        parts.append(f'key from {key_where}')
    elif st.get('state') == 'missing_key':
        parts.append('PROPLINE_API_KEY not found in Streamlit secrets')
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


def table_html(rows, book_cols, tight=TIGHT_DEFAULT, disc=DISC_DEFAULT, empty=None, note='', banner='', diag='', red=RED_DEFAULT, interesting=None, include_callouts=True, market=''):
    e = lambda x: html.escape(str(x))
    if interesting is None:
        interesting = [] if empty else list_interesting(rows)
    spark_keys = interesting_row_keys(interesting)
    spark_txt = ('⚡ marks a notable gap between the shortest and longest implied chances (listed above). '
                 if interesting else '')
    spark_chip = f'<span class="obd-k obd-spark">{_sym("⚡")} Notable</span>' if interesting else ''
    cons_chip = f'<span class="obd-k obd-cons">{_sym("🎯")} Tightest consensus</span>'
    fav_chip = f'<span class="obd-k obd-fav">{_sym("⭐")} Shortest-priced favorite</span>'
    mgm_chip = '<span class="obd-k obd-mgm333">BetMGM +333</span>' if (not empty and 'BetMGM' in book_cols and any(is_mgm_333(r) for r in rows or [])) else ''
    legend = (_lead('The full board', market).replace('class="obd-lead"', 'class="obd-lead obd-lead-board"') +
              '<p class="obd-leg-txt">Green = Best · Amber = Off · Red = Way off. '
              'A Tight badge means the books on that line agree closely. '
              '🎯 Tightest consensus is the line whose books agree most closely in that game, and the card above. '
              '⭐ Shortest-priced favorite is the shortest-priced player in that game, based on odds, and the card above. '
              + spark_txt +
              'A best price stays green even when it is far from the others.</p>'
              '<div class="obd-leg"><span class="obd-k best">Best</span><span class="obd-k amber">Off</span>'
              '<span class="obd-k red">Way off</span><span class="obd-k tight">Tight</span>'
              + cons_chip + fav_chip + spark_chip + mgm_chip +
              '<span class="obd-k na">— no price</span></div>')
    keys = {r.get('game_key') for r in (rows or []) if r.get('game_key')}
    if len(keys) == 1:
        r0 = next(r for r in rows if r.get('game_key') in keys)
        scope = f'{r0["away"]} @ {r0["home"]}' + (f' · {_time(r0["start"])}' if _time(r0.get('start')) else '') + ' · display only'
    else:
        scope = 'tonight’s slate · all games · display only'
    head = ('<div class="sh"><h3>Multi-book odds board</h3><p>Same line, every book, side by side · '
            + (f'{e(market)} · ' if market else '') + f'{e(scope)}</p></div>')
    if diag:
        head += f'<p class="obd-diag">{e(diag)}</p>'
    callouts = '' if (not include_callouts or (empty and not interesting)) else callouts_html(rows, disc=disc, red=red, interesting=interesting, market=market)
    if empty:
        body = f'<div class="obd-empty"><b>{e(empty[0])}</b><p>{e(empty[1])}</p></div>'
    else:
        ncol = len(book_cols) + 1
        th = ''.join(f'<th class="obd-b">{e(b)}</th>' for b in book_cols)
        trs, last = [], None
        game_marks = per_game_marks(rows)
        for r in rows:
            if r['game_key'] != last:
                last = r['game_key']
                trs.append(f'<tr class="obd-g"><th class="obd-s" scope="rowgroup">{e(r["away"])} @ {e(r["home"])}'
                           f'<small>{e(_time(r["start"]))}</small></th><td colspan="{ncol - 1}"></td></tr>')
            marks = classify_books(r['prices'], disc=disc, red=red)
            cells = []
            mgm_match = 'BetMGM' in book_cols and is_mgm_333(r)
            for b in book_cols:
                if b not in r['prices']:
                    cells.append('<td class="obd-na">—</td>')
                    continue
                mark = marks.get(b, '')
                title = e(_cell_title(b, r['sources'].get(b, ''), mark, r['prices'][b], r['prices']))
                label = _MARK_LABEL.get(mark, '')
                badge = f'<span class="obd-mark">{e(label)}</span>' if label else ''
                cls = mark or 'obd-px'
                if mgm_match and b == 'BetMGM':
                    cls += ' obd-mgm333-price'
                cells.append(f'<td class="{cls}" title="{title}">{e(_p(r["prices"][b]))}{badge}</td>')
            is_tight = is_tight_cluster(r['prices'])
            row_cls = ' '.join(c for c in (
                'disc' if any(m in ('amber', 'red') for m in marks.values()) else '',
                'tight' if is_tight else '',
            ) if c)
            best = sorted((r.get('best') or best_books(r['prices']) or set()))
            best_txt = ', '.join(best)
            best_html = (f'<span class="obd-bestbook">Best: {e(best_txt)} ✓</span>' if best_txt else '')
            tight_html = '<span class="obd-tightmark">Tight</span>' if is_tight else ''
            is_spark = (r.get('game_key') or '', r.get('label') or '', r.get('market') or '') in spark_keys
            spark_html = '<span class="obd-spark" title="Interesting discrepancy">⚡</span>' if is_spark else ''
            marks = game_marks.get(_row_id(r), set())
            cons_html = f'<span class="obd-row-cons" title="Tightest consensus in this game">{_sym("🎯")}</span>' if 'cons' in marks else ''
            fav_html = f'<span class="obd-row-fav" title="Shortest-priced favorite in this game">{_sym("⭐")}</span>' if 'fav' in marks else ''
            # Fixed order next to the name: jersey, then 🎯, ⭐, ⚡. Tight and Best stay in the flags row underneath.
            rowmarks = f'<span class="obd-rowmarks">{cons_html}{fav_html}{spark_html}</span>' if (cons_html or fav_html or spark_html) else ''
            row_cls = ' '.join(c for c in (row_cls, 'notable' if is_spark else '') if c)
            mgm_html = '<span class="obd-mgm333">BetMGM +333</span>' if mgm_match else ''
            flags = f'<span class="obd-flags">{mgm_html}{tight_html}{best_html}</span>' if (mgm_html or tight_html or best_html) else ''
            jn = r.get('jersey')
            jn_html = f'<span class="obd-jn">#{e(jn)}</span>' if jn is not None else ''
            trs.append(f'<tr class="obd-r {e(row_cls)}"><th class="obd-s" scope="row"><span class="obd-l"><span class="obd-name">{e(r["label"])}</span>{jn_html}{rowmarks}</span>'
                       f'<small>{e(r["market"])} · {r["n"]} book{"s" if r["n"] != 1 else ""}</small>'
                       f'{flags}</th>{"".join(cells)}</tr>')
        body = (f'<div class="obd-w"><table class="obd-t"><thead><tr><th class="obd-s">Line</th>{th}</tr></thead>'
                f'<tbody>{"".join(trs)}</tbody></table></div>')
    banner = f'<p class="obd-note obd-fb"><b>{e(banner)}</b></p>' if banner else ''   # V6.2: fallback reason, above the table
    return (f'<section class="sec v61-obd" aria-label="Multi-book odds board">{head}{banner}{callouts}{legend}{body}'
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


def load_lines(cache_get, primary, extra, regions=None, *, key_pool=None, budget=None):
    """Game-line quotes from every configured source. cache_get(fetch, key, regions, markets) -> (frame, warnings).
    -> (frame, notes, error). PropLine (PROPLINE_API_KEY): one bulk request per 30-min refresh. SportsGameOdds: merged
    when SGO_API_KEY is set."""
    frames, notes, errors = [], [], []
    pool = key_pool if (key_pool is not None and key_pool.has_keys()) else None
    if pool is not None or (isinstance(primary, str) and primary.strip()):
        try:
            def _fetch(k, **kw):
                kw.pop('event_cache', None)
                return fetch_game_lines(pool.first_value() if pool is not None else k, key_pool=pool, budget=budget, **kw)
            f, _w = cache_get(_fetch, pool.cache_id() if pool is not None else primary, regions, GAME_MARKETS)
            frames.append(f)
            notes.append(f'PropLine: {len(f)} quotes')
        except OddsFeedError as exc:
            errors.append(f'PropLine: {exc.safe_message}')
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
# The board used to depend only on the keyed feed / SportsGameOdds / CSV. With no usable key (not found, rejected,
# out of quota) or a feed that returned nothing for tonight, it stayed empty while the rest of the Odds tab already
# showed ESPN's free DraftKings prices. When the keyed sources give NO row for the selected market group, the board now
# shows ESPN's DraftKings prices instead (one book, clearly labelled), and says why the multi-book feed is empty.
# Display only; nothing here changes the model, rankings or scores. Never raises.

ESPN_SOURCE = 'ESPN (DraftKings)'
ESPN_SCOREBOARD = 'https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard?dates={}'
ESPN_ABBR = dict(team_names.ESPN_ABBR)   # V8.4: one shared table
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
            code = {k: team_names.code_or_raw(v.get('abbreviation')) for k, v in teams.items()}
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
