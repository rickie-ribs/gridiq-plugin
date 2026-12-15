"""Pure functions ported from the GridIQ app's calculators. No I/O, no clock reads.

Functions the app doesn't have say "plugin addition".
"""
from __future__ import annotations

import string
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache
from statistics import median
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# MARK: - Day encoding

#: Apple weekday integers in Mon–Sun display order (`CrosswordWeek.dayOrder`).
DAY_ORDER = [2, 3, 4, 5, 6, 7, 1]
DAY_NAMES = {1: "Sunday", 2: "Monday", 3: "Tuesday", 4: "Wednesday", 5: "Thursday", 6: "Friday", 7: "Saturday"}
DAY_SHORT = {1: "Sun", 2: "Mon", 3: "Tue", 4: "Wed", 5: "Thu", 6: "Fri", 7: "Sat"}


def apple_weekday(day: date) -> int:
    """Apple Calendar weekday: 1=Sun, 2=Mon … 7=Sat."""
    return day.isoweekday() % 7 + 1


# MARK: - Bylines

_SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}


def name_key(name: str) -> str:
    """Identity of a constructor name: case doesn't matter."""
    return name.lower()


def _is_suffix(word: str) -> bool:
    return word.lower().strip(string.punctuation) in _SUFFIXES


def _shared_surname(name: Optional[str]) -> Optional[str]:
    """The surname single-word names borrow; None for groups ("the … Class") and single words."""
    if not name or name.lower().startswith("the "):
        return None
    words = [w for w in name.split(" ") if w and not _is_suffix(w)]
    if len(words) <= 1:
        return None
    return words[-1].strip(",")


def _replace_ci(text: str, old: str, new: str) -> str:
    lowered, target = text.lower(), old.lower()
    out, i = [], 0
    while True:
        j = lowered.find(target, i)
        if j < 0:
            out.append(text[i:])
            return "".join(out)
        out.append(text[i:j])
        out.append(new)
        i = j + len(old)


def constructors_from_byline(byline: Optional[str]) -> List[str]:
    """The people credited in a byline.

    "A, B, and C" → three names; "Byron and Harrison Walden" → "Byron Walden", "Harrison Walden";
    suffixes stay with their name ("Lee Park, Jr."); duplicates (by case-insensitive key) dropped.
    """
    if byline is None:
        return []
    text = " ".join(byline.split())
    if not text:
        return []
    padded = _replace_ci(text, " and ", ",")
    padded = _replace_ci(padded, ",and ", ",")
    padded = padded.replace(" & ", ",")
    if "," not in padded:
        return [text]

    names: List[str] = []
    for part in padded.split(","):
        name = part.strip(" ")
        if not name:
            continue
        if _is_suffix(name) and names:
            names.append(f"{names.pop()}, {name}")
        else:
            names.append(name)

    if len(names) > 1:
        surname = _shared_surname(names[-1])
        if surname:
            names = [n if " " in n else f"{n} {surname}" for n in names]

    seen = set()
    unique = []
    for n in names:
        key = name_key(n)
        if key not in seen:
            seen.add(key)
            unique.append(n)
    return unique


# MARK: - Solve


@dataclass(frozen=True)
class Solve:
    """A completed solve, as the calculators see it."""

    day: date
    seconds: int
    is_clean: bool = True
    byline: Optional[str] = None
    puzzle_type: str = "daily"
    is_excluded: bool = False
    puzzle_id: Optional[int] = None
    solved_at: Optional[datetime] = None  # when it was first finished, local time
    has_rebus: Optional[bool] = None  # None: the grid isn't stored, or wasn't loaded

    @property
    def weekday(self) -> int:
        return apple_weekday(self.day)


def _by_weekday(solves: Iterable[Solve]) -> Dict[int, List[Solve]]:
    grouped: Dict[int, List[Solve]] = {}
    for s in solves:
        grouped.setdefault(s.weekday, []).append(s)
    return grouped


# MARK: - Formatting


def format_solve_time(seconds: float) -> str:
    """`formattedSolveTime`: M:SS (minutes keep counting past 60)."""
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def format_solve_time_long(seconds: float) -> str:
    """`formattedSolveTimeLong`: H:MM:SS from an hour up, else M:SS."""
    seconds = int(seconds)
    if seconds >= 3600:
        return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    return format_solve_time(seconds)


