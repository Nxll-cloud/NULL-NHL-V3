# Power-play badges

Numbers (By Game), Predictions (Numbers + Odds), and Matchup Center use game-specific pregame PP1/PP2 projections. They don't affect rankings or scoring probability. Labels are hidden if the selected slate lacks a dated lineup, a player cannot be matched to an exact NHL player ID and team, the provider timestamp is missing or more than 36 hours before the game's listed start, or assignments conflict.

The dated file `snapshots/power_play/YYYY-MM-DD.json` has a matching `day` and a `players` list of objects: `game_id` (NHL schedule ID), `team` (NHL abbreviation), `player_id` (NHL ID), `unit` (1 or 2), `updated_at` (lineup source's ISO UTC timestamp), and `source` (provider name). Refresh the selected day's file from a game-specific lineup data source; do not copy yesterday's line combinations or infer units from box-score power-play minutes. No paid subscription, third-party scraping job or credential is configured by this change.

The initial Dec. 9 slate has the five teams with fresh Daily Faceoff team projections; Los Angeles was omitted because the source's update timestamp was Dec. 6. The app does not assume the unlisted team or player has no power-play role.
