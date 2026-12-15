"""How solve times spread out on each day of the week (plugin addition)."""
from __future__ import annotations

from typing import Any, Dict

from .. import metrics as m
from . import Context, count, short_date


def box_row(box: Dict[str, Any]) -> Dict[str, Any]:
    """`metrics.box_plot` with its outliers as plain rows."""
    return {**box, "outliers": [{"date": s.day, "seconds": s.seconds} for s in box["outliers"]]}


def analyze(c: Context) -> Dict[str, Any]:
    solves = c.in_range(c.filtered)
    if not solves:
        return {"summary": [f"No {c.kind}solves in this range."], "tables": {}, "series": {}}
    time = m.format_solve_time
    rows, series, boxes = [], {}, {}
    for d in m.DAY_ORDER:
        group = [s for s in solves if s.weekday == d]
        if not group:
            continue
        latest = max(group, key=lambda s: s.day)
        share = m.percentile_by_weekday(latest, group)
        box = m.box_plot(group)
        if box:
            boxes[d] = box
        rows.append({"weekday": d, "n": len(group), "average": m.average(group), "box": box_row(box) if box else None,
                     "latest": {"date": latest.day, "seconds": latest.seconds, "percentile_label": m.percentile_label(share),
                                "level": m.performance_level(share)}})
        series[d] = [{"date": s.day, "seconds": s.seconds} for s in group]

    summary = []
    if len(boxes) > 1:
        quick, slow = (pick(boxes, key=lambda d: boxes[d]["median"]) for pick in (min, max))
        summary.append(f"Your typical (median) time runs from {time(boxes[quick]['median'])} on {m.DAY_NAMES[quick]}s to "
                       f"{time(boxes[slow]['median'])} on {m.DAY_NAMES[slow]}s.")
    if boxes:
        wide = max(boxes, key=lambda d: (boxes[d]["q3"] - boxes[d]["q1"]) / boxes[d]["median"])
        box = boxes[wide]
        summary.append(f"{'Most varied day: ' if len(boxes) > 1 else ''}{m.DAY_NAMES[wide]}. The middle half of your times runs "
                       f"from {time(box['q1'])} to {time(box['q3'])}.")
        skewed = max(boxes, key=lambda d: boxes[d]["average"] / boxes[d]["median"])
        box = boxes[skewed]
        if box["average"] / box["median"] >= 1.1:
            summary.append(f"A few slow solves pull up your {m.DAY_NAMES[skewed]} average: it's {time(box['average'])}, "
                           f"but half your {m.DAY_NAMES[skewed]}s take {time(box['median'])} or less.")
        outliers = [(d, s) for d, b in boxes.items() for s in b["outliers"]]
        if outliers:
            d, worst = max(outliers, key=lambda x: x[1].seconds / boxes[x[0]]["median"])
            summary.append(f"{count(len(outliers), 'outlier')} in all. The furthest from usual: "
                           f"{time(worst.seconds)} on {m.DAY_NAMES[d]}, {short_date(worst.day)}.")
    else:
        summary.append(f"{count(len(solves), c.kind + 'solve')} so far. A day needs 4 to show how its times spread out.")
    return {"summary": summary, "tables": {"by_weekday": rows}, "series": {"by_weekday": series}}
