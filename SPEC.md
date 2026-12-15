# GridIQ Plugin — Spec v0.2

The reference for metrics, labels and design is [GridIQ](https://apps.apple.com/us/app/gridiq/id6759573464), the iOS app this
plugin accompanies. "The app" below means GridIQ.

## 1. Summary

A Claude plugin that brings GridIQ's methods to Claude. It downloads a solver's NYT
Crossword history (Daily + Mini) into a local SQLite database, then gives Claude:

1. **Setup and sync** skills that download the data and keep it current.
2. **Scripted analyses** that port the app's statistics: report card, weekly report, records,
   trends, constructors, distributions, patterns, overview. Same numbers every time.
3. **An explore skill** (data dictionary + read-only SQL) for ad hoc questions.
4. **Dashboards**: a self-contained HTML page in the app's visual language, and, where the
   Claude app offers one, a dashboard/data artifact.

### Goals
- Full history in one setup run; later syncs fetch only what's new.
- All math in deterministic Python, ported from the app's calculators with matching tests.
- Zero third-party dependencies. **Python 3.9+ standard library only** (3.9 is the macOS system
  Python, so nothing needs installing).

### Non-goals (v1)
Leaderboards or cross-user data · writing to NYT ·
fill/word analysis of puzzle grids.

## 2. Constraints

| Constraint | Consequence |
|---|---|
| nytimes.com is unreachable from Claude's cloud workspace | Sync runs on the user's machine (Claude Code or the desktop app with local shell). Analyses run anywhere the DB is. |
| Unofficial endpoints that NYT changes | All network code in `nyt.py`. Fallback chain like the app's. Keep raw JSON. Fail loudly on shape changes. |
| `NYT-S` session cookie, which expires | User stores it themselves. Never in plugin files, the DB, logs or chat. One specific error on expiry. |
| Plugin directory is replaced on update | User data in `~/.gridiq/` (or `$GRIDIQ_HOME`). |

## 3. Architecture

```
gridiq-plugin/                       # repo = marketplace
├── .claude-plugin/marketplace.json  # lists ./plugin
├── CLAUDE.md · SPEC.md · README.md
├── plugin/                          # the plugin (only this installs)
│   ├── .claude-plugin/plugin.json
│   ├── skills/{setup,sync,report,explore}/SKILL.md
│   ├── skills/explore/references/{schema,metrics,example-queries}.md
│   └── scripts/
│       ├── cli.py                   # single entry point
│       ├── gridiq/                  # config, nyt, store, sync, metrics, analyses/
│       └── dashboard/{template.html,render.py,snapshot.py}
└── tests/                           # unittest; scrubbed fixtures

~/.gridiq/                           # user data, outside the plugin
├── gridiq.db · config.json (never the cookie) · dashboards/
```

Skills call `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cli.py" …`. Skills orchestrate; scripts compute.

## 4. Authentication

Cookie resolution order:
1. `NYT_S` environment variable
2. macOS Keychain: service `gridiq`, account `nyt-s`
3. `~/.gridiq/cookie.txt` (chmod 600) — for non-macOS

Rules:
- Setup tells the user how to copy `NYT-S` from their browser and to store it **in their own
  terminal** with `cli.py store-cookie`: a hidden prompt, saved to the Keychain (the value goes to
  `security` on stdin, so it is never in shell history or a process list), then checked with NYT.
  The command refuses to run without a terminal. Claude never asks for, reads or echoes the value.
- `cli.py doctor` reports where a cookie was found and whether NYT accepts it; never the value.
- No cookie stored: exit code 3 and a pointer to `/gridiq:setup`.
- Cookie headers go only to `www.nytimes.com`.
- On 401/403 (what `games/state` returns when logged out), exit code 3 with:
  *"Your NYT cookie has expired or is invalid. Refresh it and run /gridiq:sync again."*

## 5. Data acquisition (same rules as the app)

### 5.1 Endpoints

| Stage | Primary | Fallback |
|---|---|---|
| Puzzle list | `GET /svc/games/v1/archive/{crossword_daily\|crossword_mini}/{start}/{end}` — anonymous, ≤ 31 days inclusive, returns `[{id, print_date, byline, editor}]` | `v3/puzzles.json?publish_type=…` (currently 404) |
| Solve state | `GET /svc/games/state/{crossword_daily\|crossword_mini}/latests?puzzle_ids=…` — ≤ 30 ids, cookie; returns `states[].game_data` | `v6/game/{puzzle_id}.json` (stub for recent puzzles) |

Host `https://www.nytimes.com`. The chain moves to the fallback only on 400/404/410/5xx or a
decoding error; auth errors, 429 and connectivity errors stop the run.
A state chunk rejected with 400 is halved and retried.

`game_data` fields used: `firstSolve`, `playTimeSeconds`, `completionFraction`,
`firstSolveUsedAid`, `firstSolveRevealedOrReset`, `isAutocheckEnabled`, `checked`, `revealed`,
`star`. `cells`, the letters the solver typed, stays in the raw JSON for the explore skill. Unsolved puzzles are omitted from `states`. States are matched to the archive by puzzle id, not
by their own `print_date`, because NYT sometimes returns the wrong date there.

### 5.2 Sync behavior
- **Windows:** 30 days, walking backwards from tomorrow. One archive call + one state call per window.
- **What's fetched:** today and tomorrow always; otherwise only dates without a stored solve.
- **Backfill:** stop after 3 consecutive windows with 0 solves. Progress is committed per window,
  and a resumed backfill checks the newest window, then continues from the saved position.
- **Incremental:** walk backwards, stop at the first window with no new solves. Then re-check the
  last 60 days for gaps (a silent repair). `--full` walks the whole history again and
  fetches only what's missing.
- **Politeness:** 400 ms between requests; exponential backoff on 429/5xx, at most 5 retries.
- **Raw retention:** the raw state entry per solve, without the account id. Only completed puzzles are stored as solves, as in
  the app; every listed puzzle is kept in `puzzles`.
- **Output:** one line per window, then `+N solves, M updated, K errors, took Xs`.

## 6. Data model (SQLite)

```sql
CREATE TABLE puzzles (
  puzzle_id    INTEGER PRIMARY KEY,
  puzzle_type  TEXT NOT NULL CHECK (puzzle_type IN ('daily','mini')),
  print_date   TEXT NOT NULL,
  weekday      INTEGER NOT NULL CHECK (weekday BETWEEN 1 AND 7),
  byline       TEXT,
  editor       TEXT,
  UNIQUE (puzzle_type, print_date)
);
CREATE TABLE puzzle_constructors (
  puzzle_id  INTEGER NOT NULL REFERENCES puzzles(puzzle_id) ON DELETE CASCADE,
  position   INTEGER NOT NULL,
  name       TEXT NOT NULL,
  name_key   TEXT NOT NULL,
  PRIMARY KEY (puzzle_id, name_key)
);
CREATE INDEX idx_puzzle_constructors_key ON puzzle_constructors(name_key);
CREATE TABLE solves (
  puzzle_id     INTEGER PRIMARY KEY REFERENCES puzzles(puzzle_id),
  completed     INTEGER NOT NULL DEFAULT 1,
  seconds       INTEGER NOT NULL CHECK (seconds > 0),
  is_clean      INTEGER NOT NULL,
  checks_used   INTEGER NOT NULL DEFAULT 0,
  reveals_used  INTEGER NOT NULL DEFAULT 0,
  autocheck     INTEGER,
  solved_at     TEXT,            -- first finished, local time
  star          TEXT,
  source        TEXT NOT NULL CHECK (source IN ('games_state','v6')),
  raw_json      TEXT NOT NULL,
  first_synced_at INTEGER NOT NULL,
  fetched_at    INTEGER NOT NULL
);
CREATE TABLE exclusions (
  puzzle_id  INTEGER PRIMARY KEY REFERENCES puzzles(puzzle_id),
  reason     TEXT,
  added_at   INTEGER NOT NULL
);
CREATE TABLE sync_log (
  id            INTEGER PRIMARY KEY,
  run_started_at INTEGER NOT NULL,
  logged_at     INTEGER NOT NULL,
  mode          TEXT NOT NULL,
  puzzle_type   TEXT NOT NULL,
  window_start  TEXT NOT NULL,
  window_end    TEXT NOT NULL,
  listed        INTEGER NOT NULL,
  added         INTEGER NOT NULL,
  updated       INTEGER NOT NULL,
  errors        INTEGER NOT NULL,
  note          TEXT
);
CREATE VIEW v_solves AS
  SELECT p.puzzle_id, p.puzzle_type, p.print_date, p.weekday, p.byline, p.editor,
         s.completed, s.seconds, s.is_clean, s.checks_used, s.reveals_used, s.autocheck, s.star, s.solved_at,
         s.source, s.fetched_at,
         (e.puzzle_id IS NOT NULL) AS is_excluded
  FROM puzzles p
  JOIN solves s USING (puzzle_id)
  LEFT JOIN exclusions e USING (puzzle_id);
```
Migrations via `PRAGMA user_version`; any command applies them, with no sync needed.

## 7. Metric definitions (ported from the app)

| Metric | Definition |
|---|---|
| Solve time | Int seconds; `firstSolve` (time to first completion), else `playTimeSeconds`. Display `M:SS`, weekly totals `H:MM:SS`. |
| Clean | `games/state`: not `firstSolveUsedAid` and not `firstSolveRevealedOrReset`. v6: no checks, reveals or autocheck in `firsts`. |
| Filter | Puzzle type (daily/mini) + clean-only toggle, passed to every analysis. Excluded solves never reach calculators. |
| Day average ("usual") | **Mean** time for that weekday over all filtered solves. |
| Percentile | Share of same-weekday solves strictly slower than this time (denominator includes the solve). Labels: Top 5% (≥.95), Top 10%, Top 25%, Above Average (≥.50), Below Average (≥.25), Bottom 25%. |
| Performance color | great ≥.90, good ≥.75, average ≥.50, belowAverage ≥.25, poor. |
| Distribution | min/Q1/median/Q3/max per weekday, linear interpolation (Excel PERCENTILE.INC), needs ≥ 4 solves. |
| PR | Fastest filtered solve per weekday; ties go to the newer solve. A solve is a PR if ≤ the best of other dates. Near miss: within 5% slower. PR progression: strict improvements only. |
| Streak | Consecutive puzzle dates with a solve (late solves count). Current = run ending on as-of day or the day before. Uses the clean filter; includes excluded solves. Milestones 7/30/50, 100/200, then every 100 after a year, every 365. |
| Trends | 30-day rolling mean; per-weekday rolling mean of the last 52 solves; consistency = (1 − CoV) × 100, clamped 0–100, population std. |
| Constructor rating | Mean of (time ÷ weekday mean) − 1; negative = faster. Needs ≥ 2 solves. Shared bylines count in full for each person. |
| Weekly | Mon–Sun weeks; fastest complete week; the week in progress is never the fastest; rank among all complete weeks (full, Mon–Fri, weekend); per-day deltas. |
| Insights | ≤ 3: near-miss PR; "N {Day}s in a row"; last 8 weeks vs all-time ≥ 10% (≥ 9 solves, ≥ 4 recent); constructor ≥ 5% faster/slower. |
| Time ranges | All Time, 12 Months, each calendar year. |
| Year over year | Weekday averages, last 364 days vs the 364 before, then the mean of the changes; ≥ 4 solves per weekday in both. Plugin only. |
| Constructor list minimum | 5 solves when ≥ 10 constructors have that many, else 2. `--min-solves` overrides. Plugin only. |
| Outlier | Beyond 1.5 × (Q3 − Q1) from the box, per weekday; whiskers end at the last solves inside. ≥ 4 solves. Plugin only. |
| Pace at the time | Mean of the same weekday's solves from 12 before to 12 after, by finish time; ≥ 5 in the window. Hour of day = mean of (time ÷ pace) − 1. Worked out before `--range` is applied. Plugin only. |
| First year against now | Weekday medians in the earliest and latest years with ≥ 10 solves on ≥ 5 weekdays. Plugin only. |
| Help used | Solves that aren't clean, by the puzzle's year, whatever the clean filter. Plugin only. |
| Rebus | Any square in `cells` with more than one letter; unknown without `cells`. Counts use every solve, times the clean filter, ≥ 10 solves with and without. Misses a rebus entered as one letter. Plugin only. |

Report cards, weeks, overviews and constructor pages were compared with the app's own calculations on a
full history.

## 8. Scripted analyses

`python3 cli.py analyze <name> [--type daily|mini|all] [--clean-only|--include-assisted] [--range all|12m|YYYY]
[--date YYYY-MM-DD] [--name CONSTRUCTOR] [--min-solves N] [--json]`

`render <name>` takes the same filters plus `--out`, `--open` and `--image`. `query "<SELECT>"` runs read-only SQL.
`hide YYYY-MM-DD [--type] [--undo]` leaves a solve out of statistics (the app's "hide").

Standard envelope:
```json
{ "analysis": "report-card", "generated_at": "…", "params": {…}, "data_through": "YYYY-MM-DD",
  "summary": ["code-generated bullet", "…"],
  "results": { "daily": { "summary": […], "tables": {…}, "series": {…} }, "mini": {…} } }
```

| Name | Covers |
|---|---|
| `report-card` | One day's solve against that weekday's history |
| `weekly` | One Mon–Sun week, ranked against complete weeks |
| `records` | PRs by day, PR progression, streaks, milestones |
| `trends` | Totals, averages and rolling means by weekday |
| `constructors` | Ratings for every constructor, or one person's page |
| `overview` | All of the above, for dashboards |
| `distributions` | Every time by weekday, with box plots and outliers. Plugin only |
| `patterns` | Pace and solves by hour of the day, first year against now, help used, rebuses. Plugin only |

Summary bullets come from code (the app's insight rules), so headlines are stable. The app's Year in
Review isn't ported; `trends --range YYYY` covers one year.

## 9. Skills

| Skill | Behavior |
|---|---|
| `setup` | Explain the whole picture and the ToS risk first. Check Python. Walk the user through storing the cookie (they run the command). `doctor`, then backfill. Report solve counts and date range. Offer the first report. |
| `sync` | Incremental sync, report the summary. On exit 3, cookie-refresh steps only. |
| `report [name]` | Render the report, present its findings, show the dashboard: a private artifact if the user has agreed to publishing (asked once), else an image, else the browser. Sync first if today's solve is missing. Default `report-card`. |
| `explore` | Triggers on questions about the user's own crossword history. Loads schema + metrics references. Read-only SQL via `cli.py query`. Prefers a scripted analysis. States n and filters. Compares habits with the solver's pace at the time, and checks medians beside averages. |

## 10. Dashboard

- Self-contained `template.html` (inline CSS/JS, plain SVG charts, no CDN), data injected as JSON;
  written to `~/.gridiq/dashboards/{analysis}.html`, readable only by the user. Fonts are embedded.
- App tokens: ink/paper/gold palette, `blue500`, day-of-week colors, performance scale, PR purple;
  Instrument Serif display, DM Sans UI, system monospaced numerals; 4 px grid; light + dark.
- The same file publishes unchanged as a claude.ai artifact. `publishing on|off` keeps the user's choice in
  `config.json`; until there is one, the report skill asks before uploading. `save-link <name> <url>` keeps each report's
  link in `config.json`, and `render` prints it, so the next report updates the same artifact.
- `--image` saves one PNG per puzzle type, taken by a Chromium browser already on the computer
  (`snapshot.py`, headless, with a throwaway profile).
- The app's seven weekday colors are too close to tell apart in one chart (validated for color
  blindness), so weekdays get one named panel each and are never told apart by color alone.
- Every chart has a table; charts have hover values.
- The findings are also written into the page as plain text, for file previews that don't run scripts
  (the Claude app's, for one). The page's script replaces them with the charts.
- Every dashboard shows "Data through YYYY-MM-DD".

## 11. Testing

`unittest` only. Ported calculators keep the app's test cases and expected values. Fixtures cover
archive, games/state, v6 solved and v6 stub. No test touches the network. A sync test
replays fixtures through a fake transport. `cli.py doctor` is the live smoke test.

## 12. Decisions

| # | Decision |
|---|---|
| D1 | Endpoints and fallbacks as in the app. |
| D2 | The dashboard is one HTML file, shown as a private artifact once the user agrees, otherwise as an image. |
| D3 | Cookie: env → Keychain → `~/.gridiq/cookie.txt`, stored by the user with `store-cookie`. |
| D4 | No puzzle bodies (archive byline covers constructors). |
| D5 | Baselines are all-time means under the filter, as in the app; `--range` narrows. |
| D6 | Mini via `--type mini` in the same analyses. |
| D7 | Weekday stored as Apple 1=Sun…7=Sat, displayed Mon–Sun, as in the app. |
| D8 | Python 3.9+ (macOS system Python). |
