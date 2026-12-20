# Changelog

Newest first. Model details: [MODEL_CARD.md](MODEL_CARD.md). Older release notes: [docs/notes/](docs/notes/).

## Canonical team names (2026-12-20)

* New team_names.py (parallel to player_names.py): one lookup table + bounded-cache fallback normalizer for all 32 NHL teams.
  canonical_abbr / canonical_name / official_name / canonical_city / nickname / match_key / code_or_raw. Handles ESPN and book codes
  (LA, SJ, NJ, TB, WAS, MON, VEG, CLS, UTAH, PHX, ARI), city spellings (Montréal, St. Louis / Saint Louis, Las Vegas), diacritics,
  punctuation and voice-dictation mishearings (Montreal Canadians, Vegas Golden Night, Tampa Bay Lightening, Seattle Cracken ...).
* The five copies of the team-name table and the ESPN alias dicts now come from it; odds boards, EdgeLab prices, storylines, injury filter,
  goalie / matchup / live / first-goal modules, Numbers and the snapshot reader route team codes and names through it.
  Display spellings are unchanged (Numbers gematria still scores the same text); saved snapshot files are normalized on read, not rewritten.

## Layout overflow guard (2026-12-12)

* New layer assets/overflow_guard.css (loaded before the theme-contrast layer; theme tokens and the 13px floor unchanged).
* Home featured matchup: team names were crushed to 3-4 letters per line at 768/1024 (now stacked logo over name),
  and "PREDATORS" ran into the VS block at 1440 (columns can now shrink; name size scales with 3.4vw).
* Home "Tonight's top target": long surnames split mid-word on phones; names now break only when a word cannot fit.
* Prediction Models side-by-side tables: "Marchessault" split mid-word at 390/768; the stat now sits under the name in narrow cards.
* Odds board (phone): player names cut with an ellipsis now wrap. Live Next Goal: venue names wrap; "HISTORICAL" split fixed.
* Page-level safety net: no sideways page scroll.

## Odds board: section boxes and per-game 🎯 / ⭐ row marks (2026-12-07)

* The top of the multi-book board is three bordered sections with headers: "Where books agree"
  (Tightest consensus 🎯 and Shortest-priced favorite ⭐, side by side; stacked on phone),
  "Where they disagree in a way worth a look" (⚡ discrepancies), and "Single books far off the pack"
  (Outliers). The cards keep their ⭐/🎯/⚡ symbols and the market-aware lead-ins. The grid cells are unchanged.
* Grid rows now mark the Tightest consensus 🎯 and Shortest-priced favorite ⭐ for each game (same
  rules as the cards; at most one of each per game and market). Symbols sit after the jersey chip in
  a fixed order (🎯, ⭐, ⚡); a long name ellipsizes before them. The legend explains both the cards
  and the per-game row marks. Works for Anytime goal and First goal scorer.
* The callouts html_block still carries the `.v61-obd` CSS scope so the section boxes style correctly
  on the live Odds tab.

## Odds board: First goal scorer next to Anytime goal (2026-12-07)

* New Market choice "First goal scorer (Yes)" on the multi-book odds board, right after "Anytime goal (Yes)".
  Same grid (book columns, green ✓ Best, amber Off, red Way off, Tight badges), the same four cards
  (Tightest consensus, Shortest-priced favorite · "Based on odds", Interesting discrepancies with ⚡, Outliers),
  the lead-ins and the legend. Captions name the selected market ("Where books agree · First goal scorer.").
* No extra PropLine request: the board reads the one cached `player_first_goal` fetch the First goal board
  already makes (`np_firstgoal_cached`), which now also keeps its shared-schema rows. Switching Market keeps the
  Game, Team and Show selections. Anytime and First goal rows are never merged, even for the same player.
* Thresholds are unchanged (20/40¢ amber/red, 3 books within 5pp tight, 8pp + tier-one + top 3 per game,
  check line at 25pp). Model-backed flags stay Anytime-only and a caption says so on First goal.
* Fix: the cards block is rendered in its own html_block, outside the table's `v61-obd` section, so none of its
  card styling applied in the live app; the block now carries the `v61-obd` scope itself.
* An empty First goal market shows a neutral "No first-goal prices yet" message.

## Prediction Models: Two-Goal Watch (2026-12-07)

