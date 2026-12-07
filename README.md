<p align="center"><img src="assets/logo_full.webp" alt="Null’s Playbook" width="280"/></p>

# Null’s Playbook V5.9

**[Model card](MODEL_CARD.md)** · **[Changelog](CHANGELOG.md)** · release notes in [`docs/notes/`](docs/notes/). Not betting advice · 21+ · 1-800-GAMBLER · not affiliated with or endorsed by the NHL.

**Python 3.11 everywhere** (`.python-version`, CI, precompute, devcontainer). Exact versions: `requirements.lock` (`uv pip compile requirements.txt --python-version 3.11 --python-platform linux -o requirements.lock`); `requirements.txt` is what Streamlit Community Cloud installs; it pins `streamlit` and `starlette` to the tested lock versions (V6.1, white-screen hardening) and keeps ranges for the rest. Community Cloud ignores `runtime.txt` / `.python-version`: pick **3.11** under *Advanced settings* when deploying (changing it later needs delete + redeploy). Do not add a `uv.lock`: Cloud would prefer it over `requirements.txt`.


V5.9 merges the Research hide (everything below Top 10 Statistical Sleepers behind a flag) and the situational next-goal model (goalie SV%, PP TOI, line context), and adds 🚨 scored-tonight badges to Storylines, Live Next Goal, Edge Flags, the Home parlay / long shot and Research Top 10 lists. See `docs/notes/V59_NOTES.md`.

## V5.8

V5.8 tunes the app for phones and adds the Home parlay and long shot, scorer badges, the Numbers match table, arena names and the Storylines tab. See `docs/notes/V58_NOTES.md`.

## V5.7

V5.7 swaps in the owner’s logo (crowned N) for the old shield/Ø mark — favicon, `st.logo`, sidebar, Home hero, tab headers and footers. Nothing else changed. See `docs/notes/V57_NOTES.md`.

## V5.6

V5.6 adds the **⏱ Live Next Goal** model and tab (official NHL play-by-play, competing-risk next-goal %), Matchup Center goalie threats with real shooter-vs-goalie history, per-game numerology boards, **🚩 Edge Flags** against the opening anytime line, and a next-goal **backtest** with a write-once baseline (`python backtest_next_goal.py`, see `BACKTEST_V56.md`). See `docs/notes/V56_NOTES.md`.

## V5.5

V5.5 adds the **🧪 EdgeLab** tab (¼-Kelly edge scanner on demo rows or your own prices + your own probability), **GitHub-upload safety** (`check_repo_size.py`, `.gitignore`, snapshot pruning, per-month Track export, `GITHUB_UPLOAD.md`) and the approved **neon-arena redesign** (designed live Home, Night / Light / High-contrast themes, local fonts). See `docs/notes/V55_NOTES.md`. V5.4 features (Matchup Center, Track Record, goalies, Form %) are unchanged — see `docs/notes/V54_NOTES.md`.

Before pushing to GitHub: `python check_repo_size.py` (see `GITHUB_UPLOAD.md`).

Run: `pip install -r requirements.txt && streamlit run app.py`. Tests: `python -m pytest -q` (offline: `conftest.py` blocks all outbound sockets; fixtures in `test_fixtures_v54/`).

Secrets: `PROPLINE_API_KEY` (odds provider, V6.8; optional `SGO_API_KEY`) is read from Streamlit secrets (`.streamlit/secrets.toml` locally, the app's Secrets panel on Streamlit Cloud) or the `PROPLINE_API_KEY` environment variable. Never commit it. Example: `docs/secrets.example.toml`.

### Odds provider: PropLine (V6.8)

* All sportsbook prices (anytime-goal and first-goal props, game lines, the multi-book odds board, Home price gap and
  price intelligence, EdgeLab prices, the paper log and the first-goal workflow log) come from
  [PropLine](https://prop-line.com) (`propline_api_v68.py`). The key is sent only as the `X-API-Key` HTTP header, never
  in a URL. Older odds secret names from before V6.8 are no longer read; rename yours to `PROPLINE_API_KEY`.
* Free tier: 1,000 requests per UTC day (resets 7 PM ET in winter). One request returns every game on the slate with
  every book, so the app uses ~1 request per 30-minute refresh per market group (anytime props, game lines, first goal),
  plus an in-app daily budget guard (`PROPLINE_APP_DAILY_CAP`, default 600; stops when fewer than
  `PROPLINE_APP_RESERVE`, default 150, are left). Optional secret `PROPLINE_BOOKMAKERS` (comma-separated PropLine book
  keys) narrows the books.
* GitHub Actions: add the repository secret `PROPLINE_API_KEY` (Settings → Secrets and variables → Actions). The paper
  log and first-goal log share a daily budget file (`snapshots/propline/budget.json`, cap `PROPLINE_WORKFLOW_DAILY_CAP`
  default 250, reserve `PROPLINE_WORKFLOW_RESERVE` default 100). Without the secret the paper log uses the free ESPN
  DraftKings prices.

The tracker writes a SQLite file to `data/prediction_tracker_v54.sqlite` (override with `PLAYBOOK_TRACKER_DB`). On Streamlit Community Cloud the filesystem is ephemeral, so use the Track Record tab's **Export JSON** regularly and re-import after a redeploy.

## Future: Live Scoring Ticker

`live_scoring_future.py` is a **scaffold only**. `LIVE_SCORING_ENABLED = False`, and `app.py` does not import or render it. Nothing polls today.

* **Providers** (all `LiveScoreProvider` subclasses whose methods raise `NotImplementedError`):
  1. `NHLOfficialProvider` (primary) — `api-web.nhle.com/v1/score/{day}` for game states and `gamecenter/{id}/landing` → `summary.scoring` for goals. No key.
  2. `ESPNProvider` (fallback) — `site.api.espn.com/.../hockey/nhl/scoreboard` and `summary?event=`. No key. Map ESPN ids to NHL games by teams and start time.
  3. `SportsGameOddsProvider` (optional) — needs `SGO_API_KEY`, read **only** via `st.secrets` (`SportsGameOddsProvider.from_secrets()`); never an env var or a file in the repo.
* **Rate limits / polling lane:** NHL at most every 30 s, ESPN every 45 s, SGO every 60 s (or the plan's limit, whichever is slower). Poll only while a slate game is `LIVE`/`CRIT` (`should_poll`). On 429/5xx use `backoff_delay` (exponential with full jitter, capped at 300 s). One poller per server process, results in `st.cache_data` with a TTL equal to the poll interval, so browser sessions read the cache and never call providers directly.
* **Architecture:** `LivePoller.poll_once(day)` → provider `fetch_slate_states` → for live games `fetch_goal_events` → `dedupe_events` (provider event id, else game/period/time/scorer) → `prediction_tracker_v54.ingest_goal_events(conn, day, events, final=...)`, which also feeds the Track Record grading.
* **UI hooks:** `render_live_ticker(day, leaders)` is meant to sit on Home directly under the hero / stat strip, above the Four Leaders. It should highlight a goal by any of the four leaders (or a tracked pick) with a badge on that leader card. Matchup Center can reuse the same cached state for a per-game score line.
* **Turning it on:** implement the providers, add tests with recorded fixtures (no live calls in tests), then flip the flag and add one guarded `import` in `app.py`.

## Earlier releases

NHL slate analytics with V4.4 scheduled snapshots and mobile dashboard, plus optional sportsbook odds (The Odds API until V6.7, PropLine since V6.8) and CSV fallback. See `docs/notes/V44_NOTES.md` and `docs/notes/V45_NOTES.md` for setup.
