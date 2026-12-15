"""Sync orchestration, ported from the GridIQ app.

Per puzzle type, windows of 30 days walk backwards from tomorrow:
- **Backfill** (first run): until 3 consecutive windows have no solves. Each window is
  committed and its position saved in config.json, so an interrupted backfill resumes.
- **Incremental**: until the first window with no new solves.
- **Repair**: the last 60 days are re-checked every sync (a silent repair).

Today's and tomorrow's puzzles are always re-fetched, because their state still changes.
"""
from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import store
from .nyt import Client, ListedPuzzle, NetworkError, NYTError, NotAuthenticated, SessionExpired

WINDOW_DAYS = 30
EMPTY_WINDOWS_TO_STOP = 3
REPAIR_RECENT_DAYS = 60
PUZZLE_TYPES = ("daily", "mini")

# MARK: - Planning (pure)


def puzzles_to_fetch(listed: Sequence[ListedPuzzle], stored_dates: Set[str], always_fetch: Set[str]) -> List[ListedPuzzle]:
    """Puzzles whose solve state must be fetched.

    Today/tomorrow always; otherwise dates not stored, and of those only ones the list reports
    solved, or all of them when the list has no solved flag.
    """
    out = []
    for p in listed:
        if p.print_date in always_fetch:
            out.append(p)
        elif p.print_date in stored_dates:
            continue
        elif p.solved is None or p.solved:
            out.append(p)
    return out


def window_counts(
    listed: Sequence[ListedPuzzle], stored_dates: Set[str], parsed_dates: Set[str], always_fetch: Set[str]
) -> Tuple[int, int]:
    """(solved, new) for a window.

    solved: dates in the window already stored or newly parsed.
    new: dates not stored before that are solved now (or listed solved), excluding today/tomorrow.
    """
    listed_dates = {p.print_date for p in listed}
    solved = (stored_dates & listed_dates) | (parsed_dates & listed_dates)
    reported = {p.print_date for p in listed if p.solved is True}
    new = ((parsed_dates | reported) & listed_dates) - stored_dates - always_fetch
    return len(solved), len(new)


# MARK: - Results


@dataclass
class WindowResult:
    puzzle_type: str
    start: date
    end: date
    listed: int
    fetched: int
    added: int
    updated: int
    solved: int
    new: int


@dataclass
class SyncSummary:
    added: int = 0
    updated: int = 0
    errors: int = 0
    windows: int = 0
    requests: int = 0
    seconds: float = 0.0
    modes: Dict[str, str] = field(default_factory=dict)
    error_messages: List[str] = field(default_factory=list)

    def line(self) -> str:
        return f"+{self.added} solves, {self.updated} updated, {self.errors} errors, took {self.seconds:.0f}s"


# MARK: - Syncer


