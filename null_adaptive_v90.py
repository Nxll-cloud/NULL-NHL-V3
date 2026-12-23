"""Null Adaptive Engine: offline, research-only, chronological anytime-goal evaluation.

No network, no secrets, no writes to existing predictions. Training examples are
hash-verified archived probabilities plus settled outcomes. No imputation of
unavailable player statistics. The population is the archived model's skaters,
not confirmed participants. This report is not a new production forecast.
"""
from datetime import date, datetime, timezone
from pathlib import Path
import hashlib
import json
import math
import os

ROOT = Path(__file__).resolve().parent / "snapshots"
HASHED = ('schema', 'day', 'source', 'model', 'model_version', 'model_source_hash',
          'frozen_at', 'snapshot_at', 'first_start', 'games', 'n_players',
          'mean_p', 'players', 'parlay', 'flags')
FEATURES = ("intercept", "model_log_odds", "np_rank_percentile",
            "prior_player_residual")
WINDOW = 28
MIN_TRAIN = 14
EVAL_DAYS = 21
MIN_REVIEW = 20
VERSION = "v92.0"
import adaptive_features_v91 as feature


def time(value):
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d if d.utcoffset() is not None else None
    except (TypeError, ValueError):
        return None


def digest(record):
    return hashlib.sha256(json.dumps(
        {k: record.get(k) for k in HASHED}, sort_keys=True,
        separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()).hexdigest()


def verified(record):
    """Reject reconstructed, partial, altered, late, or unsettled records."""
    try:
        start, freeze, snap = (time(record[k]) for k in
                               ("first_start", "frozen_at", "snapshot_at"))
        result = record["results"]
        settled = time(result["fetched_at"])
        games = set(map(str, record["games"]))
        checks = result["strict_games"]
        rows = record["players"]
        day = date.fromisoformat(record["day"])
        if (record.get("demo") or record.get("compacted") or
            record.get("source") != "workflow" or not record.get("final") or
            digest(record) != record.get("content_hash") or
            not (start and freeze and snap and settled and
                 snap.replace(microsecond=0) <= freeze and snap < start and freeze < start < settled) or
            not games or len(games) != result["n_games"] or
            set(checks) != games or
            not all(c.get("final") is True and c.get("verified") is True
                    for c in checks.values()) or
            len(rows) != record["n_players"] or not rows or
            len({r[0] for r in rows}) != len(rows) or
            not all(type(r[0]) is int and 0 < r[3] < 1 and
                    math.isfinite(r[3]) and type(r[4]) is int and
                    type(r[5]) is int and 1 <= r[5] <= len(rows)
                    for r in rows)):
            return None
        scorers = {r[0] for r in result["scorers"]}
        if scorers != {p for c in checks.values() for p in c["scorers"]}:
            return None
        return dict(day=day, freeze=freeze, settled=settled, rows=rows,
                    scorers=scorers)
    except (KeyError, TypeError, ValueError, OverflowError, IndexError):
        return None


def logit(p):
    return math.log(p / (1 - p))


def sigmoid(z):
    return 1 / (1 + math.exp(-max(-15, min(15, z))))


def history_for(slates, target):
    return [s for s in slates if s["day"] < target["day"] and
            s["settled"] < target["freeze"]][-WINDOW:]


def examples(slate, prior):
    # Prior residual: observed minus predicted, shrunk toward zero by 12
    # pseudo-observations. Zero for a new player is the explicit neutral prior.
    errors = {}
    for old in prior:
        for pid, _, _, p, *_ in old["rows"]:
            total, count = errors.get(pid, (0., 0))
            errors[pid] = (total + (pid in old["scorers"]) - p, count + 1)
    n = len(slate["rows"])
    out = []
    for pid, _, _, p, rank, np_rank in slate["rows"]:
        total, count = errors.get(pid, (0., 0))
        x = (1., logit(p), 1 - 2 * (np_rank - 1) / max(n - 1, 1),
             5 * total / (count + 12))
        out.append((pid, p, rank, int(pid in slate["scorers"]), x))
    return out


def fit(rows, dimensions):
    """Deterministic ridge logistic regression, anchored to the existing model."""
    anchor = [0., 1., 0., 0.][:dimensions]
    w = anchor.copy()
    for _ in range(100):
        grad = [0.] * dimensions
        for _, _, _, y, x in rows:
            e = sigmoid(sum(wj * xj for wj, xj in zip(w, x))) - y
            for j in range(dimensions):
                grad[j] += e * x[j]
        w = [wj - .35 * (g / len(rows) + .012 * (wj - a))
             for wj, g, a in zip(w, grad, anchor)]
    return w


def metrics(rows, scores, baseline=False):
    n = len(rows)
    top = sorted(zip(rows, scores),
                 key=lambda z: (z[0][2], z[0][0]) if baseline
                 else (-z[1], z[0][0]))[:10]
    return dict(n=n, brier=sum((p-r[3])**2 for r,p in zip(rows,scores))/n,
                log_loss=sum(-math.log(p if r[3] else 1-p)
                             for r,p in zip(rows,scores))/n,
                mean_p=sum(scores)/n, observed=sum(r[3] for r in rows)/n,
                hits=sum(r[3] for r,_ in top), slots=len(top))


def summarize(nights, key):
    rows = [x[key] for x in nights]
    n = sum(x["n"] for x in rows)
    if not n:
        return None
    return dict(n=n, **{k: sum(x[k]*x["n"] for x in rows)/n
                        for k in ("brier","log_loss","mean_p","observed")},
                hits=sum(x["hits"] for x in rows),
                slots=sum(x["slots"] for x in rows))


def evaluate(records, payloads=None):
    """Walk forward with weekly frozen weights; every training label precedes
    the first forecast freeze that uses it. No holdout-based feature selection."""
    checked = [v for r in records if (v := verified(r)) is not None]
    # Duplicated dates are ambiguous, not independent samples.
    counts = {}
    for s in checked:
        counts[s["day"]] = counts.get(s["day"], 0) + 1
    slates = sorted((s for s in checked if counts[s["day"]] == 1),
                    key=lambda s: s["day"])
    by_day = {s["day"]: examples(s, history_for(slates, s)) for s in slates}
    nights, weekly = [], []
    week, weights, calibration, offsets = None, None, None, None
    # Only fit weeks intersecting the evaluation window, not every older week.
    # If the first week starts before the window, fit on its original first day.
    first_eval = slates[-EVAL_DAYS]["day"] if len(slates) >= EVAL_DAYS else (slates[0]["day"] if slates else None)
    first_week = first_eval.isocalendar()[:2] if first_eval else None
    for s in slates:
        iso = s["day"].isocalendar()
        if first_week and iso[:2] < first_week:
            continue
        key = (iso.year, iso.week)
        if key != week:
            week = key
            train = history_for(slates, s)
            weights = calibration = offsets = None
            if len(train) >= MIN_TRAIN:
                training = [r for t in train for r in by_day[t["day"]]]
                weights = fit(training, 4)
                calibration = fit(training, 2)
                offsets = feature.fit_bands(training)
                weekly.append(dict(as_of=s["day"].isoformat(),
                                   through=train[-1]["day"].isoformat(),
                                   n_slates=len(train), n_players=len(training),
                                   weights=dict(zip(FEATURES, weights))))
        if weights is None:
            continue
        rows = by_day[s["day"]]
        def predict(w):
            return [sigmoid(sum(a*b for a,b in zip(w,r[4]))) for r in rows]
        nights.append(dict(day=s["day"].isoformat(),
                           base=metrics(rows, [r[1] for r in rows], True),
                           calibrated=metrics(rows,predict(calibration)),
                           band_calibrated=metrics(rows,[feature.calibrate(r[1], offsets) for r in rows]),
                           adaptive=metrics(rows,predict(weights))))
    nights = nights[-EVAL_DAYS:]
    base, cal, ada = (summarize(nights, k) for k in ("base","calibrated","adaptive"))
    band_cal = summarize(nights,"band_calibrated")
    status = "insufficient evidence"
    if len(nights) >= MIN_REVIEW:
        status = ("eligible for manual review" if
                  ada["log_loss"] < min(base["log_loss"],cal["log_loss"],band_cal["log_loss"]) and
                  ada["brier"] < min(base["brier"],cal["brier"],band_cal["brier"]) and
                  ada["hits"] >= base["hits"] else "retain existing engine")
    return dict(version=VERSION, mode="research only", status=status,
                archive_slates=len(records), verified_slates=len(slates),
                excluded_slates=len(records)-len(slates), evaluated_slates=len(nights),
                base=base, calibrated=cal, band_calibrated=band_cal, adaptive=ada, weekly=weekly[-6:],
                feature_study=feature.feature_study(slates, records, payloads or {}, metrics, summarize, history_for),
                nights=nights, note="Archive population; participation not independently verified. "
                "Feature tests use verified complete-case pregame inputs; zone features use MoneyPuck.com data when available; no market or Numbers inputs assumed.")


def load_records(root=ROOT):
    result = []
    for p in sorted((Path(root)/"accuracy").glob("????-??-??.json")):
        try:
            result.append(json.loads(p.read_text()))
        except (OSError, ValueError):
            result.append({})
    return result


def update(root=ROOT):
    records = load_records(root)
    payloads = feature.load_inputs(root)
    # Ignore changes to today's unfrozen/unsettled input. Settlement or
    # correction of any completed log changes this fingerprint.
    fingerprint = hashlib.sha256(json.dumps(
        [(r.get("day"), r.get("content_hash"), r.get("results"), payloads.get(r.get("day")))
         for r in records if r.get("results")], sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    existing = load_report(root)
    if existing and existing.get("version") == VERSION and existing.get("input_hash") == fingerprint:
        return existing
    report = evaluate(records, payloads)
    report["input_hash"] = fingerprint
    path = Path(root)/"adaptive"/"report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, separators=(",", ":"), allow_nan=False))
    os.replace(tmp, path)
    return report


def load_report(root=ROOT):
    try:
        return json.loads((Path(root)/"adaptive"/"report.json").read_text())
    except (OSError, ValueError):
        return None


if __name__ == "__main__":
    r = update()
    print(r["status"], r["evaluated_slates"], "walk-forward slates")
