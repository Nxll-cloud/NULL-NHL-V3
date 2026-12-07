"""Home 'Price-gap leader' regression: full-app render with a mocked odds feed (no network, no real key).

The card is data-driven: it shows a player when 2+ books quote the Yes side of anytime goal for an unstarted game on the
selected slate and the name maps to one ranked player in that game. Otherwise it must show a clear reason, never vanish."""
import re
from datetime import date

import pandas as pd
import pytest
import requests

import edgelab_prices_v60 as elp
import home_pricegap_v61 as hpg
import snapshot_store
import v54_testkit as kit

HERE = kit.HERE

DAY = date(2099, 1, 5)   # far future: the slate is always 'tonight' and unstarted, whatever the real clock says
START = '2099-01-05T23:30:00Z'


@pytest.fixture
def mp():
    m = pytest.MonkeyPatch()
    yield m
    m.undo()
    (HERE / 'snapshots' / f'{DAY.isoformat()}.json').unlink(missing_ok=True)   # the real-file copy of the test slate, see _render


def _slate():
    snap = kit.slate()
    for g in snap['games']:
        g['Start (UTC)'], g['Status'] = START, 'FUT'
    return snap


class _Resp:
    status_code, headers = 200, {}

    def __init__(self, payload):
        self._p = payload

    def json(self):
        return self._p


def _provider(snap, books):
    """Canned PropLine bulk payload (events with their books; player_goals Over 0.5 shape), as the live provider returns."""
    events, odds = [], {}
    for g in snap['games']:
        eid = f"ev{g['Game ID']}"
        ev = {'id': eid, 'home_team': elp.TEAM_NAMES[g['Home']], 'away_team': elp.TEAM_NAMES[g['Away']], 'commence_time': START}
        events.append(ev)
        players = [r['Player'] for t in (g['Away'], g['Home']) for r in [r for r in snap['rankings'] if r['Team'] == t][:6]]
        odds[eid] = dict(ev, bookmakers=[
            {'key': b.lower(), 'title': b, 'last_update': '2099-01-05T07:00:00Z', 'markets': [
                {'key': 'player_goals', 'last_update': '2099-01-05T07:00:00Z',
                 'outcomes': [{'name': 'Over', 'point': 0.5, 'description': pl, 'price': 200 + 25 * n + 5 * i} for i, pl in enumerate(players)]}]}
            for n, b in enumerate(books)])
    return events, odds


def _render(mp, tmp_path, *, key=True, feed='data', books=('DraftKings', 'FanDuel', 'BetMGM')):
    snap = _slate()
    mp.setattr(kit, 'slate', lambda: snap)
    # Streamlit may re-import app modules mid-run (dropping the testkit's load_snapshot patch), so the slate also exists as a real
    # snapshot file for a far-future date; the fixture above deletes it.
    snapshot_store.save_snapshot(DAY.isoformat(), snap['games'], snap['rankings'])
    events, odds = _provider(snap, books)

    def fake_get(self, url, params=None, **kw):   # the provider HTTP call; patched on the class so no module reload can undo it
        if feed == 'error':
            raise requests.Timeout('simulated')
        assert url.endswith('/sports/hockey_nhl/odds') and 'apiKey' not in (params or {})
        return _Resp([odds[e['id']] for e in events])
    mp.setattr(requests.Session, 'get', fake_get)
    for name in ('PROPLINE_API_KEY', 'ODDS_API_KEY', 'PAID_ODDS_API_KEY'):
        mp.delenv(name, raising=False)
    if key:
        mp.setenv('PROPLINE_API_KEY', 'test-key-not-real')
    at = kit.run_app(mp, tmp_path, session={'playbook_v42_date': DAY})
    assert not at.exception
    html = ' '.join(h.value for h in at.get('html'))
    m = re.search(r'<article class="(pc [^"]*)"[^>]*>\s*<span class="kind">Price-gap leader</span>', html)
    assert m, 'the Price-gap leader card must always render'
    return m.group(1) + ' ' + html[m.end(): m.end() + 1200]   # card classes + its body (after any long inline images)


def test_card_shows_a_player_when_two_books_quote_an_unstarted_game(mp, tmp_path):
    card = _render(mp, tmp_path)
    assert not card.startswith('pc empty') and 'chip odds' in card and '% gap' in card


def test_card_explains_a_missing_key(mp, tmp_path):
    card = _render(mp, tmp_path, key=False)
    assert 'pc empty odds' in card and 'Odds key not found' in card


def test_card_explains_a_feed_error(mp, tmp_path):
    card = _render(mp, tmp_path, feed='error')
    assert 'pc empty odds' in card and 'Odds feed unavailable' in card and 'timed out' in card


def test_card_explains_a_single_book_feed(mp, tmp_path):
    card = _render(mp, tmp_path, books=('DraftKings',))
    assert 'pc empty odds' in card and 'Only one sportsbook quoting' in card and 'Only DraftKings' in card


# --- empty_reason units -------------------------------------------------------------------------------------------
def _yes(book, player='A B', price=200, market='player_goal_scorer_anytime', sel='Yes'):
    return {'player': player, 'market': market, 'selection': sel, 'sportsbook': book, 'american_odds': price}


def test_single_book_reason_ignores_the_no_side_and_other_markets():
    q = pd.DataFrame([_yes('DraftKings'), _yes('FanDuel', sel='No'), _yes('BetMGM', market='h2h')])
    t, b = hpg.empty_reason('Automatic API', True, None, None, q, {'excluded': {}}, pd.DataFrame(), False)
    assert t == 'Only one sportsbook quoting' and 'DraftKings' in b and 'FanDuel' not in b


def test_two_books_is_not_reported_as_single_book():
    q = pd.DataFrame([_yes('DraftKings'), _yes('FanDuel')])
    t, _ = hpg.empty_reason('Automatic API', True, None, None, q, {'excluded': {'game started or final': 2}}, pd.DataFrame(), False)
    assert t == 'No pre-game price gap tonight'


def test_gaps_found_but_rankings_not_ready_says_so_instead_of_no_match():
    q = pd.DataFrame([_yes('DraftKings'), _yes('FanDuel')])
    disc = pd.DataFrame([{'player': 'A B'}])
    assert hpg.empty_reason('Automatic API', True, None, None, q, {}, disc, False, rankings_ready=False)[0] == 'Waiting for player rankings'
    t, b = hpg.empty_reason('Automatic API', True, None, None, q, {}, disc, False, rankings_ready=True)
    assert t == 'No distinct match for the gap' and '1 price gap found' in b


def test_empty_card_css_is_readable_on_tablets():
    css = (kit.HERE / 'assets' / 'v60_premium.css').read_text(encoding='utf-8')
    assert '.v55 .pc.empty.odds .ebody p{font-size:1rem' in css and 'max-width:1180px' in css
