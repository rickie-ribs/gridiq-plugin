#!/usr/bin/env python3
"""GridIQ command-line entry point.

    python3 cli.py <command> [flags]

Exit codes: 0 ok · 1 error · 2 usage · 3 NYT cookie expired or invalid.
"""
from __future__ import annotations

import argparse
import getpass
import json
import platform
import re
import sys
import tempfile
import webbrowser
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gridiq import __version__, analyses, config, nyt, store, sync  # noqa: E402

MIN_PYTHON = (3, 9)
ANALYSES = analyses.NAMES
COOKIE_SOURCES = {
    "env": "the NYT_S environment variable",
    "keychain": "the macOS Keychain",
    "file": str(config.cookie_file()),
}


EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_COOKIE = 0, 1, 2, 3


def make_client(cookie):
    """Overridden in tests with a fake transport."""
    return nyt.Client(cookie)


def check_nyt(cookie) -> dict:
    """Live check of both endpoints: the anonymous archive, then games/state with the cookie."""
    today = date.today()
    client = make_client(cookie)
    result = {"archive": None, "cookie_accepted": None, "error": None}
    try:
        listed = client.list_puzzles("daily", today - timedelta(days=6), today)
        result["archive"] = len(listed) > 0
        if not listed:
            result["error"] = "The archive listed no puzzles for the last 7 days."
            return result
        if cookie is None:
            return result
        client.fetch_solves("daily", listed)
        result["cookie_accepted"] = True
    except nyt.SessionExpired as error:
        result["cookie_accepted"] = False
        result["error"] = str(error)
    except nyt.NYTError as error:
        result["error"] = str(error)
    return result


def db_status() -> dict:
    path = config.db_path()
    if not path.is_file():
        return {"ok": False, "path": str(path)}
    conn = store.connect(path, read_only=True)
    try:
        version = store.schema_version(conn)
        status = {"ok": version == store.SCHEMA_VERSION, "path": str(path), "schema": version}
        if version:
            status["types"] = store.summary(conn)
        return status
    finally:
        conn.close()


def sync_status() -> dict:
    state = config.load_state()
    per_type = state.get("sync", {})
    return {
        "last_sync": datetime.fromtimestamp(state["last_sync"]).isoformat(timespec="minutes")
        if state.get("last_sync") else None,
        "backfill_complete": {t: bool(per_type.get(t, {}).get("backfill_complete")) for t in sync.PUZZLE_TYPES},
    }


def cmd_doctor(args: argparse.Namespace) -> int:
    cookie, source = config.resolve_cookie()
    checks = {
        "python": {"ok": sys.version_info[:2] >= MIN_PYTHON, "version": platform.python_version()},
        "home": {"ok": config.home().is_dir(), "path": str(config.home())},
        "cookie": {"ok": source is not None, "source": COOKIE_SOURCES.get(source) if source else None},
        "nyt": None if args.offline else check_nyt(cookie),
        "database": db_status(),
        "sync": sync_status(),
    }
    live = checks["nyt"]
    code = EXIT_OK
    if not checks["python"]["ok"] or (live and live["error"]):
        code = EXIT_ERROR
    if live and live["cookie_accepted"] is False:
        code = EXIT_COOKIE
    if args.json:
        print(json.dumps({"version": __version__, "exit_code": code, "checks": checks}, indent=2))
        return code

    print(f"GridIQ {__version__}")
    print(f"  Python     {checks['python']['version']}" + ("" if checks["python"]["ok"] else "  (needs 3.9+)"))
    print(f"  Data       {checks['home']['path']}" + ("" if checks["home"]["ok"] else "  (not created yet)"))
    print("  Cookie     " + (f"found in {checks['cookie']['source']}" if source else "not found"))
    if live:
        if live["cookie_accepted"]:
            print("  NYT        puzzle list and solve data both working; cookie accepted")
        elif live["cookie_accepted"] is False:
            print(f"  NYT        cookie rejected. {live['error']}")
        elif live["error"]:
            print(f"  NYT        problem: {live['error']}")
        else:
            print("  NYT        puzzle list working; add a cookie to check solve data")
    db = checks["database"]
    if not db["ok"] and "schema" not in db:
        print("  Database   not created yet")
    else:
        print(f"  Database   schema v{db['schema']}")
        for kind, info in db.get("types", {}).items():
            if info["solves"]:
                print(f"    {kind:<6} {info['solves']} solves ({info['clean']} clean), {info['first']} to {info['last']}")
            else:
                print(f"    {kind:<6} no solves yet")
    status = checks["sync"]
    print(f"  Last sync  {status['last_sync'] or 'never'}")
    unfinished = [t for t, done in status["backfill_complete"].items() if not done]
    if db["ok"] and unfinished:
        print(f"  History    backfill not finished for: {', '.join(unfinished)} (run sync to continue)")
    return code


