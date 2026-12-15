"""Dashboards: one self-contained file, safe against markup in bylines, for every analysis."""
import html
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import Library, d
from gridiq import analyses
from dashboard import render, snapshot

TODAY = d(2024, 5, 1)
OVERVIEW = ["report-card", "weekly", "records", "trends", "constructors"]


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.lib = Library(self)

    def page(self, name, **kwargs):
        return render.render(analyses.run(self.lib.conn, name, ("daily", "mini"), True, TODAY, **kwargs))

    def data(self, page):
        return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', page, re.S).group(1))

    def test_render_everyAnalysis_fillsEveryMarkerAndSection(self):
        self.lib.fill(d(2024, 3, 4), 59)
        for name in analyses.NAMES:
            page = self.page(name)
            self.assertNotRegex(page, r"__[A-Z_]+__")
            sections = self.data(page)["types"]["daily"]
            self.assertEqual(list(sections), OVERVIEW if name == "overview" else [name])

    def test_render_loadsNothingFromOutside(self):
        self.lib.fill(d(2024, 3, 4), 10)
        self.assertNotRegex(self.page("overview"), r"https?://")

    def test_render_markupInByline_cannotLeaveTheDataBlock(self):
        nasty = "</script><img src=x onerror=alert(1)> __DATA__"
        self.lib.add(TODAY, 600, byline=nasty)
        page = self.page("report-card")
        self.assertNotIn("<img src=x", page)
        self.assertEqual(self.data(page)["types"]["daily"]["report-card"]["tables"]["solve"]["byline"], nasty)

    def test_render_withoutScripts_showsTheFindings(self):
        self.lib.fill(d(2024, 3, 4), 59)
        for name in analyses.NAMES:
            page = self.page(name)
            main = html.unescape(re.search(r'<main id="main">(.*?)</main>', page, re.S).group(1))
            for part in self.data(page)["types"]["daily"].values():
                for line in part["summary"]:
                    self.assertIn(line, main)

    def test_render_withoutScripts_escapesBylines(self):
        nasty = "<img src=x> __DATA__"
        for i in range(20):
            self.lib.add(d(2024, 4, 1 + i), 600 + i * 10, byline=nasty)
            self.lib.add(d(2024, 3, 1 + i), 600 + i * 10, byline="Ann Byrd")
        for name in analyses.NAMES:
            main = re.search(r'<main id="main">(.*?)</main>', self.page(name), re.S).group(1)
            if name == "constructors":
                self.assertIn("&lt;img", main)
            self.assertNotIn("<img", main)
            self.assertNotIn('"params"', main)

    def test_render_noSolves_stillMakesAPage(self):
        for name in analyses.NAMES:
            self.assertIn("No Daily solves yet.", self.page(name))

    def test_render_sameInput_sameBytes(self):
        self.lib.fill(d(2024, 3, 4), 30)
        self.assertEqual(self.page("overview"), self.page("overview"))


    def test_pageTitle_everyAnalysis_saysCrosswordOnce(self):
        for name in analyses.NAMES:
            self.assertEqual(render.page_title(name).lower().count("crossword"), 1)


class SnapshotTests(unittest.TestCase):
    def test_pageHeight_recordedHeight_isReadAndCapped(self):
        self.assertEqual(snapshot.page_height('<html lang="en" data-height="879"><p>'), 879)
        self.assertEqual(snapshot.page_height('<html data-height="99999">'), snapshot.MAX_HEIGHT)

    def test_pageHeight_scriptDidNotRun_raises(self):
        with self.assertRaises(snapshot.SnapshotError):
            snapshot.page_height('<html lang="en"><p data-height="5">')

    def test_take_noBrowser_raisesAndWritesNothing(self):
        image = Path(tempfile.gettempdir()) / "gridiq-never-written.png"
        with mock.patch.object(snapshot, "find_browser", return_value=None):
            with self.assertRaises(snapshot.SnapshotError):
                snapshot.take(Path("page.html"), image)
        self.assertFalse(image.exists())


if __name__ == "__main__":
    unittest.main()