* New "Two-Goal Watch" section on the Prediction Models tab, under tonight's top 10: the ten skaters most set up
  for a 2+ goal night, ranked by a transparent 0–100 heuristic (not a calibrated probability). Each row shows the
  player, team, opponent and listed goalie, the score, and one chip per signal with its real value: shot volume
  (SOG/g, saturating at 5+), power-play role (PP1/PP2 and PP TOI per game), 2-goal games this season, goals in the
  last 3, and goals / SOG / multi-goal games against tonight's listed starter.
* Weights live in `twogoal_v74.WEIGHTS` (volume 32%, PP 24%, 2-goal games 18%, streak 13%, vs goalie 13%). A missing
  signal counts as neutral and is labeled; small samples are shrunk; head-to-head needs 5+ SOG to move the score.
* Data: the app's situational context and listed starters, the goalie play-by-play counts behind "Who scores most on
  him" (now also counting multi-goal games per shooter), plus one new cached pull — each pool player's current-season
  NHL game log (40 players, cached per slate day). The PP / season skater report is paged through (the NHL stats API
  now returns at most 100 rows per request).
* Feature flag `FEATURE_TWO_GOAL_WATCH` (default on). Responsive at phone, tablet and desktop widths (chips stack
  two-up, 13px minimum, theme contrast tokens). Display only: no model, rank, accuracy or log changes.

## Odds board: merge “Last, First” book names (2026-12-07)

* BetRivers and Unibet send some players as "Horvat, Bo". The board treated that as a second
  player, with no team, next to the main "Bo Horvat" row. The shared name cleanup now flips a
  clear "Last, First" form to "First Last" (extra whitespace collapsed) after the existing
  team/jersey suffix strip, so "Horvat, Bo (NYI)" becomes "Bo Horvat". The clean "First Last"
  name is what the board displays. "Smith, Jr." is left alone. The same helper is used by
  Projected scorers, the first-goal board, Market scanner matching, and jersey lookup.
* A comma row with no team still folds into the main row through the existing alias/team-compatible
  merge. Same-name players on opposite teams stay on separate rows.

## Odds board: star and target on the consensus and favorite cards (2026-12-07)

* The Shortest-priced favorite card heading gets a ⭐ and keeps its "Based on odds" label. The
  Tightest consensus card heading gets a 🎯. Both appear as legend chips next to the existing ⚡
  discrepancy chip, with a short plain-English note in the legend. The emoji is decorative
  (`aria-hidden`); the heading text and aria-labels are unchanged. 13px minimum and wrapping
  are unchanged. No new marks on grid rows, and no change to how the cards are computed.

## Odds board: jersey numbers next to player names (2026-12-07)

* Each player row on the multi-book grid shows a small muted "#25" chip next to the name when the
  number is known, and stays blank when it is not. The chip sits with the name, wraps cleanly, and
  stays at least 13px on phone, tablet and desktop.
* Numbers come from the same source as the Numbers / Life Path tab: the slate snapshot’s Jersey
  column, filled from the public NHL roster feed (api-web.nhle.com, no key) and the existing
  6-hour roster cache (`v55_rosters_cached`). Matched by player name plus team. No new paid API calls.
* A trailing "#NN" on a book’s player name is still stripped before matching. A number that agrees
  with the roster (or with another book’s suffix) confirms a merge; a conflicting number never
  forces two rows together on its own. Same-name players on opposite teams stay on separate rows.

## Odds board: merge player names with a team or jersey suffix (2026-12-07)

* Some books (notably Bovada) send player names with a trailing team in parentheses, e.g. "Adam Beckman (COL)",
  or a trailing jersey number, e.g. "Elias Nils Pettersson #25". The board treated those as a second player.
  The shared name cleanup now strips a trailing team code or full team name in parentheses, and a trailing
  "#25" / "# 25", before matching. The clean name is what the board displays.
* If the quote has no team, the stripped suffix fills it. A suffix that conflicts with a provided team is
  ignored (the provided team wins) and the name is still cleaned. Two genuinely different players with the
  same name on opposite teams in the same game stay on separate rows. Parentheses that are not a team
  (for example "Nicholas (Nick) Suzuki") are left alone.
* The same cleanup applies to Projected scorers, the first-goal board, and Market scanner name matching,
  through one shared helper (`odds_scorers_v59.split_name_suffix`).

