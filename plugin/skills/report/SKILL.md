---
name: report
description: GridIQ's scripted reports on the user's NYT Crossword solving, with a dashboard. report-card (how did I do today), weekly, records (PRs and streaks), trends (am I getting faster), constructors (who gives me trouble), distributions (the spread of times for each weekday, box plots, outliers), patterns (pace by hour of the day, first year against now, help used, rebuses), overview (everything). Use when the user asks for their crossword report card, weekly report, PRs, streak, trends, constructor ratings, crossword stats or a crossword dashboard.
argument-hint: "[report-card|weekly|records|trends|constructors|distributions|patterns|overview]"
---

# GridIQ report

Reports: `report-card`, `weekly`, `records`, `trends`, `constructors`, `distributions`, `patterns`, `overview`. Use the one named in the arguments ("$ARGUMENTS") or the one that fits the question. With neither, use `report-card`; for "my stats" or "a dashboard", use `overview`.

## 1. Run it

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cli.py" render <report>
```

It prints the findings, then the dashboard's path (one HTML file on this computer), its title, whether publishing is on and, if this report has been published before, the artifact to update. Use `analyze` in place of `render` for a quick question that needs no dashboard, and add `--json` to it for the full tables.

| Flag | For |
|---|---|
| `--type daily` or `--type mini` | Only one puzzle type (default: both) |
| `--date YYYY-MM-DD` | `report-card`, `weekly`: another day or week |
| `--range 12m` or `--range 2025` | `trends`, `constructors`, `distributions`, `patterns`: a shorter period |
| `--name "Erik Agard"` | `constructors`: one person |
| `--include-assisted` | Count solves that used checks or reveals. The default is clean solves only, as in the app |

- No data yet: offer `/gridiq:setup`.
- If the findings stop before today and the user asked about today, run `/gridiq:sync` first, then the report again. Today's puzzle may also not be finished yet: say which.

## 2. Show the dashboard

If this session can publish artifacts, go by the printed "Publishing" line:

- **not decided:** ask once, before uploading anything: publish reports to claude.ai as artifacts, which puts their solve history there, private to them unless they share it, or keep everything on this computer? Save the answer with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cli.py" publishing on` (or `off`), then run the report again.
- **on:** publish without asking.
- **off:** skip to the image. If they later ask for an artifact, publish that one, and offer to turn publishing on.

Then use the first of these that works:

1. **Artifact** (only with publishing on, or when they ask for one). Publish the HTML file exactly as rendered, from the file, with the printed title and the icon `crossword`.
   - If the output named an "Artifact to update", publish a new version of that one, so each report keeps one link. If it no longer exists, publish a new one.
   - If the tool can't read that folder, render again with `--out <folder this session can read>/crossword-<report>.html`, preferring a scratch folder over the user's project. Publish that copy, then delete it.
   - After publishing a new one, remember it: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cli.py" save-link <report> <url>`.
2. **Image.** If this session can't publish artifacts, or publishing is off, render with `--image`. It saves one PNG for the Daily and one for the Mini; show them, or give their paths.
3. **Browser.** If there's no image either (it needs Chrome, Edge, Brave or Chromium), render with `--open`. Never rely on a preview of the HTML file inside the Claude app: previews don't run scripts, so the charts are missing.

## 3. Tell them

Lead with the most interesting finding, then two to four more in plain words. Use the printed numbers as they are; never work out new ones yourself. Skip what's unremarkable, and treat Daily and Mini separately. "Below Average" means slower than half of their own solves for that weekday: say it without judgment.