# MARK: - Averages

MINIMUM_CONSTRUCTOR_SOLVES = 2


def average(solves: Sequence[Solve]) -> Optional[float]:
    return sum(s.seconds for s in solves) / len(solves) if solves else None


def average_by_weekday(solves: Iterable[Solve]) -> Dict[int, float]:
    return {day: sum(s.seconds for s in group) / len(group) for day, group in _by_weekday(solves).items()}


def improvement_percentage(current: float, previous: float) -> float:
    """Positive = faster than before."""
    return (previous - current) / previous * 100 if previous > 0 else 0.0


def constructor_difficulty_multiplier(solves: Iterable[Solve], day_averages: Dict[int, float]) -> Optional[float]:
    """Mean of (time ÷ weekday average); solves without a positive average are skipped."""
    ratios = [s.seconds / day_averages[s.weekday] for s in solves if day_averages.get(s.weekday, 0) > 0]
    return sum(ratios) / len(ratios) if ratios else None


# MARK: - Percentiles


def percentile(seconds: int, solves: Sequence[Solve]) -> float:
    """Share of `solves` strictly slower than `seconds`."""
    return sum(1 for s in solves if s.seconds > seconds) / len(solves) if solves else 0.0


def percentile_by_weekday(solve: Solve, solves: Iterable[Solve]) -> float:
    return percentile(solve.seconds, [s for s in solves if s.weekday == solve.weekday])


def percentile_label(value: float) -> str:
    for floor, label in ((0.95, "Top 5%"), (0.90, "Top 10%"), (0.75, "Top 25%"),
                         (0.50, "Above Average"), (0.25, "Below Average")):
        if value >= floor:
            return label
    return "Bottom 25%"


def performance_level(value: float) -> str:
    """`AppColors.performanceColor(percentile:)` as a token name."""
    for floor, name in ((0.90, "great"), (0.75, "good"), (0.50, "average"), (0.25, "belowAverage")):
        if value >= floor:
            return name
    return "poor"


def _quartile(ordered: Sequence[int], fraction: float) -> int:
    index = fraction * (len(ordered) - 1)
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    weight = index - lower
    return int(ordered[lower] * (1 - weight) + ordered[upper] * weight)


def day_distribution(weekday: int, solves: Iterable[Solve]) -> Optional[Dict[str, int]]:
    """Box-plot stats (Excel PERCENTILE.INC); None below 4 solves."""
    times = sorted(s.seconds for s in solves if s.weekday == weekday)
    if len(times) < 4:
        return None
    return {"min": times[0], "q1": _quartile(times, 0.25), "median": _quartile(times, 0.5),
            "q3": _quartile(times, 0.75), "max": times[-1], "n": len(times)}


def box_plot(solves: Sequence[Solve]) -> Optional[Dict[str, Any]]:
    """`day_distribution`'s quartiles for any solves, plus the mean, whiskers and outliers (plugin addition).

    An outlier is more than 1.5 box lengths beyond the box; `low` and `high`, the whiskers, are the
    fastest and slowest solves that aren't one. None below 4 solves.
    """
    ordered = sorted(solves, key=lambda s: (s.seconds, s.day))
    if len(ordered) < 4:
        return None
    times = [s.seconds for s in ordered]
    q1, q3 = _quartile(times, 0.25), _quartile(times, 0.75)
    reach = 1.5 * (q3 - q1)
    inside = [t for t in times if q1 - reach <= t <= q3 + reach]
    return {"n": len(times), "min": times[0], "q1": q1, "median": _quartile(times, 0.5), "q3": q3, "max": times[-1],
            "average": average(ordered), "low": inside[0], "high": inside[-1],
            "outliers": [s for s in ordered if not q1 - reach <= s.seconds <= q3 + reach]}


# MARK: - PRs


def prs_by_weekday(solves: Iterable[Solve]) -> Dict[int, Solve]:
    """Fastest solve per weekday; ties go to the newer puzzle."""
    best: Dict[int, Solve] = {}
    for s in solves:
        held = best.get(s.weekday)
        if held is None or s.seconds < held.seconds or (s.seconds == held.seconds and s.day > held.day):
            best[s.weekday] = s
    return best


