"""SQLite storage: schema, migrations (PRAGMA user_version), upserts and read helpers."""
from __future__ import annotations

import json
import sqlite3
import statistics
import time
from datetime import date
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from .metrics import DAY_SHORT, apple_weekday, constructors_from_byline, format_solve_time, name_key
from .nyt import ListedPuzzle, ParsedSolve, local_time

SCHEMA_VERSION = 3

_MIGRATIONS = {
    1: """
    CREATE TABLE puzzles (
      puzzle_id    INTEGER PRIMARY KEY,
      puzzle_type  TEXT NOT NULL CHECK (puzzle_type IN ('daily','mini')),
      print_date   TEXT NOT NULL,
      weekday      INTEGER NOT NULL CHECK (weekday BETWEEN 1 AND 7),
      byline       TEXT,
      editor       TEXT,
      UNIQUE (puzzle_type, print_date)
    );
    CREATE TABLE puzzle_constructors (
      puzzle_id  INTEGER NOT NULL REFERENCES puzzles(puzzle_id) ON DELETE CASCADE,
      position   INTEGER NOT NULL,
      name       TEXT NOT NULL,
      name_key   TEXT NOT NULL,
      PRIMARY KEY (puzzle_id, name_key)
    );
    CREATE INDEX idx_puzzle_constructors_key ON puzzle_constructors(name_key);
    CREATE TABLE solves (
      puzzle_id     INTEGER PRIMARY KEY REFERENCES puzzles(puzzle_id),
      completed     INTEGER NOT NULL DEFAULT 1,
      seconds       INTEGER NOT NULL CHECK (seconds > 0),
      is_clean      INTEGER NOT NULL,
      checks_used   INTEGER NOT NULL DEFAULT 0,
      reveals_used  INTEGER NOT NULL DEFAULT 0,
      autocheck     INTEGER,
      star          TEXT,
      source        TEXT NOT NULL CHECK (source IN ('games_state','v6')),
      raw_json      TEXT NOT NULL,
      first_synced_at INTEGER NOT NULL,
      fetched_at    INTEGER NOT NULL
    );
    CREATE TABLE exclusions (
      puzzle_id  INTEGER PRIMARY KEY REFERENCES puzzles(puzzle_id),
      reason     TEXT,
      added_at   INTEGER NOT NULL
    );
    CREATE TABLE sync_log (
      id            INTEGER PRIMARY KEY,
      run_started_at INTEGER NOT NULL,
      logged_at     INTEGER NOT NULL,
      mode          TEXT NOT NULL,
      puzzle_type   TEXT NOT NULL,
      window_start  TEXT NOT NULL,
      window_end    TEXT NOT NULL,
      listed        INTEGER NOT NULL,
      added         INTEGER NOT NULL,
      updated       INTEGER NOT NULL,
      errors        INTEGER NOT NULL,
      note          TEXT
    );
    CREATE VIEW v_solves AS
      SELECT p.puzzle_id, p.puzzle_type, p.print_date, p.weekday, p.byline, p.editor,
             s.completed, s.seconds, s.is_clean, s.checks_used, s.reveals_used, s.autocheck, s.star,
             s.source, s.fetched_at,
             (e.puzzle_id IS NOT NULL) AS is_excluded
      FROM puzzles p
      JOIN solves s USING (puzzle_id)
      LEFT JOIN exclusions e USING (puzzle_id);
    """,
    # NYT repeats the account id in every state entry; nothing needs it.
    2: """
    UPDATE solves SET raw_json = json_remove(raw_json, '$.user_id');
    """,
    # solved_at: when the puzzle was first finished, filled from the raw data already stored.
    3: """
    ALTER TABLE solves ADD COLUMN solved_at TEXT;
    UPDATE solves SET solved_at = local_time(coalesce(json_extract(raw_json, '$.game_data.firstSolveDate'),
                                                      json_extract(raw_json, '$.firsts.solved')));
    DROP VIEW v_solves;
    CREATE VIEW v_solves AS
      SELECT p.puzzle_id, p.puzzle_type, p.print_date, p.weekday, p.byline, p.editor,
             s.completed, s.seconds, s.is_clean, s.checks_used, s.reveals_used, s.autocheck, s.star,
             s.solved_at, s.source, s.fetched_at,
             (e.puzzle_id IS NOT NULL) AS is_excluded
      FROM puzzles p
      JOIN solves s USING (puzzle_id)
      LEFT JOIN exclusions e USING (puzzle_id);
    """,
}


