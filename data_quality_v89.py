"""Read-only data quality safeguards. No odds are reversed or invented."""
from collections import defaultdict
import math
import re
import unicodedata


def _norm(value):
    return re.sub(r'[^a-z0-9]+', '', unicodedata.normalize('NFKD', str(value or '')).encode('ascii', 'ignore').decode().casefold())


def _price(value):
    try:
        val = float(value)
        return val if math.isfinite(val) and abs(val) >= 100 else None
    except (ValueError, TypeError):
        return None


def quarantine_anytime_quotes(books):
    """Remove only corroborated extreme Novig YES anomalies, before flattening.

    A negative quote <= -1000 contradicting two distinct other books >= +300
    is quarantined, not corrected. Exact normalized player name within an
    event is required; conflicting provider IDs or teams disqualify a peer.
    Other markets and normal negative favorites are untouched.
    """
    quotes = defaultdict(list)
    for book in books:
        key = _norm(book.get('key') or book.get('title'))
        for market in book.get('markets', []):
            if market.get('key') != 'player_goal_scorer_anytime':
                continue
            for outcome in market.get('outcomes', []):
                name = _norm(outcome.get('description'))
                if name and _price(outcome.get('price')) is not None:
                    quotes[name].append((key, market, outcome))
    flagged = []
    for rows in quotes.values():
        for key, market, outcome in rows:
            if key != 'novig' or _price(outcome['price']) > -1000:
                continue
            peers = set()
            for other, _, o in rows:
                if other == key or not other or _price(o['price']) < 300:
                    continue
                if any(outcome.get(k) and o.get(k) and _norm(outcome[k]) != _norm(o[k])
                       for k in ('player_id', 'player_team')):
                    continue
                peers.add(other)
            if len(peers) >= 2:
                flagged.append((market, outcome))
    for market, outcome in flagged:
        market['outcomes'] = [o for o in market['outcomes'] if o is not outcome]
    return len(flagged)
