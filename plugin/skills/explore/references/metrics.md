# Metrics

Each one works as in the GridIQ app. Unless noted: one puzzle type at a time, clean solves only, hidden solves left out. `analyze` computes all of these.

| Metric | Definition |
|---|---|
| **Clean** | No checks, reveals or autocheck |
| **Day average** | Mean time for one weekday, over all time |
| **Percentile** | Share of your solves on that weekday strictly slower than this one, this one included in the count. Top 5% ≥ 95%, Top 10% ≥ 90%, Top 25% ≥ 75%, Above Average ≥ 50%, Below Average ≥ 25%, else Bottom 25% |
| **PR** | Fastest time for a weekday. Equaling it counts, and the newer puzzle holds it |
| **Near miss** | Within 5% of the PR without beating it |
| **Streak** | Consecutive puzzle dates solved, by the puzzle's date. Current if it reaches today or yesterday. Hidden solves count |
| **Clean streak** | The same, over clean solves only |
| **Milestones** | 7, 30, 50, 100 and 200 days; every 365; every 100 past 365 |
| **8-week change** | Weekday average over the last 56 days against all time. Reported from 10%, with at least 9 solves ever and 4 recent |
| **Consistency** | (1 − standard deviation ÷ mean) × 100, from 0 to 100 |
| **Constructor rating** | Mean of (time ÷ your average for that weekday) over their puzzles, as % faster or slower than usual. From 2 solves |
| **Rolling average** | Per weekday: mean of its last 52 solves |
| **Solve rate** | Puzzle dates solved (clean, unless assisted solves are included) ÷ dates since the first of those solves, or since the range's start |
| **Complete week** | Monday to Sunday, all seven solved. The fastest one never counts the week in progress |

Two are this plugin's own:

- **Year over year**: each weekday's average over the last 364 days against the 364 before, then the mean of those changes. Solving more Mondays can't look like progress. A weekday needs 4 solves in both periods.
- **Constructor list minimum**: 5 solves when at least 10 constructors have that many, otherwise 2. `--min-solves` changes it.
