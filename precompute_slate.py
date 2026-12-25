"""Run independently with: python precompute_slate.py [YYYY-MM-DD]."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
from nhl_data import SEASON, get_schedule, load_team
from rankings import rank_players
from matchups import defense_summary, attach_matchups
from ranking_integrity_v3871 import assign_statistical_ranks
from history_v386 import fetch_multi_history
from snapshot_store import save_snapshot

def fill_jersey(ranked, errors, fetch=None):
    """t201: fill any missing 'Jersey' from the public NHL current-roster feed by Player ID. Never raises;
    a failed fetch leaves the value null (None)."""
    import jersey_v61 as jy
    try:
        teams = jy.missing_teams(ranked)
        rmap, problems = (fetch or jy.fetch_map)(teams) if teams else ({}, [])
        errors.extend(str(p) for p in problems)
        return jy.fill_records(ranked, rmap)
    except Exception as exc:
        errors.append(f"Jersey: {type(exc).__name__}")
        return [dict(r, Jersey=jy.norm(r.get("Jersey"))) for r in ranked]

def fill_birthdates(ranked, errors, fetch=None):
    """t209: fill any missing 'Birth date' from the public NHL roster feed (landing page fallback) by Player ID.
    Never raises; a failed fetch leaves the value null. Life Path display layer only."""
    import lifepath_v61 as lp
    try:
        teams, pids = lp.missing(ranked)
        bmap, problems = (fetch or lp.fetch_map)(teams, pids=pids) if pids else ({}, [])
        errors.extend(str(p) for p in problems)
        return lp.fill_records(ranked, bmap)
    except Exception as exc:
        errors.append(f"Birthdates: {type(exc).__name__}")
        return [dict(r, **{"Birth date": lp.norm_date(r.get("Birth date"))}) for r in ranked]

def build_slate(day, include_history=True, games=None, max_workers=6):
    """Build the existing ranking payload without writing a snapshot.

    Live fallback uses fewer workers, no historical matchup logs and no disk writes.
    """
    games = get_schedule(day) if games is None else list(games)
    if not games:
        return {"day": day, "games": [], "rankings": [], "history": [], "errors": []}
    teams = sorted({g[t] for g in games for t in ("Home", "Away") if g.get(t)})
    rows, errors, defense = [], [], {}
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        jobs = {pool.submit(load_team, team, day, SEASON): team for team in teams}
        for future in as_completed(jobs):
            team = jobs[future]
            try:
                part, problems = future.result()
                rows.extend(part)
                errors.extend(f"{team}: {e}" for e in problems)
            except Exception as exc:
                errors.append(f"{team}: {type(exc).__name__}: {exc}")
    if not rows:
        raise RuntimeError("No player records fetched; retaining previous snapshot")
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        jobs = {pool.submit(defense_summary, team, day, SEASON): team for team in teams}
        for future in as_completed(jobs):
            team = jobs[future]
            try:
                defense[team] = future.result()
            except Exception as exc:
                errors.append(f"Defense {team}: {type(exc).__name__}: {exc}")
    ranked = assign_statistical_ranks(attach_matchups(rank_players(rows, 3), games, defense, adjust=True))
    if isinstance(ranked, pd.DataFrame):
        ranked = ranked.to_dict("records")
    else:
        ranked = list(ranked)
    if not ranked:
        raise RuntimeError("No eligible rankings; retaining previous snapshot")
    ranked = fill_jersey(ranked, errors)
    ranked = fill_birthdates(ranked, errors)
    history = []
    if include_history:
        try:
            hist, hist_errors = fetch_multi_history(ranked, games, day, max_players=len(ranked), years=3)
            history = hist.to_dict("records") if isinstance(hist, pd.DataFrame) else list(hist)
            errors.extend(str(e) for e in hist_errors)
        except Exception as exc:
            errors.append(f"History: {type(exc).__name__}: {exc}")
    # pandas/numpy scalars and NaN must not corrupt the JSON snapshot.
    def clean(obj):
        return __import__('json').loads(pd.Series([obj]).to_json(orient='values'))[0]
    return {"day": day, "games": clean(games), "rankings": clean(ranked), "history": clean(history), "errors": errors}


def compute(day, include_history=True):
    data=build_slate(day, include_history=include_history)
    path = save_snapshot(day, data["games"], data["rankings"], data["history"], data["errors"])
    print(f'Saved {len(data["rankings"])} players, {len(data["history"])} historical profiles to {path}')
    return path

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("day", nargs="?", default=datetime.now(ZoneInfo("America/New_York")).date().isoformat())
    parser.add_argument("--skip-history", action="store_true")
    args = parser.parse_args()
    compute(args.day, include_history=not args.skip_history)

