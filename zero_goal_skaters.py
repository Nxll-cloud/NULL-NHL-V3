"""Zero goal skaters: strict pre-slate regular-season records."""
import math
import pandas as pd
import odds_board_v61 as ob
from odds_intelligence_v46 import normalized_name
from slate_intelligence import decimal, fair_price

def number(x):
    try:
        x=float(x)
        return x if math.isfinite(x) else None
    except (TypeError,ValueError): return None

def build(ranked,games,quotes,day,chances,live_scorers=None):
    canon,_=ob.normalize(quotes,games,day,market_filter=ob.ANYTIME_GOAL)
    odds=ob.build_rows(canon,jerseys=ob.jersey_index(ranked))
    by_team={}
    for g in games:
        a,h=g.get('Away') or g.get('away'),g.get('Home') or g.get('home')
        if not a or not h: continue
        for t,o in ((a,h),(h,a)):
            by_team.setdefault(t,[]).append((g,o,a,h))
    rows=[]
    seen=set()
    for r in ranked:
        gp=number(r.get('Prior GP')); rate=number(r.get('Goals/G Prior'))
        try: pid=str(int(float(r['Player ID'])))
        except (KeyError,TypeError,ValueError,OverflowError): continue
        if pid in seen or not gp or gp<1 or rate!=0 or r.get('Position')=='G' or r.get('Data status')!='Historical log available': continue
        seen.add(pid)
        team=r.get('Team')
        for g,opp,a,h in by_team.get(team,[]):
            name=r.get('Player')
            # Do not attach name-only odds when multiple roster players match.
            same=[x for x in ranked if normalized_name(x.get('Player',''))==normalized_name(name) and x.get('Team') in (a,h)]
            matches=[x for x in odds if x['away']==a and x['home']==h and x['team_code'] in ('',team) and normalized_name(x['label'])==normalized_name(name)] if len(same)==1 else []
            price=book=None
            if len(matches)==1 and matches[0]['state']=='pre':
                prices=matches[0]['prices']
                book=max(prices,key=lambda b:decimal(prices[b]))
                price=prices[book]
            p=chances.get(pid)
            rows.append({'Skater':name,'Team':team,'Pos':r.get('Position'),'GP':int(gp),
                'Goals before slate':0,'SOG':number(r.get('Season SOG')),
                'SOG/G':number(r.get('Season SOG/G')),'L5 SOG/G':number(r.get('Shots/G L5')),
                'L10 SOG/G':number(r.get('Shots/G L10')),'iFF':None,'HD':None,'Shot quality':None,'TOI/G':None,
                'Opponent':opp,'Game':f'{a} @ {h}','Start (UTC)':g.get('Start (UTC)') or g.get('start'),
                'Game status':g.get('Status') or g.get('status'),'Goal prob %':100*p if p is not None else None,
                'Model fair odds':fair_price(p) if p is not None else None,
                'Best odds':price,'Best book':book,'Scored on slate':pid in (live_scorers or set()),'Player ID':pid})
    return pd.DataFrame(rows)
