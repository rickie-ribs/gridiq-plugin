"""Everything at once, for dashboards."""
from __future__ import annotations

from typing import Any, Dict

from . import Context, constructors, records, report_card, trends, weekly

PARTS = (("report-card", report_card), ("weekly", weekly), ("records", records), ("trends", trends),
         ("constructors", constructors))


def analyze(c: Context) -> Dict[str, Any]:
    parts = {name: module.analyze(c) for name, module in PARTS}
    summary = (parts["report-card"]["summary"][:3] + parts["trends"]["summary"][:2]
               + parts["constructors"]["summary"][1:2])
    return {"summary": summary, "tables": {name: part["tables"] for name, part in parts.items()},
            "series": {name: part["series"] for name, part in parts.items() if part["series"]},
            "headlines": {name: part["summary"] for name, part in parts.items()}}