## Odds board: readable edge flags and a connected top-to-grid story (2026-12-07)

* Edge flags on the multi-book board — ⚡, Tight, ✓ Best / Off / Way off, and the legend chips —
  now use a 13px minimum type size, wrap instead of clipping, and stack under the player name or
  the American odds on narrow widths (same container-aware pattern as the matchup targets fix).
* Short one-line lead-ins connect the top section to the grid: "Where books agree" (Tightest
  consensus and the Shortest-priced favorite, still side by side), then "Where they disagree in
  a way worth a look" (Interesting discrepancies, full width), then "Single books far off the
  pack" (Outliers, full width), then "The full board." Legend labels match the grid (Best, Off,
  Way off, Tight, ⚡). "Based on odds" stays on the favorite card. Empty cards still show a brief
  neutral line. No new computations.

## Odds board: callout cards in a CSS grid (2026-12-07)

* The board top section is four distinct cards: Tightest consensus and Shortest-priced favorite
  side by side, then Interesting discrepancies and Outliers. Each card has a labeled header,
  a bordered rounded container, and tidy list rows. On desktop and tablet (768px and up) they
  sit in a two-column grid; under 768px they stack. Empty Interesting or Outliers sections
  keep the card and show a muted "None tonight". Colors use theme CSS variables.

## Odds board: show Interesting discrepancies on the live Odds tab (2026-12-07)

* The Interesting discrepancies list and ⚡ markers are computed from the Game/Team-scoped
  lines, then passed into the Odds tab render. They no longer disappear when the Show filter
  is Tight only (or another flag filter). Tight badges, cell colours, and the Outliers list
  are unchanged. The approved 8pp / tier-one / top-3 rule is unchanged.
* Callouts render in their own block above the grid so the list stays visible.

## Matchup: "Who scores most on him" goalie leaderboard (2026-12-07)