class Syncer:
    def __init__(
        self,
        conn: sqlite3.Connection,
        client: Client,
        state: dict,
        save_state: Callable[[dict], None],
        today: date,
        log: Callable[[str], None] = print,
        now: Callable[[], float] = time.time,
        window_days: int = WINDOW_DAYS,
        empty_windows_to_stop: int = EMPTY_WINDOWS_TO_STOP,
        repair_recent_days: int = REPAIR_RECENT_DAYS,
    ) -> None:
        self.conn = conn
        self.client = client
        self.state = state
        self._save = save_state
        self.today = today
        self.log = log
        self.now = now
        self.window_days = window_days
        self.empty_to_stop = empty_windows_to_stop
        self.repair_days = repair_recent_days
        self.run_started = int(now())
        self.summary = SyncSummary()
        client.log = log

    @property
    def always_fetch(self) -> Set[str]:
        return {self.today.isoformat(), (self.today + timedelta(days=1)).isoformat()}

    def _type_state(self, puzzle_type: str) -> dict:
        return self.state.setdefault("sync", {}).setdefault(puzzle_type, {})

    def _persist(self) -> None:
        self._save(self.state)

    # -- One window (SyncService.syncBatch) --

    def sync_window(self, puzzle_type: str, start: date, end: date, mode: str) -> WindowResult:
        listed = self.client.list_puzzles(puzzle_type, start, end)
        stored = store.solved_dates(self.conn, puzzle_type)
        always = self.always_fetch
        to_fetch = puzzles_to_fetch(listed, stored, always)
        parsed = self.client.fetch_solves(puzzle_type, to_fetch) if to_fetch else []
        stamp = int(self.now())
        with self.conn:
            store.upsert_puzzles(self.conn, puzzle_type, listed)
            added, updated = store.upsert_solves(self.conn, parsed, stamp)
            store.log_window(self.conn, self.run_started, stamp, mode, puzzle_type, (start, end),
                             len(listed), added, updated, 0)
        solved, new = window_counts(listed, stored, {s.print_date for s in parsed}, always)
        result = WindowResult(puzzle_type, start, end, len(listed), len(to_fetch), added, updated, solved, new)
        self.summary.added += added
        self.summary.updated += updated
        self.summary.windows += 1
        self.log(
            f"{puzzle_type:<5} {start} → {end}  {len(listed):>2} listed, {solved:>2} solved"
            + (f", +{added} new" if added else "")
            + (f", {updated} updated" if updated else "")
        )
        return result

    def _record_error(self, puzzle_type: str, mode: str, start: date, end: date, error: NYTError) -> None:
        self.summary.errors += 1
        self.summary.error_messages.append(f"{puzzle_type} {start}→{end}: {error}")
        self.log(f"{puzzle_type:<5} {start} → {end}  error: {error}")
        with self.conn:
            store.log_window(self.conn, self.run_started, int(self.now()), mode, puzzle_type, (start, end),
                             0, 0, 0, 1, str(error))

    # -- Walks --

    def _top_window_end(self) -> date:
        return self.today + timedelta(days=1)

    def backfill(self, puzzle_type: str) -> bool:
        """Walk backwards from the saved cursor (or tomorrow). Returns True when history is complete."""
        st = self._type_state(puzzle_type)
        cursor = date.fromisoformat(st["cursor"]) if st.get("cursor") else self._top_window_end()
        empty = int(st.get("empty_windows", 0))
        while True:
            start = cursor - timedelta(days=self.window_days - 1)
            try:
                result = self.sync_window(puzzle_type, start, cursor, "backfill")
            except (SessionExpired, NotAuthenticated, NetworkError):
                raise
            except NYTError as error:
                self._record_error(puzzle_type, "backfill", start, cursor, error)
                return False
            empty = 0 if result.solved else empty + 1
            cursor = start - timedelta(days=1)
            st["cursor"] = cursor.isoformat()
            st["empty_windows"] = empty
            if result.solved:
                st["oldest_solve_window"] = start.isoformat()
            if empty >= self.empty_to_stop:
                st["backfill_complete"] = True
                st.pop("cursor", None)
                st.pop("empty_windows", None)
                self._persist()
                return True
            self._persist()

    def incremental(self, puzzle_type: str) -> None:
        """Walk backwards from tomorrow until a window has no new solves."""
        end = self._top_window_end()
        while True:
            start = end - timedelta(days=self.window_days - 1)
            try:
                result = self.sync_window(puzzle_type, start, end, "incremental")
            except (SessionExpired, NotAuthenticated, NetworkError):
                raise
            except NYTError as error:
                self._record_error(puzzle_type, "incremental", start, end, error)
                return
            if result.new == 0:
                return
            end = start - timedelta(days=1)

    def repair_recent(self, puzzle_type: str) -> None:
        """Re-check the last 60 days for gaps (Tier-1 silent repair)."""
        start = self.today - timedelta(days=self.repair_days)
        try:
            self.sync_window(puzzle_type, start, self.today, "repair")
        except (SessionExpired, NotAuthenticated, NetworkError):
            raise
        except NYTError as error:
            self._record_error(puzzle_type, "repair", start, self.today, error)

    # -- Entry point --

    def run(self, puzzle_types: Iterable[str] = PUZZLE_TYPES, full: bool = False) -> SyncSummary:
        """Sync each type. SessionExpired / NotAuthenticated / NetworkError propagate (state is saved)."""
        began = time.monotonic()
        try:
            for puzzle_type in puzzle_types:
                st = self._type_state(puzzle_type)
                if full:
                    st.pop("backfill_complete", None)
                    st.pop("cursor", None)
                    st.pop("empty_windows", None)
                if not st.get("backfill_complete"):
                    resuming = bool(st.get("cursor"))
                    self.summary.modes[puzzle_type] = "resume" if resuming else ("full" if full else "backfill")
                    if resuming:
                        self.log(f"{puzzle_type}: resuming backfill from {st['cursor']}")
                        self.incremental(puzzle_type)
                    self.backfill(puzzle_type)
                else:
                    self.summary.modes[puzzle_type] = "incremental"
                    self.incremental(puzzle_type)
                    self.repair_recent(puzzle_type)
                st["last_sync"] = int(self.now())
                self._persist()
            if self.summary.errors == 0:
                self.state["last_sync"] = int(self.now())
        finally:
            self._persist()
            self.summary.requests = self.client.requests
            self.summary.seconds = time.monotonic() - began
        return self.summary