def cmd_store_cookie(args: argparse.Namespace) -> int:
    """Run by the user in their own terminal: one hidden paste, stored, then checked with NYT."""
    if not sys.stdin.isatty():
        print("Run this yourself in a terminal window; it reads the cookie from a hidden prompt.", file=sys.stderr)
        return EXIT_USAGE
    value = config.clean_cookie_input(getpass.getpass("Paste your NYT-S cookie and press Return (nothing will show): "))
    if value is None:
        print("That doesn't look like an NYT-S cookie value. Copy the whole Value and try again.", file=sys.stderr)
        return EXIT_ERROR
    try:
        source = config.store_cookie(value)
    except OSError as error:
        print(str(error), file=sys.stderr)
        return EXIT_ERROR
    print(f"Saved in {COOKIE_SOURCES[source]}. Checking it with NYT…")
    live = check_nyt(value)
    if live["cookie_accepted"]:
        print("NYT accepted it. You can go back to Claude.")
        return EXIT_OK
    print(live["error"] or "Couldn't check it.", file=sys.stderr)
    return EXIT_COOKIE if live["cookie_accepted"] is False else EXIT_ERROR


def cmd_sync(args: argparse.Namespace) -> int:
    cookie, source = config.resolve_cookie()
    if cookie is None:
        print(str(nyt.NotAuthenticated()), file=sys.stderr)
        return EXIT_COOKIE
    config.ensure_home()
    conn = store.open_db(config.db_path())
    state = config.load_state()
    stream = sys.stderr if args.json else sys.stdout
    log = (lambda message: None) if args.quiet else (lambda message: print(message, file=stream, flush=True))
    syncer = sync.Syncer(conn, make_client(cookie), state, config.save_state, date.today(), log=log)
    types = sync.PUZZLE_TYPES if args.type == "all" else (args.type,)
    code, message = EXIT_OK, None
    try:
        syncer.run(types, full=args.full)
    except (nyt.SessionExpired, nyt.NotAuthenticated) as error:
        code, message = EXIT_COOKIE, str(error)
    except nyt.NetworkError as error:
        code, message = EXIT_ERROR, f"{error}. Progress is saved; run sync again to continue."
    except KeyboardInterrupt:
        code, message = EXIT_ERROR, "Stopped. Progress is saved; run sync again to continue."
    totals = store.summary(conn)
    conn.close()
    summary = syncer.summary
    if code == EXIT_OK and summary.errors:
        code = EXIT_ERROR
    if args.json:
        print(json.dumps({
            "exit_code": code, "message": message, "added": summary.added, "updated": summary.updated,
            "errors": summary.error_messages, "windows": summary.windows, "requests": summary.requests,
            "seconds": round(summary.seconds, 1), "modes": summary.modes, "totals": totals,
        }, indent=2))
    else:
        print(summary.line(), flush=True)
        for kind, info in totals.items():
            if info["solves"]:
                print(f"{kind}: {info['solves']} solves ({info['clean']} clean), {info['first']} to {info['last']}")
        if message:
            print(message, file=sys.stderr)
    return code


def iso_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a YYYY-MM-DD date")


def add_analysis_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--type", choices=["daily", "mini", "all"], default="all")
    clean = parser.add_mutually_exclusive_group()
    clean.add_argument("--clean-only", dest="clean_only", action="store_true", default=True, help="(default)")
    clean.add_argument("--include-assisted", dest="clean_only", action="store_false")
    parser.add_argument("--range", default="all", help="all, 12m or a year such as 2025 (trends, constructors, distributions, patterns)")
    parser.add_argument("--date", type=iso_date, help="YYYY-MM-DD (report-card, weekly; default: the latest)")
    parser.add_argument("--name", dest="name_filter", help="One constructor's page (constructors)")
    parser.add_argument("--min-solves", type=int, help="Fewest solves to list a constructor (default 5, or 2 for a short history)")


