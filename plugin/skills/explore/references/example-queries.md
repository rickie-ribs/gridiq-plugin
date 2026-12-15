# Example queries

Every one runs as is. Adapt the type, dates and filters.

**How fast am I on Saturdays?**
```sql
SELECT count(*) n, mmss(avg(seconds)) average, mmss(median(seconds)) median, mmss(min(seconds)) best
FROM v_solves WHERE puzzle_type = 'daily' AND is_clean = 1 AND is_excluded = 0 AND weekday = 7
```

**Average and median by weekday, per year**
```sql
SELECT substr(print_date, 1, 4) year, day_name(weekday) day, count(*) n, mmss(avg(seconds)) average, mmss(median(seconds)) median
FROM v_solves WHERE puzzle_type = 'daily' AND is_clean = 1 AND is_excluded = 0
GROUP BY year, weekday ORDER BY year, (weekday + 5) % 7
```

**My five fastest Thursdays this year**
```sql
SELECT print_date, mmss(seconds) time, byline
FROM v_solves WHERE puzzle_type = 'daily' AND is_clean = 1 AND is_excluded = 0 AND weekday = 5
  AND print_date >= strftime('%Y-01-01', 'now', 'localtime')
ORDER BY seconds LIMIT 5
```

**Which months was I fastest, allowing for the mix of days?** (below 1 = faster than usual)
```sql
WITH s AS (SELECT * FROM v_solves WHERE puzzle_type = 'daily' AND is_clean = 1 AND is_excluded = 0),
     usual AS (SELECT weekday, avg(seconds) a FROM s GROUP BY weekday)
SELECT substr(print_date, 1, 7) month, count(*) n, avg(seconds / a) vs_usual
FROM s JOIN usual USING (weekday) GROUP BY month HAVING n >= 10 ORDER BY vs_usual LIMIT 10
```

**Which puzzles haven't I finished this year?**
```sql
SELECT p.print_date, day_name(p.weekday) day, p.byline
FROM puzzles p LEFT JOIN solves s USING (puzzle_id)
WHERE p.puzzle_type = 'daily' AND s.puzzle_id IS NULL
  AND p.print_date BETWEEN strftime('%Y-01-01', 'now', 'localtime') AND date('now', 'localtime')
ORDER BY p.print_date DESC
```

**What have I solved by one person?**
```sql
SELECT v.print_date, day_name(v.weekday) day, mmss(v.seconds) time, v.is_clean, v.byline
FROM v_solves v JOIN puzzle_constructors c USING (puzzle_id)
WHERE v.puzzle_type = 'daily' AND c.name_key = lower('Robyn Weintraub') ORDER BY v.print_date DESC
```

**Solo constructors or pairs: who is harder?**
```sql
WITH s AS (SELECT * FROM v_solves WHERE puzzle_type = 'daily' AND is_clean = 1 AND is_excluded = 0),
     usual AS (SELECT weekday, avg(seconds) a FROM s GROUP BY weekday),
     people AS (SELECT puzzle_id, count(*) k FROM puzzle_constructors GROUP BY puzzle_id)
SELECT CASE WHEN k = 1 THEN 'solo' ELSE 'team' END byline, count(*) n, avg(seconds / a) vs_usual
FROM s JOIN usual USING (weekday) JOIN people USING (puzzle_id) GROUP BY k > 1
```

**How often do I need help, by weekday?**
```sql
SELECT day_name(weekday) day, count(*) n, round(100.0 * avg(is_clean = 0), 1) pct_with_help
FROM v_solves WHERE puzzle_type = 'daily' AND is_excluded = 0
GROUP BY weekday ORDER BY (weekday + 5) % 7
```

**Does a fast Mini go with a fast Daily?** (the Daily against usual, by that day's Mini)
```sql
WITH s AS (SELECT * FROM v_solves WHERE is_clean = 1 AND is_excluded = 0),
     usual AS (SELECT puzzle_type, weekday, avg(seconds) a FROM s GROUP BY puzzle_type, weekday),
     r AS (SELECT puzzle_type, print_date, seconds / a ratio FROM s JOIN usual USING (puzzle_type, weekday))
SELECT CASE WHEN mini.ratio < 1 THEN 'fast Mini' ELSE 'slow Mini' END mini, count(*) n, avg(daily.ratio) daily_vs_usual
FROM r daily JOIN r mini USING (print_date)
WHERE daily.puzzle_type = 'daily' AND mini.puzzle_type = 'mini' GROUP BY mini.ratio < 1
```

**Slowest solves, to spot a timer left running**
```sql
SELECT print_date, day_name(weekday) day, mmss(seconds) time, is_clean, byline
FROM v_solves WHERE puzzle_type = 'daily' AND is_excluded = 0 ORDER BY seconds DESC LIMIT 5
```

**When in the day am I fastest?** (the hour each was finished; against the solver's pace at the time, the mean of about 25
solves of that weekday done around then, so getting faster over the years doesn't count as a good hour)
```sql
WITH s AS (SELECT *, avg(seconds) OVER (PARTITION BY weekday ORDER BY solved_at ROWS BETWEEN 12 PRECEDING AND 12 FOLLOWING) pace
           FROM v_solves WHERE puzzle_type = 'daily' AND is_clean = 1 AND is_excluded = 0 AND solved_at IS NOT NULL)
SELECT CAST(strftime('%H', solved_at) AS INTEGER) hour, count(*) n,
       round(100 * (avg(seconds / pace) - 1), 1) avg_pct_slower, round(100 * (median(seconds / pace) - 1), 1) median_pct_slower
FROM s GROUP BY hour ORDER BY hour
```

**Do rebus puzzles slow me down?** (a square with more than one letter; see `schema.md` for what this misses)
```sql
WITH grids AS (SELECT s.puzzle_id, max(length(c.value) > 1) rebus
               FROM solves s, json_each(s.raw_json, '$.game_data.cells') c GROUP BY s.puzzle_id)
SELECT day_name(weekday) day, CASE rebus WHEN 1 THEN 'rebus' ELSE 'no rebus' END kind, count(*) n,
       mmss(avg(seconds)) average, mmss(median(seconds)) median
FROM v_solves JOIN grids USING (puzzle_id)
WHERE puzzle_type = 'daily' AND is_clean = 1 AND is_excluded = 0
GROUP BY weekday, rebus ORDER BY (weekday + 5) % 7, rebus
```

**How many did I solve on the day, and how many late?** (a puzzle comes out the evening before)
```sql
SELECT CASE WHEN date(solved_at) <= print_date THEN 'on time' WHEN julianday(date(solved_at)) - julianday(print_date) <= 7 THEN 'within a week' ELSE 'later' END done,
       count(*) n
FROM v_solves WHERE puzzle_type = 'daily' GROUP BY done ORDER BY n DESC
```
