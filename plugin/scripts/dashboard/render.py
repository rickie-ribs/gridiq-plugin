"""Turns an analysis envelope into one self-contained HTML page. It shapes; it computes nothing."""
from __future__ import annotations

import base64
import html
import json
import re
from pathlib import Path
from typing import Any, Dict

HERE = Path(__file__).resolve().parent
TITLES = {"report-card": "Report card", "weekly": "Weekly report", "records": "Records", "trends": "Trends",
          "constructors": "Constructors", "distributions": "Solve times by day", "patterns": "Patterns",
          "overview": "Crossword overview"}
_UNUSED_SERIES = {"rolling_30_day"}


def sections(envelope: Dict[str, Any]) -> Dict[str, Any]:
    """Per puzzle type: {section: {summary, tables, series}}, the same shape for one analysis or all."""
    out = {}
    for puzzle_type, result in envelope["results"].items():
        if "headlines" in result:
            parts = {name: {"summary": lines, "tables": result["tables"][name], "series": result["series"].get(name, {})}
                     for name, lines in result["headlines"].items()}
        else:
            parts = {envelope["analysis"]: dict(result)}
        for part in parts.values():
            part["series"] = {k: v for k, v in part["series"].items() if k not in _UNUSED_SERIES}
        out[puzzle_type] = parts
    return out


def page_title(name: str) -> str:
    """What the browser tab and a published artifact are called."""
    title = TITLES[name]
    return title if title.startswith("Crossword") else f"Crossword {title.lower()}"


def _font(name: str) -> str:
    return base64.b64encode((HERE / "fonts" / name).read_bytes()).decode("ascii")


def _without_scripts(types: Dict[str, Any]) -> str:
    """The findings as plain HTML, for file previews that don't run scripts. The page's script replaces it."""
    out = ['<p class="lede note">This preview can\'t draw the charts. Open the file in a web browser to see them.</p>']
    for puzzle_type, parts in types.items():
        out.append(f"<section><h2>{puzzle_type.capitalize()}</h2>")
        for name, part in parts.items():
            if len(parts) > 1:
                out.append(f'<h3 style="margin-top:var(--s5)">{TITLES[name]}</h3>')
            solve = part["tables"].get("solve")
            if solve:
                minutes, seconds = divmod(solve["seconds"], 60)
                out.append(f'<p class="big" style="margin-top:var(--s4)">{minutes}:{seconds:02d}</p>')
            lines = "".join(f"<li>{html.escape(line)}</li>" for line in part["summary"])
            out.append(f'<ul class="insights">{lines}</ul>')
        out.append("</section>")
    return "".join(out)


def render(envelope: Dict[str, Any]) -> str:
    data = {"title": TITLES[envelope["analysis"]], "params": envelope["params"],
            "data_through": envelope["data_through"], "types": sections(envelope)}
    # "<" never appears raw, so no byline can close the script element.
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    page = (HERE / "template.html").read_text(encoding="utf-8")
    values = {"__PAGE_TITLE__": page_title(envelope["analysis"]), "__TITLE__": data["title"], "__DM_SANS__": _font("DMSans.woff"),
              "__INSTRUMENT_SERIF__": _font("InstrumentSerif.woff"),
              "__FINDINGS__": _without_scripts(data["types"]), "__DATA__": payload}
    # One pass, so a marker's name inside a byline is left alone.
    return re.sub("|".join(values), lambda match: values[match.group()], page)
