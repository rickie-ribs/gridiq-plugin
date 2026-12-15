---
name: explore
description: Answer ad hoc questions about the user's own NYT Crossword history with read-only SQL over their GridIQ database. Use for questions like "how fast am I on Saturdays", "how many Minis have I solved", "my fastest Thursday this year", "did I get slower in the summer", "have I solved anything by Robyn Weintraub", "do rebus puzzles slow me down", "what time of day am I fastest", or "what's interesting in my solve data".
---

# Explore crossword history

The tool is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cli.py"`, called `cli.py` below. Everything here only reads.

## 1. Use a scripted analysis when one answers the question

Its numbers are tested, and match the GridIQ app wherever the app has them, so don't recompute them in SQL.

| Question | Command |
|---|---|
| How did I do today, or on a date? | `cli.py analyze report-card [--date YYYY-MM-DD]` |
| How is my week? | `cli.py analyze weekly [--date YYYY-MM-DD]` |
| PRs, streaks, milestones | `cli.py analyze records` |
| Am I getting faster? Averages, consistency, solve rate | `cli.py analyze trends [--range all\|12m\|2025]` |
| Who is hard or easy for me? | `cli.py analyze constructors` |
| One constructor | `cli.py analyze constructors --name "Robyn Weintraub"` |
| How do my times spread out on each weekday? Box plots, outliers | `cli.py analyze distributions [--range …]` |
| What time of day am I fastest? Do rebuses slow me down? Have I improved since I started? Interesting habits | `cli.py analyze patterns [--range …]` |

Add `--type daily` or `--type mini` when the question is about one. The default counts clean solves only, as the app does; `--include-assisted` counts all. `--json` gives the full tables.

## 2. Otherwise write SQL

Read `references/schema.md` first. `references/metrics.md` defines every app metric, and `references/example-queries.md` has patterns to adapt.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cli.py" query "SELECT …"
```

- One `SELECT` (or `WITH … SELECT`) per call. Writes are refused.
- Query `v_solves`, and always decide these three filters: `puzzle_type`, `is_clean = 1`, `is_excluded = 0`. Never mix Daily and Mini times in one average.
- Compare days of the week with themselves. An average across mixed days mostly measures which days were solved, so use time ÷ that weekday's average instead.
- **For habits (hour of day, late solves, anything that shifts over the years), compare with the solver's pace at the time**, not their all-time average. People get faster, so an all-time average makes whatever they did recently look good. `example-queries.md` has the pattern.
- **Check the median beside the average.** A few very slow solves can hide a difference, or make one. If the two disagree, say so.
- Aggregate in SQL; don't print hundreds of rows to read them. `query` shows 200 rows unless `--limit` is higher, and says when there are more.

## 3. Answer

- Lead with the answer in one sentence, then the few numbers behind it.
- Say how many solves it rests on and which ones: "across 149 clean Saturdays". Under 10, say it's a small sample. In a chart, fade or label groups under 20: the most dramatic bars are often the emptiest.
- Times as `M:SS`, or `H:MM:SS` from an hour up. Never raw seconds.
- What they typed in each square is stored, so rebus questions can be answered: see `schema.md`.
- If the data can't answer it (clues, unfinished puzzles, other people's times), say so.
- If it says there's no data, offer `/gridiq:setup`. If the newest solve is older than the question needs, offer `/gridiq:sync`.

To leave a solve out of every statistic (the timer ran overnight), and only when the user asks: `cli.py hide YYYY-MM-DD --type daily`. `--undo` brings it back.
