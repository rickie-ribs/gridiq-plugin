"""Scripted analyses. Each module loads nothing itself: `run` gives it solves, it calls metrics
and returns {"summary": [...], "tables": {...}, "series": {...}} for one puzzle type."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence

from .. import metrics as m

TYPE_NAMES = {"daily": "Daily", "mini": "Mini"}


@dataclass(frozen=True)
class Context:
    """One puzzle type under one filter. `all_solves` still holds hidden and assisted solves."""

    puzzle_type: str
    clean_only: bool
    today: date
    all_solves: Sequence[m.Solve]
    range_text: str = "all"
    day: Optional[date] = None  # --date
    name: Optional[str] = None  # --name (constructors)
    min_solves: Optional[int] = None  # None: chosen by the analysis

    @property
    def visible(self) -> List[m.Solve]:
        """Every solve that counts, clean or not (hidden ones left out)."""
        return [s for s in self.all_solves if not s.is_excluded]

    @property
    def filtered(self) -> List[m.Solve]:
        """`visible` under the clean filter, over all time."""
        return [s for s in self.visible if s.is_clean or not self.clean_only]

    def in_range(self, solves: Sequence[m.Solve]) -> List[m.Solve]:
        start, end = m.range_bounds(self.range_text, self.today)
        if start is None:
            return list(solves)
        return [s for s in solves if start <= s.day <= end]

    @property
    def for_streaks(self) -> List[m.Solve]:
        """Hidden solves keep a streak alive; the clean filter still applies."""
        return [s for s in self.all_solves if s.is_clean or not self.clean_only]

    @property
    def label(self) -> str:
        return TYPE_NAMES[self.puzzle_type]

    @property
    def kind(self) -> str:
        """"clean " when the filter is on, for copy such as "180 clean Mondays"."""
        return "clean " if self.clean_only else ""


# MARK: - Shared shapes


def count(n: int, noun: str) -> str:
    return f"{n:,} {noun}" if n == 1 else f"{n:,} {noun}s"


def short_date(day: date) -> str:
    return f"{day:%b} {day.day}, {day.year}"


def pct(value: float) -> int:
    """Whole percent, rounded half up."""
    return int(value * 100 + 0.5)


def versus(delta: int, against: str, long: bool = False) -> str:
    """"1:36 faster than your Monday average", or "Right on your Monday average"."""
    if delta == 0:
        return f"Right on {against}"
    text = (m.format_solve_time_long if long else m.format_solve_time)(abs(delta))
    return f"{text} {'faster' if delta < 0 else 'slower'} than {against}"


def pr_row(solve: m.Solve) -> Dict[str, Any]:
    return {"weekday": solve.weekday, "seconds": solve.seconds, "date": solve.day, "byline": solve.byline}


# MARK: - Running


#: A square with more than one letter. NULL when NYT's answer has no grid, as from the fallback endpoint.
_HAS_REBUS = ("(SELECT max(length(c.value) > 1) FROM solves s, json_each(s.raw_json, '$.game_data.cells') c "
              "WHERE s.puzzle_id = v.puzzle_id)")


def load_solves(conn: sqlite3.Connection, puzzle_type: str, grids: bool = False) -> List[m.Solve]:
    """`grids` also reads every stored grid, to fill in `has_rebus`."""
    rows = conn.execute(
        f"SELECT puzzle_id, print_date, seconds, is_clean, byline, is_excluded, solved_at, "
        f"{_HAS_REBUS if grids else 'NULL'} AS has_rebus FROM v_solves v "
        "WHERE puzzle_type = ? AND completed = 1 ORDER BY print_date", (puzzle_type,))
    return [m.Solve(day=date.fromisoformat(r["print_date"]), seconds=r["seconds"], is_clean=bool(r["is_clean"]),
                    byline=r["byline"], puzzle_type=puzzle_type, is_excluded=bool(r["is_excluded"]),
                    puzzle_id=r["puzzle_id"],
                    solved_at=datetime.fromisoformat(r["solved_at"]) if r["solved_at"] else None,
                    has_rebus=None if r["has_rebus"] is None else bool(r["has_rebus"])) for r in rows]


def _modules() -> Dict[str, Any]:
    from . import constructors, distributions, overview, patterns, records, report_card, trends, weekly

    return {"report-card": report_card, "weekly": weekly, "records": records, "trends": trends,
            "constructors": constructors, "distributions": distributions, "patterns": patterns, "overview": overview}


NAMES = ["report-card", "weekly", "records", "trends", "constructors", "distributions", "patterns", "overview"]


def _plain(value: Any) -> Any:
    """JSON-ready: dates as ISO text, floats to 4 places, string keys."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, float):
        return round(value, 4)
    return value


def run(conn: sqlite3.Connection, name: str, types: Sequence[str], clean_only: bool, today: date,
        range_text: str = "all", day: Optional[date] = None, constructor: Optional[str] = None,
        min_solves: Optional[int] = None, generated_at: Optional[str] = None) -> Dict[str, Any]:
    """The standard envelope: the same database and arguments give the same JSON."""
    m.range_bounds(range_text, today)  # validate early
    module = _modules()[name]
    results, summary, latest = {}, [], []
    for puzzle_type in types:
        solves = load_solves(conn, puzzle_type, grids=name == "patterns")
        if solves:
            latest.append(solves[-1].day)
        context = Context(puzzle_type, clean_only, today, solves, range_text, day, constructor, min_solves)
        if solves:
            result = module.analyze(context)
        else:
            result = {"summary": [f"No {context.label} solves yet."], "tables": {}, "series": {}}
        results[puzzle_type] = result
        summary += [f"{context.label}: {line}" if len(types) > 1 else line for line in result["summary"]]
    return _plain({
        "analysis": name,
        "generated_at": generated_at or datetime.now().isoformat(timespec="seconds"),
        "params": {"types": list(types), "clean_only": clean_only, "range": range_text,
                   "date": day, "name": constructor, "min_solves": min_solves, "today": today},
        "data_through": max(latest) if latest else None,
        "summary": summary,
        "results": results,
    })
