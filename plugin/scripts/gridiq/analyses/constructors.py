"""Constructor ratings and one constructor's page."""
from __future__ import annotations

from typing import Any, Dict, List

from .. import metrics as m
from . import Context, count, pct, short_date

TOP = 10


def _solve(entry: Dict[str, Any]) -> Dict[str, Any]:
    s = entry["solve"]
    return {"date": s.day, "weekday": s.weekday, "seconds": s.seconds, "is_clean": s.is_clean,
            **{k: v for k, v in entry.items() if k != "solve"}}


def _page(c: Context, name: str) -> Dict[str, Any]:
    ratings = m.constructor_ratings(c.visible)
    matches = [r for r in ratings if name.lower() in r["name"].lower()]
    exact = [r for r in matches if r["name"].lower() == name.lower()]
    if not matches:
        return {"summary": [f"You haven't solved a puzzle by anyone matching \"{name}\"."], "tables": {}, "series": {}}
    if len(matches) > 1 and not exact:
        names = sorted(matches, key=lambda r: (-r["solves"], r["name"]))
        return {"summary": [f"{len(matches)} constructors match \"{name}\": "
                            + ", ".join(f"{r['name']} ({r['solves']})" for r in names[:8]) + "."],
                "tables": {"matches": names}, "series": {}}
    chosen = (exact or matches)[0]["name"]
    solves = [s for s in c.all_solves if s.is_clean or not c.clean_only]
    r = m.constructor_report(chosen, solves, c.all_solves)
    summary = [f"{chosen}: {count(r['solves'], c.kind + 'solve')}"
               + (f" since {short_date(r['first_solve'])}" if r["first_solve"] else "")
               + f", {pct(r['clean'] / r['total']) if r['total'] else 0}% clean."]
    if r["difference"] is not None:
        summary.append(f"{m.difference_copy(r['difference'])}"
                       + ("." if m.difference_copy(r["difference"]) == "Same as usual" else " than your usual times."))
        if r["rank"]:
            summary.append(m.ranking_copy(r["friendlier_share"], r["rank"], r["rated"]) + ".")
        for label, e in (("Best", r["best"]), ("Toughest", r["toughest"])):
            s = e["solve"]
            summary.append(f"{label}: {m.format_solve_time(s.seconds)} on {m.DAY_NAMES[s.weekday]}, {short_date(s.day)} "
                           f"({m.difference_copy(e['difference']).lower()}).")
    else:
        summary.append(f"Ratings start at {m.MINIMUM_CONSTRUCTOR_SOLVES} {c.kind}solves.")
    page = {k: r[k] for k in ("name", "solves", "first_solve", "clean", "total", "difference", "rank", "rated",
                              "friendlier_share", "by_weekday")}
    page.update(best=_solve(r["best"]) if r["best"] else None, toughest=_solve(r["toughest"]) if r["toughest"] else None)
    return {"summary": summary, "tables": {"constructor": page, "solves": [_solve(e) for e in r["recent"]]}, "series": {}}


def _default_minimum(rated: List[Dict[str, Any]]) -> int:
    """5 solves when at least 10 constructors have that many, so two-solve flukes don't lead the
    list; otherwise the app's rating minimum."""
    return 5 if sum(1 for r in rated if r["solves"] >= 5) >= 10 else m.MINIMUM_CONSTRUCTOR_SOLVES


def analyze(c: Context) -> Dict[str, Any]:
    if c.name:
        return _page(c, c.name)
    ratings = m.constructor_ratings(c.in_range(c.filtered))
    rated = [r for r in ratings if r["difference"] is not None]
    minimum = max(c.min_solves or _default_minimum(rated), m.MINIMUM_CONSTRUCTOR_SOLVES)
    listed = [r for r in rated if r["solves"] >= minimum]
    friendliest = m.sort_ratings(listed, "friendliest")
    toughest = m.sort_ratings(listed, "toughest")
    most = m.sort_ratings(rated, "most_solved")

    summary = [f"{count(len(ratings), 'constructor')} solved, {len(listed):,} with at least {minimum} {c.kind}solves."]
    if listed:
        def names(rows):
            return ", ".join(f"{r['name']} ({m.difference_copy(r['difference']).lower()}, {r['solves']} solves)" for r in rows)

        summary.append(f"Toughest for you: {names([r for r in toughest if r['difference'] >= 0.005][:3]) or 'nobody is slower than usual'}.")
        summary.append(f"Friendliest: {names([r for r in friendliest if r['difference'] <= -0.005][:3]) or 'nobody is faster than usual'}.")
        summary.append(f"Most solved: {names(most[:3])}.")
    return {"summary": summary,
            "tables": {"minimum_solves": minimum, "constructors": len(ratings), "rated": len(listed),
                       "friendliest": friendliest[:TOP], "toughest": toughest[:TOP], "most_solved": most[:TOP]},
            "series": {"differences": sorted(r["difference"] for r in listed)}}
