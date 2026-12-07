"""Home "Sportsbook price intelligence": the real reason when the odds feed has nothing to show.

Pure helper (no Streamlit, no network). The section uses the SAME shared feed as the Odds tab (one NHL anytime-goal
call through the shared key pool, cached 30 min on success and 30-300 s on failure, so Home never bursts requests).
Never receives or prints a key value.
"""
from html import escape


def _int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def feed_reason(error_text, status=None):
    """-> (headline, detail, kind) for a failed feed. kind: auth | credits | rate | season | timeout | network | config | other."""
    st = dict(status or {})
    state = str(st.get('state') or '').lower()
    pe = str(st.get('provider_error') or '').upper()
    left = _int(st.get('credits_remaining'))
    wait = _int(st.get('retry_after_seconds'))
    text = str(error_text or '')
    if pe in ('UNKNOWN_SPORT',) or 'out of season' in text.lower():
        return ('Out of season', 'The provider lists no active NHL games right now.', 'season')
    if pe == 'OUT_OF_USAGE_CREDITS' or (state == 'quota' and left == 0):
        return ('Out of Odds API credits', 'The Odds API reports 0 credits left. Check your usage balance on the-odds-api.com.', 'credits')
    if state == 'quota' or pe == 'EXCEEDED_FREQ_LIMIT':
        tail = f' Trying again in about {wait} seconds.' if wait else ' It retries shortly.'
        return ('Rate limited', 'Too many requests in a short burst.' + (f' {left:,} credits left.' if left else '') + tail, 'rate')
    if state == 'auth' or pe in ('INVALID_KEY', 'MISSING_KEY', 'INACTIVE_KEY', 'KEY_DISABLED'):
        if pe == 'INVALID_KEY' or not pe:
            return ('Key rejected', 'The Odds API says the key is not valid. In Streamlit secrets save only the 32-character key '
                    '(no "=", no extra quotes, no spaces), or generate a new key on the-odds-api.com and reboot the app.', 'auth')
        return ('Key rejected', 'The Odds API refused the key (' + pe + '). Check the key and plan in your Odds API account.', 'auth')
    if state == 'timeout':
        return ('Odds provider is slow', 'The request timed out. It will retry automatically in under a minute.', 'timeout')
    if state == 'network':
        return ('Could not reach the odds provider', 'A network problem; it retries automatically in under a minute.', 'network')
    if state in ('configuration', 'missing_key'):
        return ('Odds key not set up', text or 'Add ODDS_API_KEY to Streamlit secrets.', 'config')
    if state == 'invalid':
        return ('Odds request refused', 'The provider rejected the market or region (422). It is not a key problem.', 'other')
    return ('Odds feed unavailable', text or 'The provider did not return usable prices.', 'other')


def feed_error_html(error_text, status=None):
    """Compact, iPad-readable card (>=14 px text, wraps, no horizontal overflow). All text escaped."""
    head, detail, kind = feed_reason(error_text, status)
    return (f'<div class="np-orow np-feed-err" data-kind="{escape(kind)}" style="display:block;font-size:max(14px,1em);'
            f'line-height:1.45;overflow-wrap:anywhere;white-space:normal">'
            f'<b>{escape(head)}</b><br/><small style="font-size:max(14px,.9em)">{escape(detail)}</small></div>')
