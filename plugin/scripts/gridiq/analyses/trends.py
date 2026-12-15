"""Totals, averages and trends for a time range."""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict

from .. import metrics as m
from . import Context, count, pct


def analyze(c: Context) -> Dict[str, Any]:
    start, end = m.range_bounds(c.range_text, c.today)
    solves, visible = c.in_range(c.filtered), c.in_range(c.visible)
    if not solves:
        return {"summary": [f"No {c.kind}solves in this range."], "tables": {}, "series": {}}

    averages = m.average_by_weekday(solves)
    consistency = m.consistency_by_weekday(solves)
    rate = m.solve_rate(solves, start, end)
    clean_rate = sum(1 for s in visible if s.is_clean) / len(visible)
    # Progress always looks at the whole history, so a narrow range can't hide the year before.
    progress = m.year_over_year(c.filtered, c.today)
    cut = c.today - timedelta(days=56)
    recent = {}
    for d in m.DAY_ORDER:
        every = [s for s in c.filtered if s.weekday == d]
        last = [s for s in every if s.day >= cut]
        if len(every) >= 9 and len(last) >= 4:
            recent[d] = {"average": m.average(last), "n": len(last),
                         "improvement_pct": m.improvement_percentage(m.average(last), m.average(every))}

    total = sum(s.seconds for s in solves)
    summary = [f"{count(len(solves), c.kind + 'solve')}, {total / 3600:,.0f} hours, averaging "
               f"{m.format_solve_time(m.average(solves))}."]
    if progress:
        change = progress["improvement_pct"]
        days = progress["by_weekday"]
        verb = "about the same speed as" if abs(change) < 1 else f"{abs(change):.0f}% {'faster' if change > 0 else 'slower'} than"
        summary.append(f"Over the last 12 months you're {verb} the 12 months before"
                       + (", averaged across the days of the week." if len(days) > 1 else "."))
        if len(days) > 1:
            best = max(days, key=lambda d: days[d]["improvement_pct"])
            worst = min(days, key=lambda d: days[d]["improvement_pct"])
            for label, d in (("Most improved", best), ("Least improved", worst)):
                x = days[d]
                summary.append(f"{label}: {m.DAY_NAMES[d]}, {m.format_solve_time(x['previous'])} to "
                               f"{m.format_solve_time(x['recent'])}.")
    else:
        summary.append("Not enough history yet to compare the last 12 months with the year before.")
    notable = [d for d in m.DAY_ORDER if d in recent and abs(recent[d]["improvement_pct"]) >= 10]
    for d in sorted(notable, key=lambda d: -abs(recent[d]["improvement_pct"]))[:2]:
        x = recent[d]["improvement_pct"]
        summary.append(f"Your {m.DAY_NAMES[d]} average is {int(abs(x))}% {'faster' if x > 0 else 'slower'} "
                       "over the last 8 weeks than your all-time average.")
    if len(consistency) > 1:
        top = max(consistency, key=consistency.get)
        summary.append(f"Most consistent day: {m.DAY_NAMES[top]} ({consistency[top]:.0f} out of 100).")
    summary.append(f"You solved {rate['solved']:,} of {rate['total']:,} puzzles{' clean' if c.clean_only else ''} "
                   f"({pct(rate['rate'])}%). {pct(clean_rate)}% of your solves were clean.")

    return {
        "summary": summary,
        "tables": {
            "totals": {"solves": len(solves), "seconds": total, "average": m.average(solves),
                       "consistency": m.consistency_score(solves), "clean_rate": clean_rate, "solve_rate": rate},
            "by_weekday": [{"weekday": d, "n": sum(1 for s in solves if s.weekday == d), "average": averages[d],
                            "consistency": consistency.get(d), "distribution": m.day_distribution(d, solves),
                            "last_8_weeks": recent.get(d)} for d in m.DAY_ORDER if d in averages],
            "year_over_year": progress,
        },
        "series": {
            "rolling_by_weekday": {d: [{"date": day, "seconds": v} for day, v in points]
                                   for d, points in sorted(m.rolling_average_by_weekday(solves).items())},
            "rolling_30_day": [{"date": day, "seconds": v} for day, v in m.rolling_average(solves)],
            "monthly": m.monthly_averages(solves),
        },
    }
