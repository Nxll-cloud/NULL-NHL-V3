"""Experimental anytime-goal forecast; immutable pregame inputs, as-of training."""
from datetime import datetime
from math import isfinite, log, log1p

import accuracy_v58 as accuracy
import books_picks_v59 as books

WEIGHTS = (0.25, 0.50, 0.75)
MIN_SLATES = 10
WINDOW = 20
SHRINKAGE = 0.01


def _time(value):
    try:
        result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return result if result.utcoffset() is not None else None
    except (ValueError, TypeError):
        return None


def _valid(record, fields, verify):
    if not record or record.get('demo') or record.get('compacted') or verify(record) is not True:
        return False
    start = _time(record.get('first_start'))
    ts = [_time(record.get(key)) for key in fields]
    return bool(start and all(t and t < start for t in ts))


def _p(value):
    try:
        p = float(value)
        return p if isfinite(p) and 0 < p < 1 else None
    except (TypeError, ValueError, OverflowError):
        return None


def paired(model, market):
    """Use only verified, same-slate, pregame data joined by official NHL ID."""
    if (not _valid(model, ('frozen_at', 'snapshot_at'), accuracy.verify)
            or not _valid(market, ('frozen_at', 'odds_updated'), books.verify)
            or model.get('day') != market.get('day')
            or _time(model.get('first_start')) != _time(market.get('first_start'))
            or market.get('kind') != 'frozen'):
        return []
    quotes = {int(row[0]): _p(row[1]) for row in market.get('rows', ())}
    out = []
    for pid, name, team, probability, *_ in model.get('players', ()):
        p, q = _p(probability), quotes.get(int(pid))
        if p is not None and q is not None:
            out.append((int(pid), name, team, p, q))
    return out


def weight_for(models, markets, forecast_model, forecast_market):
    """Fit the market weight on the last 20 settled slates strictly before the input freeze."""
    cutoff = max(_time(forecast_model['frozen_at']), _time(forecast_market['frozen_at']))
    by_day = {r['day']: r for r in markets}
    samples = []
    for model in sorted(models, key=lambda r: r['day'], reverse=True):
        if model['day'] >= forecast_model['day'] or not model.get('final'):
            continue
        result = model.get('results') or {}
        settled = _time(result.get('fetched_at'))
        if not settled or settled >= cutoff or 'scorers' not in result:
            continue
        rows = paired(model, by_day.get(model['day']))
        if rows:
            scorers = {int(row[0]) for row in result['scorers']}
            samples.append([(p, q, pid in scorers) for pid, _, _, p, q in rows])
        if len(samples) == WINDOW:
            break
    if len(samples) < MIN_SLATES:
        return None, len(samples)
    obs = [r for slate in samples for r in slate]

    def objective(w):
        return sum(-log(s) if y else -log1p(-s)
                   for p, q, y in obs for s in [(1 - w) * p + w * q]) / len(obs) + SHRINKAGE * (w - .5) ** 2

    return min(WEIGHTS, key=lambda w: (objective(w), abs(w - .5))), len(samples)


def forecast(model, market, models, markets):
    rows = paired(model, market)
    if not rows:
        return None
    weight, n = weight_for(models, markets, model, market)
    if weight is None:
        return None
    ranked = sorted(((pid, name, team, (1 - weight) * p + weight * q)
                     for pid, name, team, p, q in rows), key=lambda r: (-r[3], r[0]))
    return {'rows': ranked, 'source': market.get('source') or 'source unavailable',
            'n_slates': n, 'market_weight': weight}