* Open a game on the Matchup page: each goalie gets a top-10 table of the shooters who have scored on him
  across EVERY club he faced (this season and last), with a toggle "By goals" / "By goals per shot".
  Columns: Player, Pos (C/LW/RW/D), Team (latest club vs him), G, SOG, G/SOG and an Adjusted rate (goals per
  shot shrunk with 20 ghost shots toward the league rate for the shooter's own position). The per-shot ranking
  needs 10+ SOG. A compact "Clubs that score on him" table (goals, shots, SV%, ratio vs his own rate) sits below.
  Layout adapts to the card width (phone / tablet / desktop). Flag: FEATURE_GOALIE_BOARD (default on).
* Same play-by-play as the position chip, no extra requests: the per-game goalie cache is now schema 2
  (per shooter + per club counts; old position-only files are refetched once, kept if offline); cache cap 3 -> 6 MB.
* Blind-spot fix: Home "vs G" player markers now count a skater's shots and goals against the goalie whichever
  club he played for (before: only games against his current club); the team marker uses the per-club play-by-play
  counts. Thresholds unchanged. Window is now this + last season (was since 2021-22 for the player marker).
* Matchup threat rows, H2H flags and the reverse view use the all-club numbers for the two goalies of the open game.

## Odds board: Interesting discrepancies (2026-12-07)

* A compact "Interesting discrepancies" list sits near the top of the board, separate from Tight badges
  and the Outliers list (both unchanged). Only notable gaps appear: the best-to-worst implied chance
  across books must be at least 8 percentage points, and at least one price must come from a tier-one
  book (FanDuel, DraftKings, BetMGM, Caesars, Fanatics, ESPN Bet / theScore Bet, bet365, BetRivers).
  Soft-book-only clusters are ignored. Survivors are ranked by gap, largest first, and only the top 3
  per game are shown (Game and Team filters apply). Those rows get a small ⚡ marker.
* A gap of 25 percentage points or more is still listed and labelled "check line", not hidden.
  Thresholds, the per-game cap and the tier-one list live in one constant, `INTERESTING`.

## Odds board: Tight badge on every close cluster in the full grid (2026-12-07)

* The full multi-book grid always shows every sportsbook column (a dash if that book has no price on the line).
  On phones and tablets the grid scrolls sideways and the player column stays sticky; book columns are not dropped.
* Every line whose books cluster tightly gets a Tight badge and a row tint, plus a legend chip, so you can scan
  the whole slate. Tight means 3 or more books and an implied-probability spread of 5 percentage points or less
  (about 20 cents near even money; longshots are compared in probability, not raw cents). One constant,
  `TIGHT_CLUSTER`. The Show filter has a new Tight only option. Game and team filters still apply.
* The Tightest consensus, Shortest-priced favorite and Outliers cards at the top of the board are unchanged.

## Odds board: per-game and team filters, consensus callouts (2026-12-07)

* The Game dropdown now lists every matchup on the slate as `AWAY @ HOME · start time ET` (sorted by start,
  default still All games), built from the schedule plus any odds rows so games appear even before prices load.
  A selected game with no prices shows "No odds yet for this game". The selection is kept in session state.
* The free-text "Team or game search" box is replaced by a Team dropdown (All teams, then every team on the
  slate). Picking a team selects that team's game; picking a different game clears a conflicting team. Filtering
  is only by game — the two controls stay in sync and do not fight.
* Each line names the best book next to the existing green ✓ Best badge. Two cards sit at the top of the board:
  **Tightest consensus** (smallest cents spread between books, with the best price) and **Shortest-priced favorite**
  (shortest consensus price, labeled "Based on odds"). An Outliers list summarizes books more than 20¢ (amber)
  or 40¢ (red) off the median of the others. All three respect the Game / Team filter and stack cleanly on
  phone, tablet and desktop.

## Odds board: show PropLine prices when tonight's snapshot is missing (2026-12-07)

* The Odds tab built the multi-book board's slate only from `np_snapshot['games']`. On a day with no saved snapshot
  (today, before the workflow has run) every PropLine quote was dropped as "event not on this slate" and the board
  showed "No games on this slate", even with a working `PROPLINE_API_KEY`.
* The board now uses the same `schedule_cached` fallback as the Home tab, and will also build the slate from the
  odds rows themselves, so a live feed still renders. Added an end-to-end regression test with a mocked PropLine
  response.

## Odds provider switched to PropLine (2026-12-07)

* New `propline_api_v68.py`: the one PropLine client. Key = Streamlit secret `PROPLINE_API_KEY` (any capitalisation, a
  `[propline]` section, or the `PROPLINE_API_KEY` environment variable), sent only as the `X-API-Key` header. Base URL
  `https://api.prop-line.com/v1`; NHL is `hockey_nhl`.
* Every odds feature now calls ONE bulk endpoint, `/v1/sports/hockey_nhl/odds?markets=...`, which returns every game
  with every book: anytime goal (`player_goals`), first goal (`player_first_goal`) and game lines (`h2h,spreads,totals`).
  PropLine's market names and its three player-prop shapes are mapped back to the app's quote schema, so the board,
  colour coding, "All games" default, Home widgets and EdgeLab are unchanged. DFS pick'em apps, alternate lines, team
  totals, period lines and suspended rows are dropped.
* Status line: source PropLine, requests used / remaining today (X-Daily-* headers). Errors name `PROPLINE_API_KEY` and
  PropLine's own codes (invalid_api_key, upgrade_required, daily_limit_exceeded, burst_limit_exceeded).
* Free-tier care (1,000 requests/day): 30-min shared cache, 15-min cache for empty answers, Retry-After respected on 429,
  in-app daily budget guard, and a file-backed workflow budget (`snapshots/propline/budget.json`) for the paper log and
  first-goal log. `precompute.yml` passes `secrets.PROPLINE_API_KEY`.
* Removed: The Odds API key lookup (ODDS_API_KEY, PAID_ODDS_API_KEY and backup aliases), two-key rotation and regions.

## EdgeLab: paper log (engine vs no-vig price), closing price, results, backtest helper (2026-11-30)

* New `paper_log_v63.py`, run by the slate workflow every 30 min (`python paper_log_v63.py update || echo ...`). For games
  starting within 3 h it records every pre-game skater's `scorer_patterns_v62` chance, the no-vig fair % (`odds_scorers_v59`
  median implied x 0.86), best book + price, books count, spread (`odds_board_v61.spread_cents`) and flags (fewer than 3
  books, books disagree, stale price). The last pre-puck-drop scan is the closing price; started games are frozen. Results
  (scored / no goal / void = did not play) come from the NHL score feed + boxscore. Injured players (ESPN) are never logged.
