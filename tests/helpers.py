"""Shared test helpers: date shorthand, fixtures, and a fake NYT server used as a transport."""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from tests._path import FIXTURES  # noqa: F401  (also puts plugin/scripts on sys.path)
from gridiq import nyt


def d(year: int, month: int, day: int) -> date:
    return date(year, month, day)


def iso(day: date) -> str:
    return day.isoformat()


def fixture(name: str):
    return json.loads((FIXTURES / name).read_text())


def state_entry(puzzle_id, print_date, seconds=600, aid=False, revealed_or_reset=False, fraction=1, **extra):
    data = {
        "firstSolve": seconds,
        "playTimeSeconds": seconds + 20,
        "completionFraction": fraction,
        "firstSolveUsedAid": aid,
        "firstSolveRevealedOrReset": revealed_or_reset,
        "isAutocheckEnabled": False,
        "checked": [],
        "revealed": [],
        "star": "gold",
    }
    data.update(extra)
    return {"puzzle_id": str(puzzle_id), "print_date": print_date, "game": "crossword", "game_data": data}


class FakeNYT:
    """Simulates the archive and games/state endpoints (plus v3/v6) for `nyt.Client`.

    `solved` maps (puzzle_type, iso date) → solve seconds. Every date from `first` on has a puzzle.
    """

    def __init__(self, first: date, solved=None):
        self.first = first
        self.solved = solved if solved is not None else {}  # shared, so tests can add solves later
        self.calls = []  # (kind, url, has_cookie)
        self.expired = False
        self.max_state_ids = 31
        self.archive_status = None      # force a status for archive calls
        self.state_status = None        # force a status for games/state calls
        self.fail_after = None          # raise NetworkError after this many calls

    @staticmethod
    def puzzle_id(kind: str, day: date) -> int:
        return (day - date(2000, 1, 1)).days * 2 + (1 if kind == "mini" else 0)

    def _by_id(self, kind: str, pid: int) -> date:
        return date(2000, 1, 1) + timedelta(days=(pid - (1 if kind == "mini" else 0)) // 2)

    def count(self, kind: str) -> int:
        return sum(1 for k, _, _ in self.calls if k == kind)

    def __call__(self, url, headers):
        if self.fail_after is not None and len(self.calls) >= self.fail_after:
            raise nyt.NetworkError("Couldn't reach www.nytimes.com: simulated drop")
        has_cookie = "Cookie" in headers
        archive = re.search(r"/svc/games/v1/archive/crossword_(daily|mini)/([\d-]+)/([\d-]+)$", url)
        if archive:
            self.calls.append(("archive", url, has_cookie))
            if self.archive_status:
                return self.archive_status, b'{"status":"ERROR"}'
            kind, lo, hi = archive.group(1), date.fromisoformat(archive.group(2)), date.fromisoformat(archive.group(3))
            if (hi - lo).days + 1 > 31:
                return 400, b'{"status":"ERROR"}'
            items, day = [], lo
            while day <= hi:
                if day >= self.first:
                    items.append({"id": self.puzzle_id(kind, day), "print_date": iso(day),
                                  "byline": "Ann Byrd and Lee Park", "editor": "Will Shortz"})
                day += timedelta(days=1)
            return 200, json.dumps(items).encode()
        state = re.search(r"/svc/games/state/crossword_(daily|mini)/latests\?puzzle_ids=([\d,]+)$", url)
        if state:
            self.calls.append(("state", url, has_cookie))
            if self.expired or not has_cookie:
                return 403, b'{"error":"forbidden"}'
            if self.state_status:
                return self.state_status, b"{}"
            kind, ids = state.group(1), [int(x) for x in state.group(2).split(",")]
            if len(ids) > self.max_state_ids:
                return 400, b'{"error":"too many"}'
            states = []
            for pid in ids:
                day = self._by_id(kind, pid)
                seconds = self.solved.get((kind, iso(day)))
                if seconds:
                    states.append(state_entry(pid, iso(day), seconds))
            return 200, json.dumps({"states": states, "user_id": 1}).encode()
        v6 = re.search(r"/svc/crosswords/v6/game/(\d+)\.json$", url)
        if v6:
            self.calls.append(("v6", url, has_cookie))
            pid = int(v6.group(1))
            kind = "mini" if pid % 2 else "daily"
            seconds = self.solved.get((kind, iso(self._by_id(kind, pid))))
            body = {"calcs": {"solved": True, "secondsSpentSolving": seconds, "percentFilled": 100}, "firsts": {}} \
                if seconds else {"calcs": {"eligible": True}}
            return 200, json.dumps(body).encode()
        self.calls.append(("other", url, has_cookie))
        return 404, b"{}"


def client_for(server, cookie="test-cookie", **kwargs) -> nyt.Client:
    sleeps = kwargs.pop("sleeps", [])
    return nyt.Client(cookie, transport=server, spacing=0, sleep=sleeps.append, **kwargs)


def make_solve(day: date, seconds: int, **kwargs):
    """Port of TestSolveFactory.makeSolve."""
    from gridiq.metrics import Solve

    return Solve(day=day, seconds=seconds, **kwargs)


def plus(day: date, days: int) -> date:
    return day + timedelta(days=days)


class Library:
    """A temporary database filled with solves through the store's own upserts."""

    def __init__(self, case):
        import tempfile
        from pathlib import Path
        from gridiq import store

        folder = tempfile.TemporaryDirectory()
        case.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "gridiq.db"
        self.conn = store.open_db(self.path)
        case.addCleanup(self.conn.close)

    def add(self, day: date, seconds: int, clean: bool = True, byline: str = "Ann Byrd", puzzle_type: str = "daily",
            solved_at: str = None, cells: dict = None):
        from gridiq import store

        pid = FakeNYT.puzzle_id(puzzle_type, day)
        solve = nyt.ParsedSolve(puzzle_id=pid, print_date=iso(day), puzzle_type=puzzle_type, seconds=seconds,
                                byline=byline, is_clean=clean, checks_used=0 if clean else 1, reveals_used=0,
                                autocheck=False, star="gold" if clean else None, source="games_state",
                                solved_at=solved_at, raw={"game_data": {"cells": cells}} if cells else {})
        with self.conn:
            store.upsert_solves(self.conn, [solve], 0)

    def fill(self, first: date, days: int, puzzle_type: str = "daily"):
        """Varied but fixed times: slower later in the week, some assisted, four constructors."""
        people = ["Ann Byrd", "Lee Park", "Ann Byrd and Cal Diaz", "Dot Evans"]
        for i in range(days):
            day = first + timedelta(days=i)
            self.add(day, 300 + 100 * day.weekday() + (i * 37) % 90, clean=i % 11 != 5,
                     byline=people[i % 4], puzzle_type=puzzle_type)
