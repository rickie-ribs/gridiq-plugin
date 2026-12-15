"""Habits across the whole history: hour of day, then against now, help used and rebuses (plugin addition)."""
from __future__ import annotations

from typing import Any, Dict

from .. import metrics as m
from . import Context, count, pct
from .distributions import box_row

MINIMUM_HOUR = 20  # fewer solves than this and an hour's pace is mostly luck
NOTABLE = 0.05  # smallest difference worth naming an hour for
MINIMUM_YEAR = 20  # fewest solves for a year to open the help comparison
MINIMUM_REBUS = 10  # fewest solves on each side to compare a day with and without a rebus


def hour_name(hour: int) -> str:
    return f"{hour % 12 or 12}{'am' if hour < 12 else 'pm'}"


def _change(share: float) -> str:
    whole = pct(abs(share))
    return f"{whole}% {'slower' if share > 0 else 'faster'}" if whole else "no different"


def _against_pace(share: float) -> str:
    return f"{_change(share)} than your pace at the time" if pct(abs(share)) else "right on your pace at the time"


def _rebus(c: Context) -> Dict[str, Any]:
    """Counts use every solve; times follow the clean filter."""
    known = [s for s in c.in_range(c.visible) if s.has_rebus is not None]
    timed = [s for s in c.in_range(c.filtered) if s.has_rebus is not None]
    days, compared = [], []
    for d in m.DAY_ORDER:
        group = [s for s in known if s.weekday == d]
        if group:
            days.append({"weekday": d, "n": len(group), "rebus": sum(1 for s in group if s.has_rebus)})
        with_one, without = ([s for s in timed if s.weekday == d and s.has_rebus is flag] for flag in (True, False))
        if min(len(with_one), len(without)) >= MINIMUM_REBUS:
            compared.append({"weekday": d, "with": box_row(m.box_plot(with_one)), "without": box_row(m.box_plot(without))})
    return {"n": len(known), "rebus": sum(x["rebus"] for x in days), "by_weekday": days, "times": compared}


def analyze(c: Context) -> Dict[str, Any]:
    start, end = m.range_bounds(c.range_text, c.today)
    # The pace needs the solves on either side, so it's worked out before the range is applied.
    ratios = [(s, r) for s, r in m.pace_ratios(c.filtered) if start is None or start <= s.day <= end]
    hours = m.pace_by_hour(ratios)
    years = m.then_and_now(c.in_range(c.filtered))
    helped = m.help_by_year(c.in_range(c.visible))
    rebus = _rebus(c)
    time = m.format_solve_time

    summary = []
    solid = [h for h in hours if h["n"] >= MINIMUM_HOUR]
    if len(solid) > 1:
        slow = max(solid, key=lambda h: h["average"])
        if slow["average"] >= NOTABLE and slow["median"] > 0:  # a few bad days can drag an average on their own
            summary.append(f"Slowest hour to finish in: {hour_name(slow['hour'])}, {_against_pace(slow['average'])} "
                           f"on average ({count(slow['n'], 'solve')}; by the median, {_change(slow['median'])}).")
        busy = max(solid, key=lambda h: h["n"])
        if busy is not slow:
            summary.append(f"Busiest hour: {hour_name(busy['hour'])} ({count(busy['n'], 'solve')}), {_against_pace(busy['average'])}.")
    if years:
        best = max(years["by_weekday"], key=lambda x: m.improvement_percentage(x["now"], x["then"]), default=None)
        if best and best["now"] < best["then"]:
            summary.append(f"Most improved day since {years['then']}: {m.DAY_NAMES[best['weekday']]}, from a typical (median) "
                           f"{time(best['then'])} to {time(best['now'])} in {years['now']}.")
    enough = [y for y in helped if y["n"] >= MINIMUM_YEAR]
    if len(enough) > 1 and any(y["helped"] for y in enough):
        first, last = enough[0], enough[-1]
        summary.append(f"You used help on {first['helped']:,} of {count(first['n'], 'solve')} from {first['year']}, "
                       f"and {last['helped']:,} of {last['n']:,} from {last['year']}.")
    if rebus["rebus"]:
        top = max(rebus["by_weekday"], key=lambda x: x["rebus"] / x["n"])
        summary.append(f"{rebus['rebus']:,} of {count(rebus['n'], 'solve')} had a rebus, most often on {m.DAY_NAMES[top['weekday']]}s "
                       f"({pct(top['rebus'] / top['n'])}%).")
        if rebus["times"]:
            x = max(rebus["times"], key=lambda t: t["with"]["n"])
            summary.append(f"Typical (median) {m.DAY_NAMES[x['weekday']]} with a rebus: {time(x['with']['median'])}, against "
                           f"{time(x['without']['median'])} without ({x['with']['n']} and {x['without']['n']} solves).")
    if not summary:
        summary.append("Not enough history yet to show any patterns.")
    return {"summary": summary,
            "tables": {"hours": hours, "minimum_hour": MINIMUM_HOUR, "then_and_now": years, "help_by_year": helped, "rebus": rebus},
            "series": {}}
