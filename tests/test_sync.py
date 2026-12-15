"""Sync windowing, stop rules, resume, repair and storage, replayed against FakeNYT."""
import json
import unittest
from datetime import timedelta

from tests.helpers import FakeNYT, client_for, d, iso
from gridiq import nyt, store, sync

TODAY = d(2026, 12, 14)


def listed(*days, solved=None):
    return [nyt.ListedPuzzle(i, day, None, None, solved) for i, day in enumerate(days)]


class PlanningTests(unittest.TestCase):
    """Which dates and windows to fetch, with the app's cases."""

    def test_puzzlesToFetch_unknownSolved_fetchesAllUnstored(self):
        out = sync.puzzles_to_fetch(listed("2026-01-01", "2026-01-02"), {"2026-01-01"}, set())
        self.assertEqual([p.print_date for p in out], ["2026-01-02"])

    def test_puzzlesToFetch_knownSolved_fetchesOnlySolvedUnstored(self):
        puzzles = listed("2026-01-01", solved=True) + listed("2026-01-02", solved=False)
        self.assertEqual([p.print_date for p in sync.puzzles_to_fetch(puzzles, set(), set())], ["2026-01-01"])

    def test_puzzlesToFetch_todayAlwaysFetched_evenIfStoredOrUnsolved(self):
        puzzles = listed("2026-01-01", solved=False)
        self.assertEqual(len(sync.puzzles_to_fetch(puzzles, {"2026-01-01"}, {"2026-01-01"})), 1)

    def test_counts_storedPlusParsed_countsSolvedAndNew(self):
        puzzles = listed("2026-01-01", "2026-01-02", "2026-01-03")
        self.assertEqual(sync.window_counts(puzzles, {"2026-01-01"}, {"2026-01-02"}, set()), (2, 1))

    def test_counts_todayParsed_countsSolvedButNotNew(self):
        puzzles = listed("2026-01-01")
        self.assertEqual(sync.window_counts(puzzles, set(), {"2026-01-01"}, {"2026-01-01"}), (1, 0))

    def test_counts_listSolvedButNoState_countsNewNotSolved(self):
        self.assertEqual(sync.window_counts(listed("2026-01-01", solved=True), set(), set(), set()), (0, 1))

    def test_counts_storedOutsideWindow_ignored(self):
        self.assertEqual(sync.window_counts(listed("2026-01-01"), {"2025-01-01"}, set(), set()), (0, 0))