* Prices: The Odds API with the `ODDS_API_KEY` repo secret (~2 credits per game per run, window only), else or on any feed
  error the free ESPN DraftKings props (one book, flagged). Store: `snapshots/paper/<day>.json` (compact arrays, < 100 KB).
* `backtest(start, end, top_n)`: top N per night by edge x confidence -> hits, win rate, flat $1 P&L at the closing best price
  (early "closes" counted as fallbacks). EdgeLab shows tonight's log read-only below the engine list.
* Paper only: no bet placement, stakes, Kelly or numerology; never feeds the Model / NP / engine / accuracy logs.

## Numbers: omit injured players from gematria results (2026-11-23)

* Anyone listed as injured on the existing public ESPN injuries feed (the same
  `storylines_v58.espn_fetch('injuries')` source Home / parlays already use) is
  dropped from every Numbers tab ranking, filter, overlay and table. That includes
  Out, Day-To-Day, Injured Reserve and Long-Term Injured Reserve. Suspension stays
  (it is on the feed but is not an injury). The cut happens once, upstream of
  `num_slate_targets`, on the tab's local rankings frame — not on the shared
  session rankings, and not on saved gematria logs.
* If the feed cannot be loaded, the tab keeps the unfiltered results, logs the
  failure server-side, and does not show a note or control.

## Prediction Models: experimental Blend restored (2026-11-22)

* Owner request: the Blend column is back exactly as before 3549783. That means four tables (Model, NP, Blend, Books), the
  "which system leads" share, the Blend column in the night-by-night table, the EXPERIMENTAL note and weights captions,
  and its own "Blend · experimental" row in overall accuracy. It reads the nightly blend log, which the overnight job
  kept writing. The anytime-goal engine stays on EdgeLab only, and its overall accuracy row stays. The List / Nyah row
  stays removed.

## EdgeLab: numerology overlay on the anytime-goal list (2026-11-22)

* A new numerology overlay toggle sits above the anytime-goal list. It is off by default, like the Numbers overlays.
  When on, each engine pick gets purple chips from the Numbers tab's own matching code (numerology_overlay_v62 calls
  player_targets_v49, daily_patterns_v60 and lifepath_v61; nothing is re-implemented):
  * Gematria D / A / T: day, arena and team matches.
  * Daily pattern numbers: English root, English total or jersey number.
  * Life Path chain hits.
  You pick which families count; the default is Gematria only. A "Tighter list" toggle (also off by default) shows only
  engine picks with at least one match, keeping their engine rank. Honest empty states cover each case.
* Display and filter only: numerology never changes the % or the order.
* Walk-forward check, 19 saved nights, engine top-20 (380 picks):
  * Gematria match: 31/114 (27%).
  * Daily pattern match: 41/156 (26%).
  * Life Path match: 51/179 (28%).
  * Any of the three: 79/287 (28%).
  * The whole engine top-20: 109/380 (29%).
  * Gematria results equal the frozen gematria_log_v59 records.
  No family made a tighter list that scored more often.

## EdgeLab: anytime-goal engine (tonight's patterns) is now the whole tab (2026-11-22)

* EdgeLab now shows only "Anytime goal · tonight's patterns": the estimated chance each skater still in play
  (unstarted or live) scores 1+ goal tonight. The old EdgeLab view is gone from the page (book price status / price
  gaps card, Model-vs-price table, stat strip, settled-results line and captions). Its modules stay because other
  pages use them (edgelab_prices_v60 → home price gap and odds board; edgelab_v58/v55 → edge flags and price helpers).
  The MoneyPuck xG credit caption moved with the tab.
* Prediction Models no longer shows the engine (the Scorer Patterns section added earlier today is removed there).
* Method: L2 logistic fit (lambda 50) over the last 14 scored nights on 12 pre-game traits plus the app Model's logit,
  so overlapping traits (shots, form, forward, top-50) count once and only what each adds on top of the others is
  weighed. Tonight's scorers so far are the live input: a MAP update shrinks the recent fit toward tonight's
  scorers vs non-scorers in started games (time-weighted), prior strength tau 100 (about 4-5% of the weights tonight),
  needs 3+ scorers. Live games are scaled by minutes left. Tonight's scorers are listed separately with their shared
  traits; finished games are skipped. Live chips (assists, shots, leaky goalie) are context only, not in the %.
