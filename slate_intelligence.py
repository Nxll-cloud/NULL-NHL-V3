"""Slate Intelligence: read-only, pregame model and market comparison."""
import math
import pandas as pd
import odds_board_v61 as board
from odds_intelligence_v46 import normalized_name, load_model_chances
from history_v386 import season_log, prior_seasons
from nhl_data import get_game_log
from datetime import date

def decimal(price):
    return 1 + (price / 100 if price > 0 else 100 / abs(price))

def fair_price(p):
    return round(100*(1-p)/p if p <= .5 else -100*p/(1-p)) if 0 < p < 1 else None

def build(quotes, games, day, ranked, chances):
    canon, audit = board.normalize(quotes, games, day, market_filter=board.ANYTIME_GOAL)
    rows = board.build_rows(canon, jerseys=board.jersey_index(ranked))
    index = {}
    for r in ranked:
        index.setdefault(normalized_name(r.get('Player','')), []).append(r)
    result = []
    for r in rows:
        candidates = [x for x in index.get(normalized_name(r['label']), [])
                      if x.get('Team') in (r['away'],r['home'])
                      and (not r['team_code'] or x.get('Team') == r['team_code'])]
        if r['jersey'] is not None:
            candidates = [x for x in candidates if str(x.get('Jersey')) == str(r['jersey'])]
        match = candidates[0] if len(candidates)==1 else {}
        try: pid = str(int(float(match['Player ID'])))
        except (KeyError,TypeError,ValueError,OverflowError): pid = ''
        p = chances.get(pid)
        prices = r['prices']
        best_book = max(prices, key=lambda b: decimal(prices[b]))
        best = prices[best_book]
        item = {'Player':r['label'],'Game':r['away']+' @ '+r['home'],'State':r['state'],
                'Team':match.get('Team') or r['team_code'],'Jersey':match.get('Jersey'),
                'Start (UTC)':r['start'],'Model %':100*p if p is not None else None,
                'Model fair odds':fair_price(p) if p is not None else None,
                'Best odds':best,'Best book':best_book,'Break-even %':100/decimal(best),
                'Model EV %':100*(p*decimal(best)-1) if p is not None and r['state']=='pre' else None,
                'Books':len(prices),'Gap (cents)':r['spread'],'Market flag':r['flag'],
                'Identity':'Unique roster name (unverified provider ID)' if pid else 'Unmatched / ambiguous',
                'L5 SOG/game':match.get('Shots/G L5'),'Player ID':pid,
                'Starting goalie':match.get('Starting goalie'),'PP unit':match.get('PP unit'),
                'Life path':match.get('Life Path'),'Opponent':r['home'] if match.get('Team')==r['away'] else r['away'] if match.get('Team')==r['home'] else None}
        item.update({'Book: '+b:price for b,price in prices.items()})
        result.append(item)
    return pd.DataFrame(result), audit

def valid_games(log, day):
    seen = {}
    for g in log:
        try:
            if date.fromisoformat(g['gameDate']) >= date.fromisoformat(day): continue
            gid = int(g['gameId']); goals = int(g['goals'])
            if gid <= 0 or goals < 0: continue
            seen[gid] = g
        except (KeyError,TypeError,ValueError): continue
    return sorted(seen.values(),key=lambda g:g['gameDate'],reverse=True)

def hit(games):
    return 100*sum(int(g['goals'])>0 for g in games)/len(games) if games else None

def history(pid, day, opponent):
    start = int(day[:4]) - (int(day[5:7]) < 7)
    current = f'{start}{start+1}'
    seasons = [current]+prior_seasons(day,3)
    logs = {}
    for s in seasons:
        try:
            raw = get_game_log(int(pid),s) if s==current else season_log(int(pid),s)
            if isinstance(raw,list): logs[s]=valid_games(raw,day)
        except Exception: continue
    recent = logs.get(current,[])
    all_games = [g for gs in logs.values() for g in gs]
    opp = [g for g in all_games if opponent and g.get('opponentAbbrev')==opponent]
    toi=[]
    for g in recent[:5]:
        try:
            m,s=map(int,g['toi'].split(':')); toi.append(m+s/60)
        except (KeyError,TypeError,ValueError): pass
    return {'Season hit %':hit(recent),'Last season hit %':hit(logs.get(seasons[1],[])),
            '4-season hit %':hit(all_games),'vs Opp hit %':hit(opp),'vs Opp GP':len(opp) if logs else None,
            'History seasons available':len(logs),'L5 TOI min':sum(toi)/len(toi) if len(toi)==min(5,len(recent)) and toi else None,
            'Recent goals (old → new)':[int(g['goals']) for g in reversed(recent[:10])]}

