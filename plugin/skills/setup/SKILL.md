---
name: setup
description: One-time setup for GridIQ. Walks the user through storing their NYT cookie (they run the command), checks it, and downloads their full NYT Crossword history (Daily and Mini) into ~/.gridiq. Use on first use, when the user asks to set up GridIQ or connect their NYT account, when their cookie expired, or when `cli.py doctor` reports no cookie or no database.
---

# Set up GridIQ

Setup runs once, on the computer where the user runs Claude. NYT can't be reached from Claude's cloud workspace, so if this session runs in the cloud, say so and stop. Everything is saved in `~/.gridiq/` (or `$GRIDIQ_HOME`) on that computer.

The tool is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cli.py"`, called `cli.py` below.

## The one hard rule

**Never ask for, read, print or handle the cookie value.** It works like a password, and this chat keeps a transcript. If the user pastes it anyway, tell them to sign out of nytimes.com everywhere, which cancels it, then sign in again and store the new one using step 2. Never run the store command for them, and never run any command that prints it (`security … -w`, `cat cookie.txt`, `echo $NYT_S`).

## Open with the whole picture

Run `cli.py doctor` first, silently, and skip any step that's already done. Then tell the user, in a few lines:

- What it does: downloads their whole Daily and Mini history (dates, times, clean or not, constructors) to their computer, then Claude can answer questions and make reports from it.
- What it needs: their own NYT Games or All Access subscription, and about two minutes of their time to copy one cookie. The download takes a few minutes per 10 years of history.
- The risk, plainly: it signs in as them and sends automated requests, politely spaced. NYT's terms probably don't allow that, so it could put their account at risk. The choice is theirs.

Ask whether they want to go ahead. Stop unless they clearly say yes.

## 1. Find the cookie

1. Open https://www.nytimes.com/crosswords in a browser on this computer and sign in.
2. Open the cookies for `https://www.nytimes.com`:
   - Chrome or Edge: View → Developer → Developer Tools (⌥⌘I on a Mac, F12 on Windows) → **Application** → **Cookies**.
   - Firefox: ⌥⌘I or F12 → **Storage** → **Cookies**.
   - Safari: Settings → Advanced → "Show features for web developers", then Develop → Show Web Inspector → **Storage** → **Cookies**.
3. Find the row named `NYT-S` and copy its whole **Value**.

## 2. Store it (they do this, in their own terminal)

Give them this command with `${CLAUDE_PLUGIN_ROOT}` replaced by its real, full path, in its own code block. **They run it, not you**: it only works in a real terminal.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cli.py" store-cookie
```

It asks for the cookie with a hidden prompt: they paste, see nothing appear, and press Return. If copying the command replaced the cookie on their clipboard, they start the command first, then copy the cookie and paste it. It saves the value in the Mac's Keychain (on Windows or Linux, in `~/.gridiq/cookie.txt`, readable only by them) and checks it with NYT.

Wait for them to say what it printed: "NYT accepted it" means it worked.

## 3. Check it

Run `cli.py doctor`.

- "cookie accepted": carry on.
- Exit code 3, or "cookie rejected": the value was cut short or is stale. Repeat steps 1 and 2 with a fresh copy; it replaces the old one.
- "not found": the command didn't finish. Have them run it again.

## 4. Download the history

Run `cli.py sync` in the background and tell them roughly how long it takes. It prints one line per 30-day window, newest first, for Daily and then Mini, and stops after about three months in a row with no solves.

- If it stops partway (lost connection, laptop closed), run `cli.py sync` again: it picks up where it left off.
- Exit code 3 partway: the cookie expired. Do steps 1 and 2 again, then sync.

## 5. Finish

Run `cli.py doctor` and report, in plain words:

- How many Daily and Mini solves were downloaded, how many were clean, and the dates they cover.
- Where they are: `~/.gridiq/gridiq.db`, on their computer only.
- What's next: "ask me *how did I do today?* or *how fast am I on Saturdays?*", and `/gridiq:sync` any time to add new solves.

Then offer their first report card.