def overall_pr(solves: Sequence[Solve]) -> Optional[Solve]:
    return min(solves, key=lambda s: s.seconds) if solves else None


def _previous_pr(solve: Solve, solves: Iterable[Solve]) -> Optional[int]:
    return min((s.seconds for s in solves if s.weekday == solve.weekday and s.day != solve.day), default=None)


def check_pr(solve: Solve, solves: Iterable[Solve]) -> Dict[str, Any]:
    """`checkIfPR`: compared with every other date, so a tie counts and the first solve is a PR."""
    previous = _previous_pr(solve, solves)
    is_pr = previous is None or solve.seconds <= previous
    return {"is_pr": is_pr, "previous": previous,
            "improvement": previous - solve.seconds if is_pr and previous is not None else None}


def near_miss(solve: Solve, solves: Iterable[Solve], threshold: float = 0.05) -> Optional[int]:
    """The PR this solve came within `threshold` of without beating, else None."""
    previous = _previous_pr(solve, solves)
    if not previous:
        return None
    return previous if 0 < (solve.seconds - previous) / previous <= threshold else None


def pr_progression(solves: Iterable[Solve]) -> Dict[int, List[Dict[str, Any]]]:
    """Chronological PR history per weekday; only strict improvements count."""
    result: Dict[int, List[Dict[str, Any]]] = {}
    for weekday, group in _by_weekday(solves).items():
        steps: List[Dict[str, Any]] = []
        best: Optional[int] = None
        for s in sorted(group, key=lambda s: s.day):
            if best is None or s.seconds < best:
                steps.append({"number": len(steps) + 1, "day": s.day, "seconds": s.seconds,
                              "improvement": None if best is None else best - s.seconds,
                              "improvement_pct": None if best is None else (best - s.seconds) / best})
                best = s.seconds
        result[weekday] = steps
    return result


# MARK: - Streaks


def milestone_tier(length: int) -> Optional[str]:
    """7/30/50 early; 100, 200, then every 100 after a year century; every 365 year."""
    if length <= 0:
        return None
    if length % 365 == 0:
        return "year"
    if length in (7, 30, 50):
        return "early"
    if length in (100, 200) or (length > 365 and length % 100 == 0):
        return "century"
    return None


def milestone_label(length: int) -> str:
    if length >= 365 and length % 365 == 0:
        years = length // 365
        return "1 year" if years == 1 else f"{years} years"
    return "1 day" if length == 1 else f"{length} days"


def next_milestone(length: int) -> int:
    n = length + 1
    while milestone_tier(n) is None:
        n += 1
    return n


def streak(solves: Iterable[Solve], as_of: date) -> Dict[str, Any]:
    """Streaks of consecutive puzzle dates as they stood on `as_of` (later solves ignored).

    Current = the run ending on `as_of` or the day before. The latest run wins ties for longest.
    """
    days = sorted({s.day for s in solves if s.day <= as_of})
    runs: List[List[date]] = []
    for day in days:
        if runs and (day - runs[-1][1]).days == 1:
            runs[-1][1] = day
        else:
            runs.append([day, day])
    if not runs:
        return {"current": 0, "longest": 0, "current_start": None, "longest_start": None, "longest_end": None,
                "solved_as_of": False, "is_longest_ever": False, "milestone": None}

    def length(run: List[date]) -> int:
        return (run[1] - run[0]).days + 1

    longest = max(reversed(runs), key=length)
    last = runs[-1]
    current = length(last) if (as_of - last[1]).days <= 1 else 0
    solved = last[1] == as_of
    return {"current": current, "longest": length(longest), "current_start": last[0] if current else None,
            "longest_start": longest[0], "longest_end": longest[1], "solved_as_of": solved,
            "is_longest_ever": current > 1 and current >= length(longest),
            "milestone": milestone_tier(current) if solved else None}


def weekday_run(solve: Solve, solves: Iterable[Solve]) -> int:
    """Consecutive weeks with this weekday solved, ending at `solve` (insight 2)."""
    days = {s.day for s in solves if s.weekday == solve.weekday}
    count, day = 0, solve.day
    while day in days:
        count += 1
        day -= timedelta(days=7)
    return count


# MARK: - Trends


