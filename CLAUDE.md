# GridIQ Plugin — Agent Instructions

## Project Overview

A Claude plugin that brings the methods of [GridIQ](https://apps.apple.com/us/app/gridiq/id6759573464),
an iOS app, to Claude: it downloads a solver's NYT Crossword history (Daily + Mini)
into a local SQLite database, runs the app's stats as deterministic Python, renders dashboards, and lets
Claude answer ad hoc questions with read-only SQL.

**GridIQ ("the app") is the reference** for methods, thresholds, labels and colors. The maintainer's
`CLAUDE.local.md`, which git ignores, says where to check them.

`SPEC.md` describes this plugin; where it disagrees with the app, fix the spec.

---

## Layout

```
.claude-plugin/marketplace.json   → marketplace "gridiq-plugin", lists ./plugin
plugin/                           → the plugin; the only folder that installs
  .claude-plugin/plugin.json
  skills/                         → setup, sync, report, explore (SKILL.md each)
  scripts/cli.py                  → single entry point: python3 cli.py <command> [flags]
  scripts/gridiq/                 → importable package
    config.py                     → paths ($GRIDIQ_HOME, default ~/.gridiq), cookie lookup
    nyt.py                        → ALL network calls
    store.py                      → SQLite schema, migrations, upserts
    sync.py                       → backfill, incremental, repair
    metrics.py                    → pure functions ported from the app's calculators
    analyses/                     → one module per scripted analysis
  scripts/dashboard/              → template.html + render.py, snapshot.py (PNG via an installed browser), fonts/ (the app's, embedded in every page)
tests/                            → unittest; fixtures/ holds scrubbed recorded responses
```

User data lives in `~/.gridiq/` (or `$GRIDIQ_HOME`): `gridiq.db`, `config.json`,
`dashboards/`. Never inside the plugin directory, which is replaced on update.

## Commands

- `python3 -m unittest discover -s tests -t .` — run all tests (from the repo root)
- `python3 plugin/scripts/cli.py <command>` — run the CLI from the repo
- `analyze <name>`, `render <name>`, `query "<SELECT>"`, `hide <date>`, `sync`, `doctor`, `store-cookie`, `save-link <name> <url>`, `publishing on|off` — the CLI's commands
- `claude plugin validate ./plugin` and `claude plugin validate .` — check manifests
- `claude --plugin-dir ./plugin` — load the plugin locally; `claude --plugin-dir ./plugin plugin details gridiq` lists what loaded

---

## Key Conventions

- **Zero dependencies.** Python 3.9+ standard library only (`sqlite3`, `urllib`, `json`,
  `unittest`, `subprocess` for `security`). No pip installs, no vendored packages. 3.9 is the
  macOS system Python: use `from __future__ import annotations`, no `match`, no `X | Y` at runtime,
  no `tomllib`, no `datetime.UTC`.
- **Paths in skills** always go through `${CLAUDE_PLUGIN_ROOT}`, quoted:
  `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cli.py" …`. Never hard-code an install path.
- **All network calls live in `nyt.py`.** Nothing else imports `urllib`. The transport is injectable
  so tests replay fixtures. Fail loudly when a response's shape changes, and keep raw JSON.
- **NYT endpoints follow the app's.** Fallback order and the fallback-eligible errors match it. When NYT changes an
  endpoint, check the app
  first; it has probably already adapted.
- **All math lives in `metrics.py` as pure functions:** no I/O, no clock reads (pass `as_of`),
  no database. Analyses load rows, call metrics, and shape the output envelope.
- **Port, don't reinvent.** Each metric matches the app's calculator: thresholds, tie-breaks, minimum counts, rounding, labels.
- **Deterministic output.** The same DB and arguments give byte-identical JSON (apart from
  `generated_at`). Summary bullets come from code, never from Claude.
- **Filter propagation.** Every analysis takes puzzle type + clean-only and passes them down;
  never assume a type or clean state. Excluded solves never reach calculators; streaks still
  count them.
- **Day encoding.** Apple weekday integers (1=Sun … 7=Sat), as in the app. Display Mon–Sun
  using `DAY_ORDER = [2, 3, 4, 5, 6, 7, 1]`.
- **Solve time units.** Int seconds everywhere. Format with `format_solve_time` (`M:SS`) and
  `format_solve_time_long` (`H:MM:SS`).
- **Weekdays are never told apart by color alone.** The app's weekday colors are too close for one
  chart: use a named panel or label per day.
- **Dashboards load nothing from the network** and insert bylines only through `esc()`.
- **Dashboards use the app's tokens.** Never hardcode a color, font or spacing outside the token
  block at the top of `template.html`. Dark mode required. 4-point spacing grid.

## Cookie Rules

- Resolution order: `NYT_S` env var → macOS Keychain (service `gridiq`, account `nyt-s`)
  → `~/.gridiq/cookie.txt`.
- Be specific and helpful in guiding the user through how to get and then save their cookie. Save it for them if you must.
- `cli.py store-cookie` is the way to save it: a hidden prompt in the user's own terminal, stored in
  the Keychain, then checked with NYT.
- Cookie headers go only to `www.nytimes.com`. `nyt.py` checks the host before every request.
- No cookie stored → exit code 3 and a pointer to setup. Expired or invalid → exit code 3 and exactly: *"Your NYT cookie has expired or is
  invalid. Refresh it and run /gridiq:sync again."*
- Never commit a database, a cookie, raw NYT responses or a user id. Fixtures are scrubbed.

---

## Testing

`unittest` only, in `tests/`, never touching the network.

- **What is tested:** everything in `metrics.py` and `analyses/`, response parsing in `nyt.py`,
  sync windowing/resume/stop rules via a fake transport, store migrations, `cli.py query`'s
  write rejection.
- **Port the app's tests.** For each ported calculator, carry over the app's test cases with the
  same inputs and expected values, then add plugin-specific ones.
- **When changing any file that has tests, update the tests to match.** A new pure function gets
  a happy-path test and at least one edge case.
- **Network guard:** `tests/_path.py` replaces the real transport with one that fails. Use `FakeNYT`
  and `client_for` from `tests/helpers.py` for anything that fetches.
- **Conventions:** build solves with the `make_solve(...)` helper in `tests/helpers.py`, never
  raw dicts in test bodies; fixed dates via `d(2026, 6, 30)`, never `date.today()` in assertions;
  `assertAlmostEqual(..., places=3)` for floats; names follow
  `test_<subject>_<condition>_<expected_outcome>`.

---

## Working Rules

- Finish a piece of work with a summary: what was built, how it was verified, and decisions made
  without asking. Commit with a clear message.
- Keep skills thin: they orchestrate and explain; scripts compute.

## Documentation Maintenance

At the end of every session with a meaningful change, check whether these need updating and
edit only the affected sections:

| Document | Update when… |
|---|---|
| `CLAUDE.md` | A module, command, convention or file location changes |
| `SPEC.md` | An endpoint, table, metric, analysis or decision changes |
| `plugin/skills/explore/references/*.md` | The schema or a metric definition changes |
| `tests/` | Any pure function is added, changed or removed |

Keep all documents in present tense and describe the system as it is, without change history.
