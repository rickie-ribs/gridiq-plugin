"""PRs by weekday, PR history, streaks and milestones."""
from __future__ import annotations

from typing import Any, Dict

from .. import metrics as m
from . import Context, count, pr_row, short_date


def analyze(c: Context) -> Dict[str, Any]:
    pool = c.filtered
    prs = m.prs_by_weekday(pool)
    prs_any = m.prs_by_weekday(c.visible)
    overall = m.overall_pr(pool)
    progression = m.pr_progression(pool)
    clean = m.streak([s for s in c.all_solves if s.is_clean], c.today)
    anyhow = m.streak(c.all_solves, c.today)
    counts = {d: sum(1 for s in pool if s.weekday == d) for d in m.DAY_ORDER}

    summary = []
    if overall:
        summary.append(f"Fastest {c.kind}solve: {m.format_solve_time(overall.seconds)} on "
                       f"{m.DAY_NAMES[overall.weekday]}, {short_date(overall.day)}.")
        summary.append(("Clean PRs" if c.clean_only else "PRs") + " by day: " + ", ".join(
            f"{m.DAY_SHORT[d]} {m.format_solve_time(prs[d].seconds)}" for d in m.DAY_ORDER if d in prs) + ".")
        newest = max(prs.values(), key=lambda s: s.day)
        summary.append(f"Newest PR: {m.DAY_NAMES[newest.weekday]}, {m.format_solve_time(newest.seconds)} on "
                       f"{short_date(newest.day)}.")
    for label, streak in (("Solve streak", anyhow), ("Clean streak", clean)):
        if not streak["longest"]:
            continue
        best = f"best {streak['longest']}, {short_date(streak['longest_start'])} to {short_date(streak['longest_end'])}"
        text = f"{label}: {m.milestone_label(streak['current']) if streak['current'] else 'none right now'}"
        summary.append(f"{text}, your longest ever." if streak["is_longest_ever"] else f"{text} ({best}).")
    if anyhow["current"]:
        goal = m.next_milestone(anyhow["current"])
        left = goal - anyhow["current"]
        summary.append(f"Next streak milestone: {m.milestone_label(goal)}, {count(left, 'day')} away.")

    return {
        "summary": summary,
        "tables": {
            "overall": pr_row(overall) if overall else None,
            "prs": [dict(pr_row(prs[d]), n=counts[d]) for d in m.DAY_ORDER if d in prs],
            "prs_including_assisted": [pr_row(prs_any[d]) for d in m.DAY_ORDER if d in prs_any],
            "streak_any": anyhow, "streak_clean": clean,
            "next_milestone": m.next_milestone(anyhow["current"]) if anyhow["current"] else None,
        },
        "series": {"pr_progression": {d: [{"date": p["day"], "seconds": p["seconds"], "improvement": p["improvement"]}
                                          for p in progression[d]] for d in m.DAY_ORDER if d in progression}},
    }