def open_for_reading():
    """The database, read-only; None (with a message) if there isn't one this version can read."""
    path = config.db_path()
    if not path.is_file():
        print("No crossword data yet. Run /gridiq:setup.", file=sys.stderr)
        return None
    conn = store.connect(path, read_only=True)
    version = store.schema_version(conn)
    if version < store.SCHEMA_VERSION:  # the plugin was updated since the last sync
        conn.close()
        store.open_db(path).close()
        conn = store.connect(path, read_only=True)
    elif version > store.SCHEMA_VERSION:
        conn.close()
        print("The database was made by a newer version of GridIQ. Update the plugin.", file=sys.stderr)
        return None
    return conn


def run_analysis(args: argparse.Namespace, conn) -> dict:
    types = sync.PUZZLE_TYPES if args.type == "all" else (args.type,)
    return analyses.run(conn, args.name_of_analysis, types, args.clean_only, date.today(), args.range, args.date,
                        args.name_filter, args.min_solves)


def cmd_analyze(args: argparse.Namespace) -> int:
    conn = open_for_reading()
    if conn is None:
        return EXIT_ERROR
    try:
        envelope = run_analysis(args, conn)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return EXIT_USAGE
    finally:
        conn.close()
    if args.json:
        print(json.dumps(envelope, indent=2, ensure_ascii=False))
        return EXIT_OK
    for line in envelope["summary"]:
        print(f"- {line}")
    print(f"\n{'Clean solves only' if args.clean_only else 'All solves'}. Data through {envelope['data_through']}.")
    return EXIT_OK


def cmd_query(args: argparse.Namespace) -> int:
    conn = open_for_reading()
    if conn is None:
        return EXIT_ERROR
    try:
        columns, rows, more = store.read_only_query(conn, args.sql, max(1, args.limit))
    except store.QueryError as error:
        print(f"Query refused: {error}", file=sys.stderr)
        return EXIT_USAGE
    finally:
        conn.close()
    if args.json:
        print(json.dumps({"columns": columns, "rows": rows, "truncated": more}, ensure_ascii=False))
        return EXIT_OK
    print(" | ".join(columns))
    for row in rows:
        print(" | ".join("" if v is None else f"{v:.2f}" if isinstance(v, float) else str(v) for v in row))
    print(f"({len(rows)} row{'' if len(rows) == 1 else 's'}{'; more not shown, raise --limit or aggregate' if more else ''})")
    return EXIT_OK


def cmd_hide(args: argparse.Namespace) -> int:
    if not config.db_path().is_file():
        print("No crossword data yet. Run /gridiq:setup.", file=sys.stderr)
        return EXIT_ERROR
    conn = store.open_db(config.db_path())
    try:
        changed = store.set_hidden(conn, args.type, args.date.isoformat(), not args.undo, args.reason,
                                   int(datetime.now().timestamp()))
    finally:
        conn.close()
    if not changed:
        print(f"No {args.type} solve stored for {args.date}.", file=sys.stderr)
        return EXIT_ERROR
    print(f"{'Showing' if args.undo else 'Hidden'}: {args.type} {args.date}.")
    return EXIT_OK


def take_images(path: Path, envelope: dict) -> list:
    """One PNG per puzzle type beside the dashboard, since a picture can't switch tabs."""
    from dashboard import render, snapshot

    images = []
    for kind, result in envelope["results"].items():
        image = path.with_name(f"{path.stem}-{kind}.png")
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / "page.html"
            page.write_text(render.render({**envelope, "results": {kind: result}}), encoding="utf-8")
            snapshot.take(page, image)
        images.append(image)
    return images


def cmd_save_link(args: argparse.Namespace) -> int:
    if not args.forget and not re.fullmatch(r"https://claude\.ai/[\w./-]+", args.url or ""):
        print("Give the artifact's https://claude.ai/ link, or --forget.", file=sys.stderr)
        return EXIT_USAGE
    config.save_artifact_link(args.name_of_analysis, None if args.forget else args.url)
    print(f"{'Forgot' if args.forget else 'Saved'} the {args.name_of_analysis} link.")
    return EXIT_OK


def cmd_publishing(args: argparse.Namespace) -> int:
    config.save_publishing(args.choice == "on")
    print("Reports can be published as private artifacts." if args.choice == "on" else "Reports stay on this computer.")
    return EXIT_OK


