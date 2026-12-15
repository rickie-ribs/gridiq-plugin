# Schema

SQLite. Query `v_solves` for nearly everything.

## `v_solves`: one row per solve

| Column | Meaning |
|---|---|
| `puzzle_id` | NYT's puzzle id. Joins to every other table |
| `puzzle_type` | `daily` or `mini` |
| `print_date` | The puzzle's date, `YYYY-MM-DD` text. **Not** the day it was solved: that's `solved_at` |
| `weekday` | 1 = Sunday … 7 = Saturday. Use `day_name(weekday)` to show it |
| `byline` | Constructors as printed: `Ann Byrd and Lee Park` |
| `editor` | Puzzle editor |
| `completed` | Always 1 today; only finished puzzles are stored |
| `seconds` | Solve time, whole seconds |
| `is_clean` | 1 = no checks, reveals or autocheck: a gold star's solve without help |
| `checks_used`, `reveals_used` | How many squares were checked or revealed |
| `autocheck` | 1 if autocheck was on |
| `star` | `gold`, `blue` or NULL, as NYT reports it |
| `solved_at` | When it was first finished, local time, `YYYY-MM-DD HH:MM:SS`. `strftime('%H', solved_at)` is the hour. May be NULL |
| `is_excluded` | 1 = the user hid this solve from statistics. It still counts for streaks |
| `source`, `fetched_at` | Which endpoint it came from, and when (Unix seconds) |

## Other tables

- `puzzles(puzzle_id, puzzle_type, print_date, weekday, byline, editor)`: every puzzle in the synced range, **solved or not**. Left join `solves` to find the ones not solved.
- `puzzle_constructors(puzzle_id, position, name, name_key)`: one row per credited constructor. Match people on `name_key` (lowercase), show `name`. Joining it to `v_solves` repeats a shared byline's solve once per person, so count `DISTINCT puzzle_id` for totals.
- `solves`: the rows behind `v_solves`, plus `raw_json` (NYT's answer as received, without the account id). See below.
- `exclusions(puzzle_id, reason, added_at)`: hidden solves.
- `sync_log`: one row per download window.

## What the solver typed: `solves.raw_json`

For solves with `source = 'games_state'`, `$.game_data.cells` is the finished grid as the solver entered it: an object of
square index → letters. Read it with `json_each(raw_json, '$.game_data.cells')`. It has no clue numbers or grid width.

- **Rebus:** a square with more than one letter (`length(value) > 1`). Nothing marks a puzzle as a rebus, so this is
  an estimate: it misses a rebus entered as a single letter, and includes squares that read differently across and down.

## Extra functions

| Function | Gives |
|---|---|
| `day_name(weekday)` | `Mon` … `Sun` |
| `mmss(seconds)` | `M:SS` text. Sort by the number, not by this |
| `median(x)` | Median, as an aggregate |

Sort weekdays Monday first with `ORDER BY (weekday + 5) % 7`.

Not stored: unfinished puzzles, clues, NYT's own answer key, difficulty ratings, or anyone else's times.