def rolling_average(solves: Iterable[Solve], window_days: int = 30) -> List[Tuple[date, float]]:
    """Mean of solves dated from `window_days` before each solve through that solve."""
    ordered = sorted(solves, key=lambda s: s.day)
    points, start, total = [], 0, 0
    for i, s in enumerate(ordered):
        total += s.seconds
        while ordered[start].day < s.day - timedelta(days=window_days):
            total -= ordered[start].seconds
            start += 1
        points.append((s.day, total / (i - start + 1)))
    return points


def rolling_average_by_weekday(solves: Iterable[Solve], window: int = 52) -> Dict[int, List[Tuple[date, float]]]:
    """Mean of the last `window` solves of the same weekday, at each solve."""
    result = {}
    for weekday, group in _by_weekday(solves).items():
        ordered = sorted(group, key=lambda s: s.day)
        points, total = [], 0
        for i, s in enumerate(ordered):
            total += s.seconds
            if i >= window:
                total -= ordered[i - window].seconds
            points.append((s.day, total / min(i + 1, window)))
        result[weekday] = points
    return result


def consistency_score(solves: Sequence[Solve]) -> Optional[float]:
    """(1 − population std ÷ mean) × 100, clamped to 0–100; None below 2 solves."""
    if len(solves) < 2:
        return None
    mean = average(solves) or 0
    if mean <= 0:
        return None
    variance = sum((s.seconds - mean) ** 2 for s in solves) / len(solves)
    return max(0.0, min(100.0, (1 - variance ** 0.5 / mean) * 100))


def consistency_by_weekday(solves: Iterable[Solve]) -> Dict[int, float]:
    scores = {day: consistency_score(group) for day, group in _by_weekday(solves).items()}
    return {day: score for day, score in scores.items() if score is not None}


def monthly_averages(solves: Iterable[Solve]) -> List[Dict[str, Any]]:
    """Mean time and solve count per calendar month, oldest first (plugin addition)."""
    months: Dict[str, List[Solve]] = {}
    for s in solves:
        months.setdefault(s.day.strftime("%Y-%m"), []).append(s)
    return [{"month": m, "average": average(group), "n": len(group)} for m, group in sorted(months.items())]


def year_over_year(solves: Sequence[Solve], as_of: date, minimum: int = 4) -> Optional[Dict[str, Any]]:
    """Last 364 days vs the 364 before (plugin addition).

    Compares weekday averages, then averages the weekday changes, so a different mix of days
    can't look like progress. Only weekdays with ≥ `minimum` solves in both periods count.
    """
    cut, start = as_of - timedelta(days=364), as_of - timedelta(days=728)
    recent = _by_weekday(s for s in solves if cut < s.day <= as_of)
    before = _by_weekday(s for s in solves if start < s.day <= cut)
    days = {}
    for weekday in DAY_ORDER:
        a, b = recent.get(weekday, []), before.get(weekday, [])
        if len(a) >= minimum and len(b) >= minimum:
            now, then = average(a), average(b)
            days[weekday] = {"recent": now, "previous": then, "improvement_pct": improvement_percentage(now, then),
                             "n_recent": len(a), "n_previous": len(b)}
    if not days:
        return None
    return {"improvement_pct": sum(d["improvement_pct"] for d in days.values()) / len(days), "by_weekday": days}


def pace_ratios(solves: Iterable[Solve], reach: int = 12, minimum: int = 5) -> List[Tuple[Solve, float]]:
    """Each solve ÷ the solver's pace at the time (plugin addition).

    The pace is the mean of up to `reach` solves either side of it, and itself, on the same weekday in
    the order they were finished. Unlike an all-time average, it doesn't make recent solves look fast
    just because the solver has improved. Left out: solves without a finish time, or with fewer than
    `minimum` in their window.
    """
    result = []
    for _, group in sorted(_by_weekday(s for s in solves if s.solved_at).items()):
        group.sort(key=lambda s: (s.solved_at, s.day))
        for i, solve in enumerate(group):
            window = group[max(0, i - reach):i + reach + 1]
            if len(window) >= minimum:
                result.append((solve, solve.seconds / average(window)))
    return result