def cmd_render(args: argparse.Namespace) -> int:
    from dashboard import render, snapshot

    conn = open_for_reading()
    if conn is None:
        return EXIT_ERROR
    try:
        envelope = run_analysis(args, conn)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return EXIT_USAGE
    finally:
        conn.close()
    path = args.out or config.dashboards_dir() / f"{args.name_of_analysis}.html"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(render.render(envelope), encoding="utf-8")
    path.chmod(0o600)
    for line in envelope["summary"]:
        print(f"- {line}")
    print(f"\nDashboard: {path}")
    print(f"Title: {render.page_title(args.name_of_analysis)}")
    allowed = config.publishing()
    print(f"Publishing: {'not decided, ask first' if allowed is None else 'on' if allowed else 'off, keep it on this computer'}")
    link = config.artifact_link(args.name_of_analysis)
    if link and allowed:
        print(f"Artifact to update: {link}")
    if args.image:
        try:
            for image in take_images(path, envelope):
                print(f"Image: {image}")
        except snapshot.SnapshotError as error:
            print(f"No image: {error}", file=sys.stderr)
            return EXIT_ERROR
    if args.open:
        webbrowser.open(path.resolve().as_uri())
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cli.py", description="GridIQ for Claude.")
    parser.add_argument("--version", action="version", version=f"GridIQ {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="Check Python, data folder, cookie and database.")
    doctor.add_argument("--json", action="store_true")
    doctor.add_argument("--offline", action="store_true", help="Skip the live NYT check.")
    doctor.set_defaults(func=cmd_doctor)

    cookie_cmd = sub.add_parser("store-cookie", help="Store your NYT cookie (run it yourself, in a terminal).")
    cookie_cmd.set_defaults(func=cmd_store_cookie)

    sync_cmd = sub.add_parser("sync", help="Download new solves (backfill on first run).")
    sync_cmd.add_argument("--type", choices=["daily", "mini", "all"], default="all")
    sync_cmd.add_argument("--full", action="store_true", help="Re-scan the whole history for gaps.")
    sync_cmd.add_argument("--quiet", action="store_true", help="Only print the summary.")
    sync_cmd.add_argument("--json", action="store_true", help="Print the result as JSON (progress goes to stderr).")
    sync_cmd.set_defaults(func=cmd_sync)

    analyze = sub.add_parser("analyze", help="Run a scripted analysis.")
    analyze.add_argument("name_of_analysis", metavar="name", choices=ANALYSES)
    add_analysis_flags(analyze)
    analyze.add_argument("--json", action="store_true")
    analyze.set_defaults(func=cmd_analyze)

    hide = sub.add_parser("hide", help="Hide a solve from all statistics (it still counts for streaks).")
    hide.add_argument("date", type=iso_date, help="YYYY-MM-DD")
    hide.add_argument("--type", choices=["daily", "mini"], default="daily")
    hide.add_argument("--reason")
    hide.add_argument("--undo", action="store_true", help="Show the solve again.")
    hide.set_defaults(func=cmd_hide)

    query = sub.add_parser("query", help="Run a read-only SELECT against the database.")
    query.add_argument("sql")
    query.add_argument("--limit", type=int, default=200, help="Most rows to print (default 200)")
    query.add_argument("--json", action="store_true")
    query.set_defaults(func=cmd_query)

    render = sub.add_parser("render", help="Render a dashboard HTML file.")
    render.add_argument("name_of_analysis", metavar="name", choices=ANALYSES)
    add_analysis_flags(render)
    render.add_argument("--out", type=Path, help="Where to save it (default: the dashboards folder)")
    render.add_argument("--open", action="store_true", help="Open it in the browser")
    render.add_argument("--image", action="store_true", help="Also save a PNG per puzzle type (needs Chrome, Edge, Brave or Chromium)")
    render.set_defaults(func=cmd_render)

    publishing = sub.add_parser("publishing", help="Remember whether reports may go to claude.ai as private artifacts.")
    publishing.add_argument("choice", choices=["on", "off"])
    publishing.set_defaults(func=cmd_publishing)

    link = sub.add_parser("save-link", help="Remember where a dashboard is published, so the next one updates it.")
    link.add_argument("name_of_analysis", metavar="name", choices=ANALYSES)
    link.add_argument("url", nargs="?")
    link.add_argument("--forget", action="store_true")
    link.set_defaults(func=cmd_save_link)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
