from datetime import datetime, timezone
from unittest import TestCase
import math

import ev_intelligence_v76 as ev
import odds_scorers_v59 as odds

NOW = datetime(2026, 12, 17, 19, 0, tzinfo=timezone.utc)
START = '2026-12-18T00:00:00Z'
FRESH = '2026-12-17T18:45:00Z'
OLD = '2026-12-17T16:00:00Z'
GAME = {'Game ID': 1, 'Away': 'NYR', 'Home': 'PHI', 'Start (UTC)': START, 'Status': 'FUT'}

def paper(injury='ok'):
    return {'injury_filter': injury, 'injury_check': {'at': FRESH, 'excluded': []},
            'games': {'1': {'away': 'NYR', 'home': 'PHI', 'start': START, 'scanned_at': FRESH}},
            'players': {'1': ['A', 'NYR', 'C', .30, .24, None, None, None],
                        '2': ['B', 'PHI', 'D', .15, .12, None, None, None]}}

def row(pid, quotes, team='NYR'):
    return {'pid': str(pid), 'player': str(pid), 'team': team, 'game': 'NYR @ PHI', 'ev_quotes': quotes}

def quote(yes, no=None, updated=FRESH):
    return {'yes': yes, 'no': no, 'updated': updated}

class TestEV(TestCase):
    def test_fair_and_ev(self):
        fair, vig, method = ev.market_fair(300, -400)
        self.assertAlmostEqual(vig, .05)
        self.assertAlmostEqual(fair, .25 / 1.05)
        self.assertEqual(method, 'Paired')
        fair, vig, method = ev.market_fair(300)
        self.assertAlmostEqual(fair, .215)
        self.assertIsNone(vig)
        self.assertEqual(ev.HISTORICAL_FACTOR, .86)
        self.assertAlmostEqual(ev.ev(.25, 400), .25)
        self.assertAlmostEqual(ev.ev(.60, -150), 0)
        self.assertIsNone(ev.ev(.5, 0))

    def test_rank_best_eligible_offer_and_market_reference(self):
        rows = [row(1, {'A': quote(300, -400), 'B': quote(400, -500), 'Stale': quote(900, updated=OLD)}),
                row(2, {'A': quote(700)}, 'PHI')]
        card = ev.build_board([GAME], {'rows': rows}, paper(), now=NOW)[0]
        self.assertEqual([r['name'] for r in card['qualified']], ['A', 'B'])
        best = card['qualified'][0]
        self.assertEqual(best['book'], 'B')
        self.assertAlmostEqual(best['ev'], .5)
        self.assertAlmostEqual(best['market'], .25 / 1.05)
        self.assertEqual(best['books'], 2)

    def test_high_vig_stale_and_unknown_injuries(self):
        rows = [row(1, {'A': quote(300,-1000), 'B': quote(500, updated=OLD)})]
        c = ev.build_board([GAME], {'rows': rows}, paper(), now=NOW)[0]
        self.assertEqual(c['rejected_vig'], 1)
        self.assertFalse(c['qualified'])
        self.assertFalse(c['watch'][0]['fresh'])
        c = ev.build_board([GAME], {'rows': [row(1, {'A': quote(400)})]}, paper('unavailable'), now=NOW)[0]
        self.assertEqual([r['name'] for r in c['qualified']], ['A'])
        self.assertFalse(c['watch'])
        self.assertFalse(c['injury_verified'])
        self.assertFalse(c['qualified'][0]['injury_ok'])

    def test_avoid_started_and_injured_duplicate_and_bad_id(self):
        data = {'rows': [row(99, {'B': quote(1000)}), row(1, {'B': quote(400)}), row(1, {'B': quote(400)})]}
        c = ev.build_board([GAME], data, paper(), now=NOW)[0]
        self.assertFalse(c['qualified'])
        self.assertEqual(ev.build_board([dict(GAME, Status='LIVE')], data, paper(), now=NOW), [])
        self.assertEqual(ev.build_board([dict(GAME, **{'Start (UTC)': OLD})], data, paper(), now=NOW), [])

    def test_frozen_model_fallback_is_research_only(self):
        frozen = {'games': [1], 'frozen_at': FRESH, 'players': [[1, 'A', 'NYR', .3]]}
        p = paper(); p['games'] = {}
        c = ev.build_board([GAME], {'rows': [row(1, {'A': quote(400)})]}, p, frozen, NOW)[0]
        self.assertFalse(c['qualified'])
        self.assertEqual(c['watch'][0]['model_source'], 'Frozen stats model')

    def test_injured_hidden_from_qualified_watch_and_odds_only(self):
        p = paper()
        p['injury_check']['excluded'] = [['a','NYR']]
        market = {'rows': [dict(row(1, {'A': quote(400)}), player='A'),
                           dict(row(2, {'A': quote(900)}, 'PHI'), player='B')]}
        card = ev.build_board([GAME], market, p, now=NOW)[0]
        self.assertEqual([r['name'] for r in card['qualified']], ['B'])
        self.assertEqual(card['injured_excluded'], 1)
        self.assertEqual([r['player'] for r in ev.filter_market(market,p,NOW)['rows']], ['B'])
        p['games'] = {}
        frozen = {'games':[1], 'frozen_at':FRESH, 'players':[[1,'A','NYR',.3]]}
        self.assertFalse(ev.build_board([GAME],market,p,frozen,NOW)[0]['watch'])

    def test_missing_or_stale_check_keeps_picks_visible_and_labeled(self):
        market = {'rows':[row(1,{'A':quote(400)})]}
        for check in (None, {'at':OLD,'excluded':[]}, {'at':FRESH,'excluded':None}, {'at':START,'excluded':[]}):
            p = paper(); p['injury_check'] = check
            c = ev.build_board([GAME],market,p,now=NOW)[0]
            self.assertEqual([r['name'] for r in c['qualified']], ['A'])
            self.assertFalse(c['injury_verified'])
            self.assertEqual(ev.filter_market(market,p,NOW)['rows'], market['rows'])
            self.assertIn('Injury update pending', ev.section_html([c]))

    def test_verified_injury_replaces_top_pick_and_failed_refresh_retains_exclusion(self):
        p = paper()
        market = {'rows':[dict(row(1,{'A':quote(400)}),player='A'),
                          dict(row(2,{'A':quote(900)},'PHI'),player='B')]}
        def names():
            return [r['name'] for r in ev.build_board([GAME],market,p,now=NOW,top=1)[0]['qualified']]
        self.assertEqual(names(), ['A'])
        p['injury_check']['excluded'] = [['a','NYR']]
        self.assertEqual(names(), ['B'])
        p['injury_filter'] = 'unavailable'
        self.assertEqual(names(), ['B'])
        self.assertEqual([r['player'] for r in ev.filter_market(market,p,NOW)['rows']], ['B'])
        p['injury_check']['at'] = OLD
        p['injury_filter'] = 'ok'
        self.assertEqual(names(), ['B'])
        p['injury_check'] = {'at': FRESH, 'excluded': []}
        self.assertEqual(names(), ['A'])

    def test_aggregate_keeps_latest_pair_and_does_not_change_old_board(self):
        base = {'player':'A','game':'NYR @ PHI','team':'NYR','pid':1,'book':'DraftKings'}
        q = [dict(base, american=450, updated=OLD, no_american_odds=-600),
             dict(base, american=300, updated=FRESH, no_american_odds=-400)]
        r = odds.aggregate(q)[0]
        self.assertEqual(r['books']['DraftKings'], 450)
        self.assertEqual(r['ev_quotes']['DraftKings'], {'yes': 300, 'no': -400, 'updated': FRESH})
        q.append(dict(base, american=310, updated=FRESH))
        self.assertIsNone(odds.aggregate(q)[0]['ev_quotes']['DraftKings']['yes'])

    def test_provider_pair_matching_and_legacy_yes_only(self):
        import propline_api_v68 as pl
        y = {'name':'Over','description':'A','point':.5,'price':300,'player_id':1}
        n = {'name':'Under','description':'A','point':.5,'price':-400,'player_id':1}
        wrong = dict(n, point=1.5, price=-900)
        self.assertEqual(pl.paired_no_price(y,[n,wrong],'A'), -400)
        self.assertIsNone(pl.paired_no_price(y,[dict(n,player_id=2)],'A'))
        self.assertIsNone(pl.paired_no_price(y,[n,dict(n,price=-500)],'A'))
        event = {'id':'x','bookmakers':[{'key':'draftkings','markets':[{'key':'player_goals','outcomes':[y,n,wrong]}]}]}
        out = pl.normalize_event(event, {'player_goals':'player_goal_scorer_anytime'})
        lines = out['bookmakers'][0]['markets'][0]['outcomes']
        self.assertEqual(len(lines),1)
        self.assertEqual(lines[0]['no_american_odds'],-400)
        self.assertEqual(lines[0]['name'],'Yes')

    def test_paper_metadata_roundtrip(self):
        import tempfile
        import paper_log_v63 as pl
        rec = pl.empty('2026-12-17')
        rec['ev_prices'] = {'1': {'DK': [300, -400, FRESH]}}
        rec['books'] = {'DK': 'DraftKings'}
        with tempfile.TemporaryDirectory() as folder:
            pl.save(rec, folder)
            loaded = pl.load('2026-12-17', folder)
        self.assertEqual(loaded['ev_prices'], rec['ev_prices'])

    def test_provider_metadata_does_not_change_shared_columns(self):
        from unittest.mock import patch
        import odds_api_v45 as oa
        events = [{'id':'e', 'away_team':'New York Rangers', 'home_team':'Philadelphia Flyers',
                   'commence_time':START, 'bookmakers':[{'title':'DraftKings','markets':[
                       {'key':'player_goal_scorer_anytime','last_update':FRESH,
                        'outcomes':[{'name':'Yes','description':'A','price':300,'no_american_odds':-400}]}]}]}]
        with patch.object(oa, 'fetch_events', return_value=(events, {}, {})):
            frame, _ = oa.fetch_odds('fixture')
        self.assertEqual(list(frame.columns), oa.COLUMNS)
        self.assertNotIn('no_american_odds', frame.columns)
        idx = {'full':{'new york rangers':'NYR','philadelphia flyers':'PHI'},
               'game_of':{'NYR':'NYR @ PHI','PHI':'NYR @ PHI'},
               'people':{'a':[{'pid':'1','player':'A','team':'NYR','position':'C'}]}}
        q = odds.quotes_from_odds_api(frame, idx)
        self.assertEqual(q[0]['no_american_odds'], -400)

    def test_html_escapes_names_and_contains_quality_labels(self):
        p = paper()
        p['players']['1'][0] = '<img onerror=test>'
        cards = ev.build_board([GAME], {'rows': [row(1, {'A': quote(400)})]}, p, now=NOW)
        html = ev.section_html(cards)
        self.assertIn('&lt;img onerror=test&gt;', html)
        self.assertIn('Measured vig: Unknown', html)
        self.assertIn('Top 3 / game', html)
        self.assertIn('ev-prob-high">High</span>', html)

    def test_scoring_likelihood_boundaries_are_independent_of_ev(self):
        self.assertEqual(ev.likelihood_band(.30), ('high','High'))
        self.assertEqual(ev.likelihood_band(.2999), ('moderate','Moderate'))
        self.assertEqual(ev.likelihood_band(.20), ('moderate','Moderate'))
        self.assertEqual(ev.likelihood_band(.1999), ('low','Low'))
