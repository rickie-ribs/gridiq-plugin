"""A Monday–Sunday week, plus the last full week for context."""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict

from .. import metrics as m
from . import Context, short_date, versus


def _rank_text(scope: Dict[str, Any], kind: str) -> str:
    total = scope["other_complete_weeks"] + 1
    if total == 1:
        return f"your first complete {kind}week"
    return f"ranked {scope['rank']} of {total} complete {kind}weeks"


def analyze(c: Context) -> Dict[str, Any]:
    pool = c.filtered
    day = c.day or c.today
    report = m.weekly_report(pool, day, c.today)
    previous = m.weekly_report(pool, report["start"] - timedelta(days=7), c.today)
    usual = m.average_by_weekday(pool)
    played = [d for d in m.DAY_ORDER if d in report["times"]]
    title = f"Week of {short_date(report['start'])}"

    summary = []
    if not played:
        summary.append(f"{title}: no {c.kind}solves.")
    else:
        summary.append(f"{title}: {len(played)} of 7 solved{' clean' if c.clean_only else ''}, "
                       f"{m.format_solve_time_long(report['total'])} in total.")
        expected = sum(int(usual[d]) for d in played)
        against = f"your {m.DAY_NAMES[played[0]]} average" if len(played) == 1 else "your averages for those days"
        summary.append(versus(report["total"] - expected, against, long=True) + ".")
        relative = {d: report["times"][d] / usual[d] - 1 for d in played}
        if len(played) > 1:
            best, worst = min(relative, key=relative.get), max(relative, key=relative.get)
            summary.append(f"Best against your average: {m.DAY_NAMES[best]} ({m.difference_copy(relative[best]).lower()}). "
                           f"Toughest: {m.DAY_NAMES[worst]} ({m.difference_copy(relative[worst]).lower()}).")
        if report["pr_days"]:
            summary.append("PR: " + ", ".join(m.DAY_NAMES[d] for d in report["pr_days"]) + ".")
        full = report["scopes"]["full"]
        if full["complete"]:
            summary.append(f"Complete week, {_rank_text(full, c.kind)}.")
    last = previous["scopes"]["full"]
    if not report["scopes"]["full"]["complete"] and last["complete"]:
        summary.append(f"The week before: {m.format_solve_time_long(last['total'])}, {_rank_text(last, c.kind)}.")
    fastest = report["scopes"]["full"]
    if fastest["fastest_start"]:
        summary.append(f"Your fastest complete {c.kind}week: {m.format_solve_time_long(fastest['fastest_total'])}, "
                       f"{short_date(fastest['fastest_start'])}.")

    days = [{
        "weekday": d, "date": report["start"] + timedelta(days=i), "seconds": report["times"].get(d),
        "day_average": usual.get(d), "cumulative": report["cumulative"].get(d),
        "fastest_week": fastest["fastest_times"].get(d), "delta_vs_fastest": report["delta_vs_fastest"].get(d),
        "is_pr": d in report["pr_days"],
    } for i, d in enumerate(m.DAY_ORDER)]
    return {"summary": summary,
            "tables": {"week": {k: report[k] for k in ("start", "end", "completed", "total")}, "days": days,
                       "scopes": report["scopes"],
                       "previous": dict({k: previous[k] for k in ("start", "completed", "total")}, rank=last["rank"],
                                                       complete_weeks=last["other_complete_weeks"] + (1 if last["complete"] else 0))},
            "series": {}}
