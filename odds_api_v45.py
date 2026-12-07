"""Optional The Odds API v4 adapter. No credentials, no quotes; no fabricated prices."""
from datetime import datetime, timezone
import math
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


def fetch_odds(api_key, *, regions="us", markets=DEFAULT_MARKETS, bookmakers=None, timeout=12, session=None, keep_event=None, event_cache=None):
    """Fetch available NHL event-level player props, retaining source event IDs and timestamps.

    Provider coverage depends on subscription, region, market availability, and supported bookmakers.
    keep_event(event) -> bool (V6.0, optional): skip events before their odds call (saves credits).
    Cost = markets x regions, or markets x ceil(bookmakers/10) when a bookmakers list is used (token or argument).
    The API key is sent as a query param and is never stored on feed_status, warnings, or error messages.
    """
    if api_key is not None and not isinstance(api_key,str):
        raise OddsFeedError("ODDS_API_KEY must be a string in top-level Streamlit secrets.", code="configuration")
    if not api_key or not str(api_key).strip():
        raise OddsFeedError("No API key configured. Add ODDS_API_KEY to Streamlit secrets or upload CSV.", code="missing_key")
    if not markets or any(not m.replace('_','').isalnum() for m in markets.split(',')):
        raise OddsFeedError("Invalid markets configuration")
    scope = query_scope(regions, bookmakers)
    usage = {}
    s = session or requests.Session()
    def get(path, params):
        nonlocal usage
        try:
            response = s.get(BASE+path,params={**params,"apiKey":api_key},timeout=timeout)
            usage = _usage(response)
            if response.status_code != 200:
                if response.status_code in (401,403):
                    raise OddsFeedError("Odds provider rejected credentials or market access (401/403).",
                                        code="auth", status=_error_status('auth', usage, **scope))
                if response.status_code == 429:
                    raise OddsFeedError("Odds provider rate limit or quota reached (429).",
                                        code="quota", status=_error_status('quota', usage, **scope))
                if response.status_code == 422:
                    raise OddsFeedError("Odds provider rejected the market or region (422).",
                                        code="invalid", status=_error_status('invalid', usage, **scope))
                raise OddsFeedError(f"Odds provider returned HTTP {response.status_code}.",
                                    code="unavailable", status=_error_status('unavailable', usage, **scope))
            try:
                return response.json()
            except ValueError as exc:  # V5.3: malformed provider JSON is a feed error, not a crash
                raise OddsFeedError("Odds provider returned malformed JSON.",
                                    code="malformed", status=_error_status('malformed', usage, **scope)) from exc
        except OddsFeedError:
            raise
        except requests.Timeout as exc:
            raise OddsFeedError("Odds provider request timed out.",
                                code="timeout", status=_error_status('timeout', usage, **scope)) from exc
        except requests.RequestException as exc:
            raise OddsFeedError("Could not reach odds provider.",
                                code="network", status=_error_status('network', usage, **scope)) from exc
    events=get('/sports/icehockey_nhl/events',{})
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
                return get(f'/sports/icehockey_nhl/events/{eid}/odds',{**scope,'markets':markets,'oddsFormat':'american','dateFormat':'iso'})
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
    frame.attrs['feed_status']={
        'state': state, 'provider': 'The Odds API', 'events': len(events),
        'attempted_events': attempted, 'failed_events': failed, 'event_requests': event_requests,
        'issues': issues, 'quotes': len(rows), 'fetched_at': fetched_at, 'books': n_books,
        **scope, **usage,
    }
    return frame,warnings