* Walk-forward check, 19 saved nights (later games of each night, earlier games as "tonight so far"): log loss 0.3530
  vs 0.3552 for the app Model alone, AUC 0.712 vs 0.706, top-10 hits 59/190 vs 55/190 (old pattern-fit list 48/190).
  A heavy tonight weight (tau 3, ~55%) was worse (log loss 0.3623, AUC 0.684), so it is kept modest. Platt
  re-calibration was tested and rejected (worse log loss). Accurate variants still rank stars high (stars do score
  more); the joint fit removes the double counting but does not add star lean versus the old score.
* Overall accuracy label: "Anytime goal · tonight's patterns (EdgeLab)" (not tracked yet). Display only: no change to
  the model, NP ranks, threat weights or logs.

## Prediction Models: Scorer Patterns replaces the experimental Blend (2026-11-22)

* Retired the EXPERIMENTAL Blend column (model chance × gematria layer hits) from every view: the page column, the
  "which system leads" summary, the night-by-night table and the overall accuracy table. Its own docs said it "adds
  nothing measurable"; over the saved history it hit 106/300 vs the plain Model's 108/300. The nightly record writer
  (snapshots/accuracy_blend/) is kept because those records also carry the rebuilt Model / NP top-10s used for nights
  without a saved accuracy entry. The page no longer computes gematria layers at load.
* New `scorer_patterns_v62` section under the overall accuracy table: learns which pre-game traits were over-represented
  among real scorers over the last 14 scored nights (saved slate snapshots + accuracy results, plus the NHL score feed
  for PP goals / points / assists in the prior 7 days), keeps a trait only with enough sample, lift ≥ 1.2 and a 95%
  Wilson lower bound above the base rate, then lists skaters in unfinished games who fit (Fit 0-100, plus live signals
  from tonight's goals: assists, shots, leaky goalie, PP). Tonight's scorers are left out. Pattern fit, not a
  probability; display only (no effect on the model, NP ranks, threat score weights or logs).
* Overall accuracy: the Blend row is replaced by "Scorer Patterns · pattern fit" (not tracked yet); The List / Nyah
  reference-only row was removed (separate commit).

## Numbers: English-only day match re-applied (2026-10-24)

* Re-applied the day-match rule from fbcef82 at the owner's request: a day match counts only when the player's English
  digit (== Reduction) equals the universal day. A Reverse digit equal to the day is a different English digit (9 − d),
  so counting it doubled the day-match odds (2/9 instead of 1/9) and over-filled the hot tier. `DAY_METHODS` = English;
  the date & arena table never ticks Rev for the date (no REV tag); Player Matches view, legend and captions say so.
* The TOP PICK tie-break from 1a9745d is unchanged (score → model chance → form → shot rate → English total → id).
  Arena and team matching are unchanged.
* Tonight (2026-10-23, universal day 7, all 76 players): day matches 21 → 11, hot tier 21 → 11, blaze 0 → 0, date &
  arena table 30 → 20 rows (date 21 → 11, arena 9 → 9). This equals the gematria history record frozen for 2026-10-23
  (date 11, arena 9); saved history files are not rewritten. New records carry method hash c4a53fff43ea.

## Projected scorers from sportsbook odds (2026-10-23)

- New **Projected scorers (odds)** section (`odds_scorers_v59.py`): anytime-goal prices → implied chance → no-vig chance (fixed 0.86 margin, measured on 4,958 real DraftKings props, because the market only posts "Yes" prices) → consensus (median) across books, best price + book, every book's price. Odds only, no model numbers.
- Sources in order: The Odds API (only with `ODDS_API_KEY`; reuses the Odds tab's cached fetch, no extra credits) → free ESPN DraftKings props (cached 30 min) → empty state. Never demo data. OddsJam is paid/key-gated and not used.
- Placement: very top of the ⚡ Odds tab (everything else unchanged below), and on Home directly above Matchup targets (top 5, same renderer and data). Flag `FEATURE_ODDS_SCORERS` (default on).

## Numbers fixes (2026-10-23)
* Numbers TOP PICK tie-break: the model chance now comes from the next-goal model's player records (`pid` + `lam_game`,
  the same ones Home uses) via `numbers_v58_ui.model_p_from_results`. Before, it was built from ranking rows, came out
  empty (`{'None': 0.0}`), and every tie fell to alphabetical order. It is still only a tie-break inside equal points.
* TOP PICK tie-break order inside equal points is now model chance → form index (`V3.2 Adjusted Index`) → shot rate
  (`Shots/G L5`, L10 fallback) → raw English name total → player id (final deterministic key). Never alphabetical; a value
  missing for a player ranks lowest at that stage (`numbers_v58_ui.pick_order`).
* **Reverted** the English-only day match from fbcef82 at the owner's request: a Reverse digit equal to the universal day
  counts as a day match again (`DAY_METHODS` = English, Reverse; Reverse = 9 − English). The date & arena table's Reverse
  hits, REV tag, Player Matches view and captions are back to the old rule. Tonight (2026-10-23, all 76 players): day
  matches 11 → 21, hot tier 11 → 21. The gematria history record frozen for 2026-10-23 under the narrowed rule is left
  as frozen (method hash c1543e197ec2); later records carry the new method hash.

## Audit Phase 1 (2026-10)
* D1 Defencemen's in-game pace counts missed + blocked attempts, capped (`MODEL_D_ATTEMPTS`, ON; 2026-04-04 log loss
  3.4284 → 3.4157). E2 deferred to the Phase 2 multi-night backtest.
