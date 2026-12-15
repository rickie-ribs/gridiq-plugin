---
name: sync
description: Download the user's newest NYT Crossword solves into their GridIQ database. Use when the user asks to sync, refresh or update their crossword data, says a recent puzzle is missing from their stats, or asks to re-check their history for gaps.
---

# Sync GridIQ

Run:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cli.py" sync
```

It checks from tomorrow's puzzle back to the first 30-day window with nothing new, then re-checks the last 60 days for late solves. It usually takes a few seconds. If the first download never finished, it carries on from where it stopped, which can take minutes: run it in the background then.

Report the last lines in plain words: how many solves were added or updated, and the new totals.

- **Exit code 3:** pass on the message it printed and nothing else from the output, then offer to walk through refreshing the cookie (the `setup` skill, steps 1 to 3). Never ask for the cookie itself.
- **Other errors:** say what it printed. Progress is saved, so running it again continues.
- **Gaps in old history** ("a solve from 2022 is missing"): run `sync --full`, which walks the whole history again and fetches only what's missing.
- `--type daily` or `--type mini` limits it to one puzzle type.