def connect(path: Path, read_only: bool = False) -> sqlite3.Connection:
    if read_only:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path))
        # One self-contained file: it can be copied elsewhere and opened read-only.
        conn.execute("PRAGMA journal_mode=DELETE")
        if path.is_file():
            path.chmod(0o600)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations in order. Returns the resulting version."""
    version = schema_version(conn)
    if version > SCHEMA_VERSION:
        raise RuntimeError(
            f"The database is schema v{version}, newer than this plugin (v{SCHEMA_VERSION}). Update the plugin."
        )
    conn.create_function("local_time", 1, local_time)
    for target in range(version + 1, SCHEMA_VERSION + 1):
        with conn:
            conn.executescript(_MIGRATIONS[target])
            conn.execute(f"PRAGMA user_version = {target}")
    return schema_version(conn)


def open_db(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    migrate(conn)
    return conn


# MARK: - Writes


def _set_constructors(conn: sqlite3.Connection, puzzle_id: int, byline: Optional[str]) -> None:
    conn.execute("DELETE FROM puzzle_constructors WHERE puzzle_id = ?", (puzzle_id,))
    conn.executemany(
        "INSERT INTO puzzle_constructors (puzzle_id, position, name, name_key) VALUES (?, ?, ?, ?)",
        [(puzzle_id, i, n, name_key(n)) for i, n in enumerate(constructors_from_byline(byline))],
    )


def upsert_puzzle(
    conn: sqlite3.Connection, puzzle_type: str, puzzle_id: int, print_date: str,
    byline: Optional[str] = None, editor: Optional[str] = None,
) -> int:
    """Insert or refresh a puzzle; returns the puzzle id stored for (type, date).

    A missing byline/editor never erases a known one. The (type, date) pair is the puzzle's
    identity, as in the app: if NYT lists a different id for a date that already has a solve
    or an exclusion, the stored puzzle is kept; otherwise the stale row is replaced.
    """
    weekday = apple_weekday(date.fromisoformat(print_date))
    other = conn.execute(
        "SELECT puzzle_id FROM puzzles WHERE puzzle_type = ? AND print_date = ? AND puzzle_id != ?",
        (puzzle_type, print_date, puzzle_id),
    ).fetchone()
    if other is not None:
        kept = other["puzzle_id"]
        in_use = conn.execute(
            "SELECT 1 FROM solves WHERE puzzle_id = ? UNION SELECT 1 FROM exclusions WHERE puzzle_id = ?",
            (kept, kept),
        ).fetchone()
        if in_use:
            return kept
        conn.execute("DELETE FROM puzzles WHERE puzzle_id = ?", (kept,))
    existing = conn.execute("SELECT byline FROM puzzles WHERE puzzle_id = ?", (puzzle_id,)).fetchone()
    conn.execute(
        """INSERT INTO puzzles (puzzle_id, puzzle_type, print_date, weekday, byline, editor)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(puzzle_id) DO UPDATE SET
             byline = COALESCE(excluded.byline, puzzles.byline),
             editor = COALESCE(excluded.editor, puzzles.editor)""",
        (puzzle_id, puzzle_type, print_date, weekday, byline, editor),
    )
    if byline and (existing is None or existing["byline"] != byline):
        _set_constructors(conn, puzzle_id, byline)
    return puzzle_id


def upsert_puzzles(conn: sqlite3.Connection, puzzle_type: str, listed: Iterable[ListedPuzzle]) -> None:
    for p in listed:
        upsert_puzzle(conn, puzzle_type, p.puzzle_id, p.print_date, p.byline, p.editor)


def upsert_solves(conn: sqlite3.Connection, solves: Iterable[ParsedSolve], now: int) -> Tuple[int, int]:
    """Insert or update solves (`SyncService.upsertSolve`). Returns (added, updated).

    "Updated" counts only rows whose stored values changed.
    """
    added = updated = 0
    for s in solves:
        puzzle_id = upsert_puzzle(conn, s.puzzle_type, s.puzzle_id, s.print_date, s.byline)
        row = conn.execute(
            "SELECT seconds, is_clean, checks_used, reveals_used, autocheck, star, solved_at FROM solves WHERE puzzle_id = ?",
            (puzzle_id,),
        ).fetchone()
        values = (
            s.seconds, int(s.is_clean), s.checks_used, s.reveals_used,
            None if s.autocheck is None else int(s.autocheck), s.star, s.solved_at,
        )
        raw = json.dumps({k: v for k, v in s.raw.items() if k != "user_id"}, sort_keys=True, separators=(",", ":"))
        if row is None:
            conn.execute(
                """INSERT INTO solves (puzzle_id, completed, seconds, is_clean, checks_used, reveals_used,
                                       autocheck, star, solved_at, source, raw_json, first_synced_at, fetched_at)
                   VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (puzzle_id, *values, s.source, raw, now, now),
            )
            added += 1
        else:
            conn.execute(
                """UPDATE solves SET seconds=?, is_clean=?, checks_used=?, reveals_used=?, autocheck=?, star=?, solved_at=?,
                                     source=?, raw_json=?, fetched_at=? WHERE puzzle_id=?""",
                (*values, s.source, raw, now, puzzle_id),
            )
            if tuple(row) != values:
                updated += 1
    return added, updated


