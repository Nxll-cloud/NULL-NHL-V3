from odds_api_v45 import fetch_odds, OddsFeedError
from playbook_odds import compare_odds

class FakeResponse:
    status_code=200
    headers={}
    def __init__(self, body): self.body=body
    def json(self): return self.body

class FakeSession:
    """PropLine bulk /sports/hockey_nhl/odds: a list of events, player_goals market, Over 0.5 shape."""
    def get(self,url,params,timeout,headers=None):
        assert url.endswith('/sports/hockey_nhl/odds') and params['markets']=='player_goals'
        return FakeResponse([{'id':'event123','home_team':'A','away_team':'B','commence_time':'2026-10-22T23:00:00Z','bookmakers':[
            {'key':'one','title':'Book One','markets':[{'key':'player_goals','last_update':'2026-10-22T18:00:00Z','outcomes':[
                {'description':'Player X','name':'Over','point':0.5,'price':220},{'description':'Player X','name':'Under','point':0.5,'price':-300}]}]},
            {'key':'two','title':'Book Two','markets':[{'key':'player_goals','last_update':'2026-10-22T18:00:00Z','outcomes':[{'description':'Player X','name':'Over','point':0.5,'price':280}]}]}
        ]}])

def test_api_and_discrepancy():
    frame,warnings=fetch_odds('fake',session=FakeSession())
    assert not warnings and len(frame)==2
    assert set(frame['market'])=={'player_goal_scorer_anytime'} and set(frame['selection'])=={'Yes'}
    _,differences=compare_odds(frame)
    assert len(differences)==1 and differences.iloc[0]['best_sportsbook']=='Book Two'

def test_missing_api_key():
    try: fetch_odds('')
    except OddsFeedError as e: assert 'PROPLINE_API_KEY' in e.safe_message
    else: assert False
