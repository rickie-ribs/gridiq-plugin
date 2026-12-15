"""One day's solve: the app's Today tab."""
from __future__ import annotations

from typing import Any, Dict

from .. import metrics as m
from . import Context, count, pct, short_date, versus


def analyze(c: Context) -> Dict[str, Any]:
    day = c.day or c.all_solves[-1].day
    solve = next((s for s in c.all_solves if s.day == day), None)
    if solve is None:
        return {"summary": [f"No solve stored for {m.DAY_NAMES[m.apple_weekday(day)]}, {short_date(day)}."],
                "tables": {}, "series": {}}

    name = m.DAY_NAMES[solve.weekday]
    pool = c.filtered
    same_day = [s for s in pool if s.weekday == solve.weekday]
    usual = m.average(same_day)
    share = m.percentile_by_weekday(solve, pool)
    pr = m.check_pr(solve, pool)
    last_week = next((s for s in pool if (solve.day - s.day).days == 7), None)
    expected = m.constructor_expected(solve, pool)
    streak = m.streak(c.for_streaks, solve.day)
    any_streak = m.streak(c.all_solves, solve.day)
    lines = m.insights(solve, pool)
    counts = not solve.is_excluded and (solve.is_clean or not c.clean_only)

    summary = [f"{name}, {short_date(day)}: {m.format_solve_time(solve.seconds)}, "
               f"{'clean' if solve.is_clean else 'with help'}."]
    if solve.is_excluded:
        summary.append("This solve is hidden, so it isn't counted in your stats.")
    elif not counts:
        summary.append("It's compared with your clean solves only, and isn't counted among them.")
    if counts and pr["is_pr"]:
        if pr["previous"] is None:
            summary.append(f"Your first {c.kind}{name}, so it sets the PR.")
        elif pr["improvement"]:
            summary.append(f"A {name} PR, by {m.format_solve_time(pr['improvement'])}.")
        else:
            summary.append(f"It ties your {name} PR.")
    others = len(same_day) - (1 if counts else 0)
    if others:
        summary.append(f"{versus(solve.seconds - int(usual), f'your {name} average of {m.format_solve_time(usual)}')}. "
                       f"Faster than {pct(share)}% of your {count(len(same_day), c.kind + name)} "
                       f"({m.percentile_label(share)}).")
    if c.clean_only and not solve.is_clean and streak["current"] > 1:
        summary.append(f"It ended a clean streak of {m.milestone_label(streak['current'])}.")
    elif streak["current"]:
        text = f"{c.kind.capitalize()}{'s' if c.clean_only else 'S'}treak: {m.milestone_label(streak['current'])}"
        if streak["is_longest_ever"]:
            text += ", your longest ever"
        else:
            text += f" (best: {streak['longest']})"
        summary.append(text + ".")
    summary += [line if line.endswith("!") else line + "." for line in lines]

    return {
        "summary": summary,
        "tables": {
            "solve": {"date": solve.day, "weekday": solve.weekday, "seconds": solve.seconds, "is_clean": solve.is_clean,
                      "is_hidden": solve.is_excluded, "byline": solve.byline, "constructors": m.credits(solve)},
            "comparison": {
                "n": len(same_day), "day_average": usual, "vs_average": None if usual is None else solve.seconds - int(usual),
                "percentile": share, "percentile_label": m.percentile_label(share), "level": m.performance_level(share),
                "last_week": last_week.seconds if last_week else None,
                "constructor_expected": expected["seconds"] if expected else None,
                "constructor_past_solves": expected["past_solves"] if expected else 0,
            },
            "pr": pr if counts else {"is_pr": False, "previous": pr["previous"], "improvement": None},
            "streak": streak, "streak_any": any_streak, "insights": lines,
            "distribution": m.day_distribution(solve.weekday, pool),
        },
        "series": {"same_weekday": [{"date": s.day, "seconds": s.seconds} for s in same_day]},
    }