class SyncFlowTests(unittest.TestCase):
    def setUp(self):
        self.conn = store.connect(__import__("pathlib").Path(":memory:"))
        store.migrate(self.conn)
        self.state = {}
        self.saves = 0
        self.lines = []
        # Daily solved every day for 200 days ending yesterday; minis every third day.
        self.solved = {}
        for n in range(1, 201):
            day = iso(TODAY - timedelta(days=n))
            self.solved[("daily", day)] = 500 + n
            if n % 3 == 0:
                self.solved[("mini", day)] = 40 + n
        self.server = FakeNYT(d(2015, 1, 1), self.solved)

    def tearDown(self):
        self.conn.close()

    def _save(self, state):
        self.saves += 1
        self.state = json.loads(json.dumps(state))  # what config.json would hold

    def syncer(self, server=None, today=TODAY):
        return sync.Syncer(self.conn, client_for(server or self.server), json.loads(json.dumps(self.state)),
                           self._save, today, log=self.lines.append, now=lambda: 1_765_700_000)

    def solves(self, kind):
        return store.summary(self.conn)[kind]["solves"]

    def test_backfill_walksUntilThreeEmptyWindows_storesEverySolve(self):
        summary = self.syncer().run()
        self.assertEqual((self.solves("daily"), self.solves("mini")), (200, 66))
        self.assertEqual(summary.added, 266)
        self.assertTrue(self.state["sync"]["daily"]["backfill_complete"])
        # 200 solved days span 7 windows (the last one partly), then 3 empty ones.
        daily_windows = self.conn.execute("SELECT COUNT(*) FROM sync_log WHERE puzzle_type='daily'").fetchone()[0]
        self.assertEqual(daily_windows, 10)

    def test_backfill_shortBreak_doesNotTruncateHistory(self):
        # A 70-day gap leaves 2 empty windows at most, so older solves are still reached.
        for n in range(30, 101):
            self.solved.pop(("daily", iso(TODAY - timedelta(days=n))), None)
        self.syncer(FakeNYT(d(2015, 1, 1), self.solved)).run(["daily"])
        self.assertEqual(self.solves("daily"), 200 - 71)

    def test_backfill_interrupted_resumesWhereItStopped(self):
        self.server.fail_after = 7
        with self.assertRaises(nyt.NetworkError):
            self.syncer().run(["daily"])
        partial = self.solves("daily")
        self.assertGreater(partial, 0)
        self.assertLess(partial, 200)
        cursor = self.state["sync"]["daily"]["cursor"]

        self.server.fail_after = None
        self.server.calls.clear()
        self.syncer().run(["daily"])
        self.assertEqual(self.solves("daily"), 200)
        self.assertNotIn("cursor", self.state["sync"]["daily"])
        first_archive = [url for kind, url, _ in self.server.calls if kind == "archive"]
        # The resume checks the newest window, then continues from the saved position.
        self.assertTrue(any(url.endswith(cursor) for url in first_archive))
        self.assertLessEqual(len(first_archive), 9)

    def test_secondSync_nothingNew_addsZeroRowsWithFewRequests(self):
        self.syncer().run()
        self.server.calls.clear()
        summary = self.syncer().run()
        self.assertEqual((summary.added, summary.updated, summary.errors), (0, 0, 0))
        self.assertEqual(summary.modes, {"daily": "incremental", "mini": "incremental"})
        # Per type: one incremental window + a 60-day repair (2 archive calls), few state calls.
        self.assertLessEqual(len(self.server.calls), 14)

    def test_incremental_newSolves_addedAndStopsAtFirstWindowWithoutNew(self):
        self.syncer().run(["daily"])
        self.solved[("daily", "2026-12-14")] = 444
        self.solved[("daily", "2026-12-15")] = 555
        summary = self.syncer(today=d(2026, 12, 15)).run(["daily"])
        self.assertEqual(summary.added, 2)
        self.assertEqual(self.solves("daily"), 202)

    def test_repair_lateSolveWithin60Days_isPickedUp(self):
        late = iso(TODAY - timedelta(days=45))
        self.solved.pop(("daily", late))
        self.syncer().run(["daily"])
        self.assertEqual(self.solves("daily"), 199)
        self.solved[("daily", late)] = 999
        self.syncer().run(["daily"])
        self.assertEqual(self.solves("daily"), 200)

    def test_todaysPuzzle_resolvedLater_isUpdatedNotDuplicated(self):
        self.solved[("daily", iso(TODAY))] = 700
        self.syncer().run(["daily"])
        self.solved[("daily", iso(TODAY))] = 650
        summary = self.syncer().run(["daily"])
        self.assertEqual((summary.added, summary.updated), (0, 1))
        row = self.conn.execute("SELECT seconds FROM v_solves WHERE print_date=?", (iso(TODAY),)).fetchone()
        self.assertEqual(row["seconds"], 650)

    def test_expiredCookie_raisesSessionExpired_andKeepsProgress(self):
        self.server.expired = True
        with self.assertRaises(nyt.SessionExpired):
            self.syncer().run()
        self.assertEqual(self.solves("daily"), 0)

    def test_archiveGone_recordsErrorAndLeavesBackfillResumable(self):
        self.server.archive_status = 404  # v3 is 404 in FakeNYT too
        summary = self.syncer().run(["daily"])
        self.assertEqual(summary.errors, 1)
        self.assertFalse(self.state["sync"]["daily"].get("backfill_complete", False))
        self.assertNotIn("last_sync", self.state)

    def test_storedRows_keepRawJsonConstructorsAndWeekday(self):
        self.syncer().run(["daily"])
        row = self.conn.execute("SELECT s.raw_json, p.weekday, p.print_date FROM solves s JOIN puzzles p USING (puzzle_id) "
                                "ORDER BY p.print_date DESC LIMIT 1").fetchone()
        self.assertEqual(json.loads(row["raw_json"])["game_data"]["firstSolve"], 501)
        self.assertEqual((row["print_date"], row["weekday"]), ("2026-12-13", 1))  # Sunday
        names = [r[0] for r in self.conn.execute(
            "SELECT name FROM puzzle_constructors c JOIN puzzles p USING (puzzle_id) WHERE p.print_date='2026-12-13' ORDER BY position")]
        self.assertEqual(names, ["Ann Byrd", "Lee Park"])


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.conn = store.connect(__import__("pathlib").Path(":memory:"))
        store.migrate(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_migrate_twice_isIdempotent(self):
        self.assertEqual(store.migrate(self.conn), store.SCHEMA_VERSION)

    def test_migrate_newerDatabase_refuses(self):
        self.conn.execute("PRAGMA user_version = 99")
        with self.assertRaises(RuntimeError):
            store.migrate(self.conn)

    def test_upsertPuzzle_missingByline_keepsKnownOne(self):
        store.upsert_puzzle(self.conn, "daily", 1, "2026-06-30", "Ann Byrd", "Will Shortz")
        store.upsert_puzzle(self.conn, "daily", 1, "2026-06-30")
        row = self.conn.execute("SELECT byline, editor FROM puzzles").fetchone()
        self.assertEqual(tuple(row), ("Ann Byrd", "Will Shortz"))

    def test_upsertPuzzle_newIdForUnsolvedDate_replacesStaleRow(self):
        store.upsert_puzzle(self.conn, "daily", 1, "2026-06-30", "Ann Byrd")
        self.assertEqual(store.upsert_puzzle(self.conn, "daily", 2, "2026-06-30", "Ann Byrd"), 2)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM puzzles").fetchone()[0], 1)

    def test_upsertPuzzle_newIdForSolvedDate_keepsStoredPuzzle(self):
        solve = nyt.ParsedSolve(1, "2026-06-30", "daily", 600, "Ann Byrd", True, 0, 0, False, "gold", "games_state", {})
        store.upsert_solves(self.conn, [solve], 1)
        self.assertEqual(store.upsert_puzzle(self.conn, "daily", 2, "2026-06-30"), 1)


if __name__ == "__main__":
    unittest.main()
