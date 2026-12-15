"""Older databases are upgraded in place, from the raw data they already hold."""
import io
import json
import os
import sqlite3
import unittest
from contextlib import redirect_stdout
from unittest import mock

from tests.helpers import Library, d
from gridiq import nyt, store
import cli

RAW = {"user_id": 12345, "game_data": {"firstSolve": 600, "firstSolveDate": "2024-05-02T07:15:00-04:00"}}


class MigrationTests(unittest.TestCase):
    def old_database(self, path):
        """A schema v1 database with one solve, as version 1.0.0's first builds wrote it."""
        conn = sqlite3.connect(str(path))
        conn.executescript(store._MIGRATIONS[1] + "PRAGMA user_version = 1;")
        conn.execute("INSERT INTO puzzles VALUES (7, 'daily', '2024-05-01', 4, NULL, NULL)")
        conn.execute("INSERT INTO solves VALUES (7, 1, 600, 1, 0, 0, 0, 'gold', 'games_state', ?, 0, 0)", (json.dumps(RAW),))
        conn.commit()
        conn.close()

    def test_analyze_olderDatabase_upgradesWithoutSync(self):
        lib = Library(self)
        home = lib.path.parent / "home"
        home.mkdir()
        self.old_database(home / "gridiq.db")
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"GRIDIQ_HOME": str(home)}), redirect_stdout(out):
            self.assertEqual(cli.main(["query", "SELECT solved_at FROM v_solves"]), 0)
            self.assertEqual(cli.main(["analyze", "records"]), 0)
        self.assertIn("2024-05-02 07:15:00", out.getvalue())
        raw = sqlite3.connect(str(home / "gridiq.db")).execute("SELECT raw_json FROM solves").fetchone()[0]
        self.assertNotIn("user_id", raw)

    def test_newSolve_dropsAccountId(self):
        lib = Library(self)
        solve = nyt.ParsedSolve(7, "2024-05-01", "daily", 600, None, True, 0, 0, None, None, "games_state", RAW, "2024-05-02 07:15:00")
        with lib.conn:
            store.upsert_solves(lib.conn, [solve], 0)
        raw, solved_at = lib.conn.execute("SELECT raw_json, solved_at FROM solves").fetchone()
        self.assertEqual((json.loads(raw), solved_at), ({"game_data": RAW["game_data"]}, "2024-05-02 07:15:00"))


if __name__ == "__main__":
    unittest.main()