def set_hidden(conn: sqlite3.Connection, puzzle_type: str, print_date: str, hidden: bool,
               reason: Optional[str], now: int) -> bool:
    """The app's "hide this solve". False when there's no such solve."""
    row = conn.execute("SELECT puzzle_id FROM v_solves WHERE puzzle_type = ? AND print_date = ?",
                       (puzzle_type, print_date)).fetchone()
    if row is None:
        return False
    with conn:
        if hidden:
            conn.execute("INSERT OR REPLACE INTO exclusions (puzzle_id, reason, added_at) VALUES (?, ?, ?)",
                         (row["puzzle_id"], reason, now))
        else:
            conn.execute("DELETE FROM exclusions WHERE puzzle_id = ?", (row["puzzle_id"],))
    return True


def log_window(
    conn: sqlite3.Connection, run_started_at: int, now: int, mode: str, puzzle_type: str,
    window: Tuple[date, date], listed: int, added: int, updated: int, errors: int, note: Optional[str] = None,
) -> None:
    conn.execute(
        """INSERT INTO sync_log (run_started_at, logged_at, mode, puzzle_type, window_start, window_end,
                                 listed, added, updated, errors, note)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (run_started_at, now, mode, puzzle_type, window[0].isoformat(), window[1].isoformat(),
         listed, added, updated, errors, note),
    )


# MARK: - Reads


def solved_dates(conn: sqlite3.Connection, puzzle_type: str) -> Set[str]:
    """Print dates with a stored completed solve."""
    rows = conn.execute(
        "SELECT p.print_date FROM solves s JOIN puzzles p USING (puzzle_id) WHERE p.puzzle_type = ?",
        (puzzle_type,),
    )
    return {r[0] for r in rows}


def summary(conn: sqlite3.Connection) -> Dict[str, Dict[str, object]]:
    """Per puzzle type: solve count, clean count, first and last solved date, puzzles listed."""
    out: Dict[str, Dict[str, object]] = {}
    for puzzle_type in ("daily", "mini"):
        row = conn.execute(
            """SELECT COUNT(*) AS solves, COALESCE(SUM(is_clean), 0) AS clean,
                      MIN(print_date) AS first, MAX(print_date) AS last
               FROM v_solves WHERE puzzle_type = ?""",
            (puzzle_type,),
        ).fetchone()
        listed = conn.execute("SELECT COUNT(*) FROM puzzles WHERE puzzle_type = ?", (puzzle_type,)).fetchone()[0]
        out[puzzle_type] = {
            "solves": row["solves"], "clean": row["clean"], "first": row["first"], "last": row["last"],
            "puzzles_listed": listed,
        }
    return out


def recent_puzzles(conn: sqlite3.Connection, puzzle_type: str, limit: int) -> List[ListedPuzzle]:
    rows = conn.execute(
        "SELECT puzzle_id, print_date, byline, editor FROM puzzles WHERE puzzle_type = ? "
        "ORDER BY print_date DESC LIMIT ?",
        (puzzle_type, limit),
    )
    return [ListedPuzzle(r["puzzle_id"], r["print_date"], r["byline"], r["editor"]) for r in rows]


# MARK: - Ad hoc queries


class QueryError(Exception):
    pass


_QUERY_SECONDS = 10
_ALLOWED_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
                    getattr(sqlite3, "SQLITE_RECURSIVE", 33)}


def _authorize(action, first, second, database, trigger) -> int:
    if action not in _ALLOWED_ACTIONS or (action == sqlite3.SQLITE_FUNCTION and second == "load_extension"):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _weekday_name(number: Optional[int]) -> Optional[str]:
    return DAY_SHORT.get(number) if number is not None else None


def _mmss(seconds: Optional[float]) -> Optional[str]:
    return None if seconds is None else format_solve_time(seconds)


class _Median:
    def __init__(self) -> None:
        self.values: List[float] = []

    def step(self, value: Optional[float]) -> None:
        if value is not None:
            self.values.append(value)

    def finalize(self) -> Optional[float]:
        return float(statistics.median(self.values)) if self.values else None


def read_only_query(conn: sqlite3.Connection, sql: str, limit: int) -> Tuple[List[str], List[List[object]], bool]:
    """Run one SELECT. Writes, PRAGMA and ATTACH are refused by SQLite itself (an authorizer on a
    read-only connection), and a query is stopped after 10 seconds.

    Adds day_name(weekday), mmss(seconds) and median(x).
    """
    conn.create_function("day_name", 1, _weekday_name)
    conn.create_function("mmss", 1, _mmss)
    conn.create_aggregate("median", 1, _Median)
    conn.set_authorizer(_authorize)
    deadline = time.monotonic() + _QUERY_SECONDS
    conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
    try:
        cursor = conn.execute(sql)
        if cursor.description is None:
            raise QueryError("only a SELECT can be run here")
        rows = cursor.fetchmany(limit + 1)
    except (sqlite3.Error, sqlite3.Warning, ValueError) as error:
        text = str(error)
        if "not authorized" in text or "prohibited" in text:
            text = "only reading is allowed"
        elif "interrupted" in text:
            text = f"it ran longer than {_QUERY_SECONDS} seconds"
        raise QueryError(text) from None
    finally:
        conn.set_progress_handler(None, 0)
        conn.set_authorizer(None)
    return [c[0] for c in cursor.description], [list(r) for r in rows[:limit]], len(rows) > limit