def pace_by_hour(ratios: Iterable[Tuple[Solve, float]]) -> List[Dict[str, Any]]:
    """Solves and pace for each hour of the day they were finished in (plugin addition). Differences are
    shares of the pace at the time: 0.15 = 15% slower."""
    hours: Dict[int, List[float]] = {}
    for solve, ratio in ratios:
        hours.setdefault(solve.solved_at.hour, []).append(ratio)
    return [{"hour": h, "n": len(values), "average": sum(values) / len(values) - 1, "median": median(values) - 1}
            for h, values in sorted(hours.items())]


def then_and_now(solves: Iterable[Solve], minimum: int = 10, days: int = 5) -> Optional[Dict[str, Any]]:
    """Median per weekday in the latest calendar year against the earliest (plugin addition).

    A year counts with ≥ `minimum` solves on ≥ `days` weekdays. Only weekdays with enough in both are compared.
    """
    years: Dict[int, List[Solve]] = {}
    for s in solves:
        years.setdefault(s.day.year, []).append(s)
    full = {}
    for year, group in years.items():
        enough = {d: g for d, g in _by_weekday(group).items() if len(g) >= minimum}
        if len(enough) >= days:
            full[year] = enough
    if len(full) < 2:
        return None
    then, now = min(full), max(full)
    return {"then": then, "now": now, "by_weekday": [
        {"weekday": d, "then": int(median([s.seconds for s in full[then][d]])), "n_then": len(full[then][d]),
         "now": int(median([s.seconds for s in full[now][d]])), "n_now": len(full[now][d])}
        for d in DAY_ORDER if d in full[then] and d in full[now]]}


def help_by_year(solves: Iterable[Solve]) -> List[Dict[str, int]]:
    """How many solves used checks, reveals or autocheck, by the puzzle's year (plugin addition)."""
    years: Dict[int, List[Solve]] = {}
    for s in solves:
        years.setdefault(s.day.year, []).append(s)
    return [{"year": y, "n": len(group), "helped": sum(1 for s in group if not s.is_clean)}
            for y, group in sorted(years.items())]


# MARK: - Weeks

WEEK_SCOPES = {"full": DAY_ORDER, "weekdays": [2, 3, 4, 5, 6], "weekend": [7, 1]}


def week_start(day: date) -> date:
    """Monday of the week."""
    return day - timedelta(days=day.weekday())


def weekly_report(solves: Sequence[Solve], day: date, today: date) -> Dict[str, Any]:
    """The Monday–Sunday week containing `day`, against the fastest and all complete weeks."""
    start, live = week_start(day), week_start(today)
    weeks: Dict[date, Dict[int, int]] = {}
    for s in solves:
        weeks.setdefault(week_start(s.day), {})[s.weekday] = s.seconds
    this = weeks.get(start, {})
    prs = {weekday: s.seconds for weekday, s in prs_by_weekday(solves).items()}

    scopes = {}
    for name, required in WEEK_SCOPES.items():
        complete = {w: sum(times[d] for d in required) for w, times in weeks.items() if all(d in times for d in required)}
        candidates = {w: total for w, total in complete.items() if w != live}
        fastest = min(candidates, key=lambda w: (candidates[w], w)) if candidates else None
        others = sorted(total for w, total in complete.items() if w != start)
        played = [this[d] for d in required if d in this]
        done = len(played) == len(required)
        scopes[name] = {
            "total": sum(played) if played else None, "complete": done,
            "rank": sum(1 for t in others if t < sum(played)) + 1 if done else None,
            "other_complete_weeks": len(others),
            "fastest_start": fastest, "fastest_total": candidates.get(fastest) if fastest else None,
            "fastest_times": {d: weeks[fastest][d] for d in required} if fastest else {},
        }

    cumulative, running = {}, 0
    last = max((i for i, d in enumerate(DAY_ORDER) if d in this), default=-1)
    for i, d in enumerate(DAY_ORDER):
        running += this.get(d, 0)
        if i <= last:
            cumulative[d] = running
    best = scopes["full"]["fastest_times"]
    return {"start": start, "end": start + timedelta(days=6), "times": this, "completed": len(this),
            "total": sum(this.values()), "cumulative": cumulative,
            "pr_days": [d for d in DAY_ORDER if d in this and this[d] == prs.get(d)],
            "delta_vs_fastest": {d: this[d] - best[d] for d in DAY_ORDER if d in this and d in best},
            "scopes": scopes}