* P1.7 Official basics: this changelog and the model card; release notes moved to `docs/notes/`; prediction hashes and
  model version on frozen entries; Python 3.11 pin + `requirements.lock`; shared footer (21+ / 1-800-GAMBLER, data
  sources, not affiliated with the NHL, not betting advice, model card link); streamlit >= 1.50.
* P1.6 Gematria / Numbers picks separate from model picks (Long Shot: two labelled options; tracker: model-only rates).
* P1.5 Win % V2 behind `MODEL_WINPROB_V2` (default OFF: 2026-04-04 regression 0.6499 → 0.6645).
* P1.4 Shots-share baseline beside every accuracy number.
* P1.3 Power-play double count fixed (`MODEL_PP_COHERENT`, ON; 2026-04-04 log loss 3.4593 → 3.4284).
* P1.2 xG point-in-time gate. P1.1 Full accuracy log with Brier / log loss / reliability.
* Fix: startup crash after in-place Cloud update (stale project modules), 996c99e.

## Earlier releases
| Version | Notes |
|---|---|
| V5.9 (+ xG) | [V59_NOTES](docs/notes/V59_NOTES.md), [V59_XG_NOTES](docs/notes/V59_XG_NOTES.md) |
| V5.8 | [V58_NOTES](docs/notes/V58_NOTES.md) |
| V5.7 | [V57_NOTES](docs/notes/V57_NOTES.md) |
| V5.6 | [V56_NOTES](docs/notes/V56_NOTES.md), [BACKTEST_V56](BACKTEST_V56.md) |
| V5.5 | [V55_NOTES](docs/notes/V55_NOTES.md) |
| V5.4 | [V54_NOTES](docs/notes/V54_NOTES.md) |
| V5.0–V5.3 | [V50](docs/notes/V50_NOTES.md) · [V51](docs/notes/V51_NOTES.md) · [V52](docs/notes/V52_NOTES.md) · [V53](docs/notes/V53_NOTES.md) |
| V4.x | [V4](docs/notes/V4_NOTES.md) · [V41](docs/notes/V41_NOTES.md) · [V42](docs/notes/V42_NOTES.md) · [V421](docs/notes/V421_NOTES.md) · [V43](docs/notes/V43_NOTES.md) · [V44](docs/notes/V44_NOTES.md) · [V45](docs/notes/V45_NOTES.md) · [V46](docs/notes/V46_NOTES.md) · [V47](docs/notes/V47_NOTES.md) · [V48](docs/notes/V48_NOTES.md) · [V49](docs/notes/V49_NOTES.md) |
| V3.x | [V35](docs/notes/V35_NOTES.md) · [V37](docs/notes/V37_NOTES.md) · [V38](docs/notes/V38_NOTES.md) · [V381](docs/notes/V381_NOTES.md) · [V382](docs/notes/V382_NOTES.md) · [V383](docs/notes/V383_NOTES.md) · [V384](docs/notes/V384_NOTES.md) · [V385](docs/notes/V385_NOTES.md) · [V386](docs/notes/V386_NOTES.md) · [V387](docs/notes/V387_NOTES.md) · [V3871](docs/notes/V3871_NOTES.md) · [V388](docs/notes/V388_NOTES.md) |
