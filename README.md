# GridIQ for Claude

A Claude plugin that brings the analytics of [GridIQ](https://apps.apple.com/us/app/gridiq/id6759573464),
an iOS stats tracker for NYT Crossword solvers, to Claude. It downloads your NYT Crossword history
(Daily and Mini) to your own computer and gives Claude report cards, records, trends, constructor ratings, dashboards and ad hoc SQL.

Ask *how did I do today?*, *am I getting faster?* or *which constructors give me trouble?*, or use
the skills directly:

| Skill | Does |
|---|---|
| `/gridiq:setup` | Connects your NYT account and downloads your history, once |
| `/gridiq:sync` | Adds your newest solves |
| `/gridiq:report` | `report-card`, `weekly`, `records`, `trends`, `constructors`, `distributions`, `patterns` or `overview`, with a dashboard |
| `/gridiq:explore` | Answers anything else with read-only SQL |

### Things to ask

- *What's interesting in my solve data?*
- *Sync today's puzzles and give me today's report*
- *Show me the distribution of my times for each day of the week*
- *Chart my pace and number of solves for each hour of the day*
- *Do rebus puzzles slow me down?*
- *Show my Thursday and Sunday times as box plots, with outliers*

Metrics match GridIQ: clean solves only by default, and every comparison is with your own solves of
the same weekday. [metrics.md](plugin/skills/explore/references/metrics.md) defines each one.

## Install

```
/plugin marketplace add rickie-ribs/gridiq-plugin
/plugin install gridiq@gridiq-plugin
```

For local development, from a clone:

```bash
claude --plugin-dir ./plugin
```

Then run `/gridiq:setup`.

## Requirements

- macOS with Python 3.9+ (the system `python3` works). No other dependencies. Windows and Linux should
  work but haven't been tested.
- Your own NYT Games or All Access subscription.

## Your data

Everything is stored in `~/.gridiq/` on your computer. Your NYT cookie stays in your
Keychain (or a file only you can read); the plugin never prints, logs or uploads it.

Reports and dashboards are made on your computer, and dashboards load nothing from the web. What
Claude reads to answer you goes through your Claude conversation like any other message.

The first time you run `/gridiq:report`, Claude asks whether it may publish your dashboards to claude.ai
as artifacts, which only you can see unless you share them. If you say no, you get an image or a file
on your computer instead. Ask Claude to turn publishing on or off to change your mind.

To remove everything: delete `~/.gridiq/` and, on a Mac, the `gridiq` item in Keychain Access.

Syncing sends automated requests to NYT as you. NYT's terms may not allow that; the choice is yours.

## Not affiliated with The New York Times

This is an independent project. It isn't affiliated with, endorsed by or sponsored by The New York Times
Company, which owns the New York Times, NYT, The Crossword and The Mini names.
