"""Home "Sportsbook price intelligence": the real reason when the odds feed has nothing to show.

Pure helper (no Streamlit, no network). The section uses the SAME shared feed as the Odds tab (one PropLine request for
the whole slate, cached 30 min on success, 15 min when empty and 30 s-1 h on failure, so Home never bursts requests).
Never receives or prints a key value.
"""
from html import escape


def _int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def feed_reason(error_text, status=None):
    """-> (headline, detail, kind) for a failed feed. kind: auth | credits | rate | season | timeout | network | config | other.
    'credits' = PropLine's daily request limit (or the app's own daily budget guard)."""
    st = dict(status or {})
    state = str(st.get('state') or '').lower()
    pe = str(st.get('provider_error') or '').lower()
    left = _int(st.get('requests_remaining', st.get('credits_remaining')))
    wait = _int(st.get('retry_after_seconds'))
    text = str(error_text or '')
    if pe == 'unknown_sport' or 'out of season' in text.lower():
        return ('Out of season', 'PropLine lists no active NHL games right now.', 'season')
    if pe == 'budget_guard':
        return ('Daily request budget reached', 'The app paused PropLine calls to stay inside the free 1,000 requests a day. '
                'Prices come back after the reset at 00:00 UTC (7 PM ET).', 'credits')
    if pe == 'daily_limit_exceeded' or (state == 'quota' and left == 0):
        return ('PropLine daily limit reached', 'PropLine reports 0 requests left today. The limit resets at 00:00 UTC '
                '(7 PM ET); check your usage on your prop-line.com dashboard.', 'credits')
    if state == 'quota' or pe == 'burst_limit_exceeded':
        tail = f' Trying again in about {wait} seconds.' if wait else ' It retries shortly.'
        return ('Rate limited', 'Too many requests in a short burst.' + (f' {left:,} requests left today.' if left else '') + tail, 'rate')
    if pe == 'upgrade_required':
        return ('Needs a paid PropLine plan', 'PropLine says this data needs a paid plan (403).', 'auth')
    if state == 'auth' or pe in ('invalid_api_key', 'missing_api_key'):
        return ('Key rejected', 'PropLine says the key is not valid. In Streamlit secrets save only the key as '
                'PROPLINE_API_KEY (no extra quotes, no spaces), or get a new key at prop-line.com, then reboot the app.', 'auth')
    if state == 'timeout':
        return ('Odds provider is slow', 'The request timed out. It will retry automatically in under a minute.', 'timeout')
    if state == 'network':
        return ('Could not reach the odds provider', 'A network problem; it retries automatically in under a minute.', 'network')
    if state in ('configuration', 'missing_key'):
        return ('Odds key not set up', text or 'Add PROPLINE_API_KEY to Streamlit secrets.', 'config')
    if state == 'invalid':
        return ('Odds request refused', 'PropLine rejected the sport, market or game (404/422). It is not a key problem.', 'other')
    return ('Odds feed unavailable', text or 'The provider did not return usable prices.', 'other')


def feed_error_html(error_text, status=None):
    """Compact, iPad-readable card (>=14 px text, wraps, no horizontal overflow). All text escaped."""
    head, detail, kind = feed_reason(error_text, status)
    return (f'<div class="np-orow np-feed-err" data-kind="{escape(kind)}" style="display:block;font-size:max(14px,1em);'
            f'line-height:1.45;overflow-wrap:anywhere;white-space:normal">'
            f'<b>{escape(head)}</b><br/><small style="font-size:max(14px,.9em)">{escape(detail)}</small></div>')
