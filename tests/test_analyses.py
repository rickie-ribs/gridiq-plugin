"""The scripted analyses over a small database: envelope, filters, wording, determinism."""
import json
import re
import unittest

from tests._path import ROOT
from tests.helpers import Library, d
from gridiq import analyses, store

TODAY = d(2024, 5, 1)  # a Wednesday; the library starts on Monday, 2024-03-04


class AnalysesTests(unittest.TestCase):
    def setUp(self):
        self.lib = Library(self)

    def run_one(self, name, types=("daily",), clean=True, today=TODAY, **kwargs):
        return analyses.run(self.lib.conn, name, types, clean, today, generated_at="fixed", **kwargs)

    def test_everyAnalysis_isDeterministicJSONWithSummary(self):
        self.lib.fill(d(2024, 3, 4), 59)
        for name in analyses.NAMES:
            first, second = (json.dumps(self.run_one(name, ("daily", "mini"))) for _ in range(2))
            self.assertEqual(first, second)
            envelope = json.loads(first)
            self.assertTrue(envelope["summary"], name)
            self.assertEqual(envelope["data_through"], "2024-05-01")
            self.assertIn("Mini: No Mini solves yet.", envelope["summary"])

    def test_everyAnalysis_emptyAndSingleSolve_doNotFail(self):
        for name in analyses.NAMES:
            self.assertEqual(self.run_one(name)["summary"], ["No Daily solves yet."])
        self.lib.add(TODAY, 600)
        for name in analyses.NAMES:
            self.assertTrue(self.run_one(name)["summary"], name)

    def test_everyAnalysis_onlyAssistedSolves_doNotFail(self):
        self.lib.add(TODAY, 600, clean=False)
        for name in analyses.NAMES:
            self.run_one(name)

    def test_filters_assistedAndHiddenSolves(self):
        self.lib.add(d(2024, 4, 22), 400)
        self.lib.add(d(2024, 4, 29), 100, clean=False)
        self.lib.add(d(2024, 4, 15), 50)
        store.set_hidden(self.lib.conn, "daily", "2024-04-15", True, None, 0)

        def best(clean):
            return self.run_one("records", clean=clean)["results"]["daily"]["tables"]["overall"]["seconds"]

        self.assertEqual((best(True), best(False)), (400, 100))

    def test_reportCard_assistedSolve_isNeverAPR(self):
        self.lib.add(d(2024, 4, 22), 400)
        self.lib.add(d(2024, 4, 29), 100, clean=False)
        result = self.run_one("report-card")
        self.assertFalse(result["results"]["daily"]["tables"]["pr"]["is_pr"])
        self.assertIn("with help", result["summary"][0])
        self.assertTrue(any("isn't counted among them" in line for line in result["summary"]))

    def test_reportCard_assistedSolveAfterCleanRun_saysTheStreakEnded(self):
        for day in (26, 27, 28):
            self.lib.add(d(2024, 4, day), 500)
        self.lib.add(d(2024, 4, 29), 500, clean=False)
        self.assertIn("It ended a clean streak of 3 days.", self.run_one("report-card")["summary"])

    def test_reportCard_unknownDate_saysSo(self):
        self.lib.add(d(2024, 4, 22), 400)
        self.assertEqual(self.run_one("report-card", day=d(2024, 4, 23))["summary"],
                         ["No solve stored for Tuesday, Apr 23, 2024."])

    def test_records_hiddenSolve_keepsStreak(self):
        for day in (29, 30):
            self.lib.add(d(2024, 4, day), 500)
        self.lib.add(TODAY, 9000)
        store.set_hidden(self.lib.conn, "daily", "2024-05-01", True, "timer", 0)
        self.assertEqual(self.run_one("records")["results"]["daily"]["tables"]["streak_clean"]["current"], 3)

    def test_trends_range_limitsSolves(self):
        self.lib.add(d(2023, 5, 3), 900)
        self.lib.add(TODAY, 600)
        totals = self.run_one("trends", range_text="2024")["results"]["daily"]["tables"]["totals"]
        self.assertEqual((totals["solves"], totals["average"]), (1, 600))
        with self.assertRaises(ValueError):
            self.run_one("trends", range_text="soon")

    def test_constructors_name_matchesPartAndListsAmbiguous(self):
        self.lib.add(d(2024, 4, 22), 400, byline="Ann Byrd")
        self.lib.add(d(2024, 4, 29), 600, byline="Ann Byrd and Anna Lee")
        self.assertIn("Ann Byrd: 2 clean solves", self.run_one("constructors", constructor="byrd")["summary"][0])
        self.assertIn("2 constructors match", self.run_one("constructors", constructor="ann")["summary"][0])
        self.assertIn("haven't solved", self.run_one("constructors", constructor="zzz")["summary"][0])


class ExampleQueryTests(unittest.TestCase):
    def test_exampleQueries_allRunAndReturnRows(self):
        text = (ROOT / "plugin/skills/explore/references/example-queries.md").read_text()
        queries = re.findall(r"```sql\n(.*?)```", text, re.S)
        self.assertGreaterEqual(len(queries), 10)
        lib = Library(self)
        lib.fill(d(2024, 3, 4), 59)
        for sql in queries:
            with self.subTest(sql=sql[:60]):
                columns, _, _ = store.read_only_query(lib.conn, sql, 50)
                self.assertTrue(columns)


class QueryTests(unittest.TestCase):
    def setUp(self):
        self.lib = Library(self)
        self.lib.fill(d(2024, 3, 4), 10)

    def test_query_writesAndAdmin_areRefused(self):
        for sql in ("DELETE FROM solves", "UPDATE solves SET seconds = 1", "DROP TABLE solves", "PRAGMA user_version = 9",
                    "ATTACH 'x.db' AS x", "CREATE TABLE t(x)", "WITH x AS (SELECT 1) DELETE FROM solves",
                    "SELECT 1; DELETE FROM solves", "VACUUM", "BEGIN", ""):
            with self.subTest(sql=sql), self.assertRaises(store.QueryError):
                store.read_only_query(self.lib.conn, sql, 10)
        self.assertEqual(store.read_only_query(self.lib.conn, "SELECT count(*) FROM solves", 10)[1], [[10]])

    def test_query_limitAndFunctions(self):
        _, rows, more = store.read_only_query(self.lib.conn, "SELECT seconds FROM solves", 3)
        self.assertEqual((len(rows), more), (3, True))
        _, rows, more = store.read_only_query(
            self.lib.conn, "SELECT day_name(2), mmss(754), median(x) FROM (SELECT 1 x UNION SELECT 2 UNION SELECT 9)", 3)
        self.assertEqual((rows, more), ([["Mon", "12:34", 2.0]], False))


if __name__ == "__main__":
    unittest.main()