# MARK: - Overview


def solve_rate(solves: Sequence[Solve], start: Optional[date], end: date) -> Optional[Dict[str, Any]]:
    """Days solved ÷ days in the range (all time: since the first solve)."""
    days = {s.day for s in solves}
    if not days:
        return None
    total = max(1, (end - (start or min(days))).days + 1)
    return {"solved": len(days), "total": total, "rate": min(1.0, len(days) / total)}


# MARK: - Constructor ratings


def credits(solve: Solve) -> List[str]:
    return list(_credits_cached(solve.byline))


@lru_cache(maxsize=None)
def _credits_cached(byline: Optional[str]) -> Tuple[str, ...]:
    return tuple(constructors_from_byline(byline))


def credited_to_any(solves: Iterable[Solve], names: Iterable[str]) -> List[Solve]:
    keys = {name_key(n) for n in names}
    return [s for s in solves if keys & {name_key(n) for n in credits(s)}]


def constructor_ratings(solves: Sequence[Solve]) -> List[Dict[str, Any]]:
    """Per constructor: solve count and mean(time ÷ usual) − 1, rated from 2 solves."""
    usual = average_by_weekday(solves)
    grouped: Dict[str, List[Solve]] = {}
    names: Dict[str, Tuple[date, str]] = {}
    for s in solves:
        for name in credits(s):
            key = name_key(name)
            grouped.setdefault(key, []).append(s)
            if key not in names or s.day > names[key][0]:
                names[key] = (s.day, name)
    out = []
    for key, group in grouped.items():
        multiplier = constructor_difficulty_multiplier(group, usual) if len(group) >= MINIMUM_CONSTRUCTOR_SOLVES else None
        out.append({"name": names[key][1], "solves": len(group),
                    "difference": None if multiplier is None else multiplier - 1})
    return out


def sort_ratings(ratings: Iterable[Dict[str, Any]], order: str) -> List[Dict[str, Any]]:
    """Rated constructors: friendliest, toughest or most_solved; ties by count, then name."""
    sign = {"friendliest": 1, "toughest": -1, "most_solved": 0}[order]
    return sorted((r for r in ratings if r["difference"] is not None),
                  key=lambda r: (sign * r["difference"], -r["solves"], r["name"].lower()))


def constructor_report(name: str, solves: Sequence[Solve], unfiltered: Sequence[Solve]) -> Dict[str, Any]:
    """One constructor's page. `solves` follow the clean filter; `unfiltered` give the clean rate."""
    counted = [s for s in solves if not s.is_excluded]
    usual = average_by_weekday(counted)
    listed = sorted(credited_to_any(solves, [name]), key=lambda s: s.day, reverse=True)
    own = [s for s in listed if not s.is_excluded]
    total = [s for s in credited_to_any(unfiltered, [name]) if not s.is_excluded]
    ratings = constructor_ratings(counted)
    mine = next((r for r in ratings if name_key(r["name"]) == name_key(name)), None)
    difference = mine["difference"] if mine else None
    others = [r["difference"] for r in ratings if name_key(r["name"]) != name_key(name) and r["difference"] is not None]
    rank = sum(1 for o in others if o < difference) + 1 if difference is not None and others else None
    best = toughest = None
    by_day: Dict[int, List[float]] = {}
    for s in own:  # newest first, so ties keep the more recent solve
        if usual.get(s.weekday, 0) <= 0:
            continue
        diff = s.seconds / usual[s.weekday] - 1
        by_day.setdefault(s.weekday, []).append(diff)
        if best is None or diff < best[0]:
            best = (diff, s)
        if toughest is None or diff > toughest[0]:
            toughest = (diff, s)

    def highlight(found: Optional[Tuple[float, Solve]]) -> Optional[Dict[str, Any]]:
        if found is None:
            return None
        s, whole = found[1], int(usual[found[1].weekday])  # shown against the average in whole seconds
        return {"solve": s, "difference": (s.seconds - whole) / whole if whole else 0.0, "usual_seconds": whole}

    pr_days = {s.day for s in prs_by_weekday(counted).values()}
    return {
        "name": mine["name"] if mine else name, "solves": len(own), "first_solve": own[-1].day if own else None,
        "clean": sum(1 for s in total if s.is_clean), "total": len(total),
        "difference": difference, "rank": rank, "rated": len(others) + (difference is not None),
        "friendlier_share": sum(1 for o in others if o > difference) / len(others) if rank else None,
        "by_weekday": {d: sum(v) / len(v) for d, v in by_day.items()}, "best": highlight(best), "toughest": highlight(toughest),
        "recent": [{"solve": s, "percentile": percentile_by_weekday(s, counted), "is_pr": s.day in pr_days}
                   for s in listed],
    }


