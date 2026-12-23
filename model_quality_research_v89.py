"""Historical quality report, research only. Never changes production probabilities."""
from datetime import date, timedelta
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo
from datetime import datetime

ROOT = Path(__file__).resolve().parent / 'snapshots'


def read(path):
    try:
        if path.stat().st_size > 200000:
            return None
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def loss(rows, offset=0):
    if not rows:
        return None
    p = [adjust(r[0], offset) for r in rows]
    y = [r[1] for r in rows]
    return {'n': len(rows), 'mean_probability': sum(p)/len(p), 'realized': sum(y)/len(y),
            'brier': sum((a-b)**2 for a,b in zip(p,y))/len(p),
            'log_loss': -sum(b*math.log(a)+(1-b)*math.log(1-a) for a,b in zip(p,y))/len(p)}


def adjust(p, offset):
    p = min(1-1e-6, max(1e-6, p))
    return 1/(1+math.exp(-(math.log(p/(1-p))+offset)))


def fit(rows):
    lo, hi = -5., 5.
    target = sum(y for _,y in rows)/len(rows)
    for _ in range(50):
        mid = (lo+hi)/2
        if sum(adjust(p, mid) for p,_ in rows)/len(rows) < target:
            lo = mid
        else:
            hi = mid
    return (lo+hi)/2


def settled_rows(acc, gem):
    """Require archived results and a full frozen model record; Numbers joins by ID+team.
    A non-scorer may not have dressed; this reflects the existing model-log evaluation,
    not independently verified player participation."""
    if not acc or not acc.get('final') or not acc.get('results') or not acc.get('summary') or acc.get('compacted'):
        return [], []
    if not acc.get('frozen_at') or not acc.get('first_start'):
        return [], []
    try:
        if datetime.fromisoformat(acc['frozen_at'].replace('Z','+00:00')) >= datetime.fromisoformat(acc['first_start'].replace('Z','+00:00')):
            return [], []
    except (ValueError, TypeError):
        return [], []
    if acc.get('results', {}).get('n_games') != len(acc.get('games') or []) or not acc.get('games'):
        return [], []
    scorers = {str(s[0]) for s in acc['results'].get('scorers', []) if isinstance(s, list) and s}
    valid_gem = bool(gem and gem.get('day') == acc.get('day') and not gem.get('frozen_late') and not gem.get('reconstructed') and not gem.get('players_dropped') and gem.get('players_cols') == ['pid','team','eng_total','rev_total'])
    universe = {(str(x[0]), x[1]) for x in gem.get('players', []) if isinstance(x,list) and len(x)==4 and x[0] is not None} if valid_gem else set()
    matches = {(str(x['pid']),x['team']):x.get('match',{}) for x in gem.get('matched',[]) if x.get('pid') is not None and x.get('team')} if valid_gem else {}
    rows, numbers, seen = [], [], set()
    for x in acc.get('players', []):
        if not isinstance(x,list) or len(x)<4 or x[0] is None or isinstance(x[3],bool) or not isinstance(x[3],(int,float)) or not math.isfinite(x[3]) or not 0<=x[3]<=1:
            continue
        key = str(x[0]),x[2]
        if key in seen:
            continue
        seen.add(key)
        row = (x[3],int(key[0] in scorers))
        rows.append(row)
        if key in universe:
            numbers.append((row, matches.get(key,{})))
    return rows, numbers


def report(as_of, root=ROOT):
    as_of = date.fromisoformat(str(as_of))
    training, holdout, groups = [],[],{'any_match':[], 'no_match':[], 'date_match':[], 'no_date_match':[]}
    train_days, holdout_days = [], []
    for days_ago in range(21,0,-1):
        day = (as_of-timedelta(days=days_ago)).isoformat()
        rows, numbers = settled_rows(read(root/'accuracy'/f'{day}.json'), read(root/'gematria'/f'{day}.json'))
        if not rows:
            continue
        if days_ago>7:
            training.extend(rows);train_days.append(day)
        else:
            holdout.extend(rows);holdout_days.append(day)
            for row, hits in numbers:
                groups['any_match' if hits else 'no_match'].append(row)
                groups['date_match' if 'date' in hits else 'no_date_match'].append(row)
    enough = len(training)>=200 and len(holdout)>=100 and len(train_days)>=5 and len(holdout_days)>=3 and len({y for _,y in training})==2 and len({y for _,y in holdout})==2
    offset = fit(training) if enough else None
    baseline, candidate = loss(holdout), loss(holdout,offset) if offset is not None else None
    status = 'insufficient_data' if candidate is None else ('improved_holdout' if candidate['brier']<baseline['brier'] and candidate['log_loss']<baseline['log_loss'] else 'not_supported')
    return {'schema':1,'as_of':as_of.isoformat(),'mode':'research_only','status':status,'training_days':train_days,'holdout_days':holdout_days,
            'training_n':len(training),'holdout_n':len(holdout),'candidate_logit_offset':offset,'baseline':baseline,'candidate':candidate,
            'numbers_holdout':{k:loss(v) for k,v in groups.items()},
            'limitations':'Frozen model rows, not independently verified participation. Numbers comparisons are descriptive and confounded; never establish causation. No production weights changed.'}


def update(root=ROOT, as_of=None):
    day = as_of or datetime.now(ZoneInfo('America/New_York')).date()
    r = report(day,root)
    dest=root/'model_quality'/'latest.json';dest.parent.mkdir(parents=True,exist_ok=True)
    tmp=dest.with_suffix('.tmp');tmp.write_text(json.dumps(r,indent=2));tmp.replace(dest)
    return r


if __name__=='__main__':
    print(update()['status'])