def difference_copy(difference: float) -> str:
    """`ConstructorCopy.difference`: "3% faster", "12% slower" or "Same as usual"."""
    pct = round(abs(difference) * 100)
    if pct == 0:
        return "Same as usual"
    return f"{pct}% {'faster' if difference < 0 else 'slower'}"


def ranking_copy(share: float, rank: int, rated: int) -> str:
    if rank == 1:
        return f"Friendliest of your {rated} rated constructors"
    if share == 0:
        return f"Toughest of your {rated} rated constructors"
    return f"Friendlier than {min(max(int(share * 100 + 0.5), 1), 99)}% of your {rated} rated constructors"


# MARK: - Insights


def insights(solve: Solve, solves: Sequence[Solve]) -> List[str]:
    """Up to three insight lines, in the app's order and with its thresholds."""
    out = []
    name = DAY_NAMES[solve.weekday]
    same_day = [s for s in solves if s.weekday == solve.weekday]

    missed = near_miss(solve, solves)
    if missed is not None:
        out.append(f"So close! Just {format_solve_time(solve.seconds - missed)} off your {name} PR")

    run = weekday_run(solve, solves)
    if run > 1:
        out.append(f"You have completed {run} {name}s in a row!")

    usual = average(same_day)
    recent = [s for s in same_day if s.day >= solve.day - timedelta(days=56)]
    if usual and len(same_day) >= 9 and len(recent) >= 4:
        change = improvement_percentage(average(recent), usual)
        if abs(change) >= 10:
            out.append(f"Your {name} average is {int(abs(change))}% {'faster' if change > 0 else 'slower'} "
                       "over the last 8 weeks")

    by_them = credited_to_any(solves, credits(solve))
    past = [s for s in by_them if s.day != solve.day]
    multiplier = constructor_difficulty_multiplier(past, average_by_weekday(solves))
    if solve.byline and len(by_them) >= MINIMUM_CONSTRUCTOR_SOLVES and multiplier is not None:
        pct = (1 - multiplier) * 100
        if abs(pct) >= 5:
            out.append(f"You typically finish {solve.byline}'s puzzles {int(abs(pct))}% "
                       f"{'faster' if pct >= 0 else 'slower'} than your average across {len(past)} previous "
                       f"{'solve' if len(past) == 1 else 'solves'}")
    return out[:3]


def constructor_expected(solve: Solve, solves: Sequence[Solve]) -> Optional[Dict[str, Any]]:
    """The "vs Constructor" time: weekday average × their multiplier over past solves."""
    by_them = credited_to_any(solves, credits(solve))
    past = [s for s in by_them if s.day != solve.day]
    averages = average_by_weekday(solves)
    multiplier = constructor_difficulty_multiplier(past, averages)
    if len(by_them) < MINIMUM_CONSTRUCTOR_SOLVES or multiplier is None or solve.weekday not in averages:
        return None
    return {"seconds": int(multiplier * averages[solve.weekday]), "past_solves": len(past)}


# MARK: - Time ranges


def range_bounds(text: str, as_of: date) -> Tuple[Optional[date], date]:
    """"all", "12m" or a year → inclusive (start, end); start None = all time."""
    if text == "all":
        return None, as_of
    if text == "12m":
        try:
            return as_of.replace(year=as_of.year - 1), as_of
        except ValueError:  # Feb 29
            return as_of.replace(year=as_of.year - 1, day=28), as_of
    if len(text) == 4 and text.isdigit() and int(text) >= 1942:
        year = int(text)
        return date(year, 1, 1), min(date(year, 12, 31), max(as_of, date(year, 1, 1)))
    raise ValueError("--range must be all, 12m or a year such as 2025")
