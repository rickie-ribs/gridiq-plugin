"""End-to-end CLI runs against FakeNYT: exit codes, messages, and cookie secrecy."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from tests.helpers import FakeNYT, client_for, d, iso
from gridiq import config
import cli

SECRET = "s3cr3t-cookie-value"


class CLISyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        home = Path(self.tmp.name) / "home"
        solved = {("daily", iso(date.today() - timedelta(days=n))): 600 + n for n in range(1, 41)}
        self.server = FakeNYT(d(2015, 1, 1), solved)
        for patch in (
            mock.patch.dict(os.environ, {"GRIDIQ_HOME": str(home), "NYT_S": SECRET}),
            mock.patch.object(config, "_from_keychain", return_value=None),
            mock.patch.object(cli, "make_client", lambda cookie: client_for(self.server, cookie=cookie)),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)
        self.home = home

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_sync_firstAndSecondRun_exitZeroAndSecondAddsNothing(self):
        code, out, _ = self.run_cli("sync")
        self.assertEqual(code, 0)
        self.assertIn("+40 solves, 0 updated, 0 errors", out)
        code, out, _ = self.run_cli("sync", "--json", "--quiet")
        self.assertEqual((code, json.loads(out)["added"]), (0, 0))

    def test_saveLink_thenRenderAndSync_linkIsPrintedAndKept(self):
        url = "https://claude.ai/artifact/abc123"
        self.run_cli("sync")
        self.run_cli("publishing", "on")
        self.assertNotIn("Artifact to update", self.run_cli("render", "records")[1])
        self.assertEqual(self.run_cli("save-link", "records", url)[0], 0)
        self.run_cli("sync")
        self.assertIn(f"Artifact to update: {url}", self.run_cli("render", "records")[1])
        self.assertNotIn("Artifact to update", self.run_cli("render", "trends")[1])
        self.run_cli("save-link", "records", "--forget")
        self.assertNotIn("Artifact to update", self.run_cli("render", "records")[1])

    def test_publishing_undecidedThenOffThenOn_renderSaysWhich(self):
        self.run_cli("sync")
        self.run_cli("save-link", "records", "https://claude.ai/artifact/abc123")
        out = self.run_cli("render", "records")[1]
        self.assertIn("Publishing: not decided, ask first", out)
        self.assertNotIn("Artifact to update", out)
        self.run_cli("publishing", "off")
        out = self.run_cli("render", "records")[1]
        self.assertIn("Publishing: off", out)
        self.assertNotIn("Artifact to update", out)
        self.run_cli("publishing", "on")
        self.run_cli("sync")
        out = self.run_cli("render", "records")[1]
        self.assertIn("Publishing: on", out)
        self.assertIn("Artifact to update", out)

    def test_saveLink_otherSite_isRefused(self):
        for url in ("https://example.com/x", "https://claude.ai.example.com/x", "https://claude.ai/a\nb"):
            self.assertEqual(self.run_cli("save-link", "records", url)[0], 2)

    def test_render_imageWithoutBrowser_keepsThePageAndExitsOne(self):
        from dashboard import snapshot
        self.run_cli("sync")
        with mock.patch.object(snapshot, "find_browser", return_value=None):
            code, out, err = self.run_cli("render", "records", "--image")
        self.assertEqual(code, 1)
        self.assertIn("No image:", err)
        self.assertTrue((self.home / "dashboards" / "records.html").is_file())

    def test_sync_expiredCookie_exitsThreeWithExactMessage(self):
        self.server.expired = True
        code, _, err = self.run_cli("sync")
        self.assertEqual(code, 3)
        self.assertIn("Your NYT cookie has expired or is invalid. Refresh it and run /gridiq:sync again.", err)

    def test_sync_noCookie_exitsThreeAndPointsToSetup(self):
        os.environ.pop("NYT_S")
        code, _, err = self.run_cli("sync")
        self.assertEqual(code, 3)
        self.assertIn("/gridiq:setup", err)
        self.assertEqual(self.server.calls, [])

    def test_doctor_liveChecks_reportCookieState(self):
        code, out, _ = self.run_cli("doctor", "--json")
        self.assertEqual((code, json.loads(out)["checks"]["nyt"]["cookie_accepted"]), (0, True))
        self.server.expired = True
        code, out, _ = self.run_cli("doctor")
        self.assertEqual(code, 3)

    def test_cookie_neverAppearsInOutputOrFiles(self):
        outputs = []
        for argv in (["doctor"], ["sync"], ["sync", "--json"], ["doctor", "--json"]):
            _, out, err = self.run_cli(*argv)
            outputs += [out, err]
        self.server.expired = True
        outputs += self.run_cli("sync")[1:]
        self.assertFalse(any(SECRET in text for text in outputs))
        for path in self.home.rglob("*"):
            if path.is_file():
                self.assertNotIn(SECRET.encode(), path.read_bytes(), path.name)

    def test_analyzeQueryHide_beforeAndAfterSync(self):
        for argv in (["analyze", "records"], ["query", "select 1"], ["hide", "2024-01-01"]):
            code, _, err = self.run_cli(*argv)
            self.assertEqual(code, 1)
            self.assertIn("/gridiq:setup", err)
        self.run_cli("sync")
        code, out, _ = self.run_cli("analyze", "records", "--type", "daily", "--json")
        self.assertEqual((code, json.loads(out)["analysis"]), (0, "records"))
        self.assertEqual(self.run_cli("analyze", "trends", "--range", "soon")[0], 2)
        code, out, _ = self.run_cli("query", "select count(*) n from v_solves where is_excluded")
        self.assertEqual((code, out), (0, "n\n0\n(1 row)\n"))
        self.assertEqual(self.run_cli("query", "delete from solves")[0], 2)
        day = iso(date.today() - timedelta(days=1))
        self.assertEqual(self.run_cli("hide", day)[0], 0)
        self.assertIn("\n1\n", self.run_cli("query", "select count(*) n from v_solves where is_excluded")[1])
        self.run_cli("hide", day, "--undo")
        self.assertIn("\n0\n", self.run_cli("query", "select count(*) n from v_solves where is_excluded")[1])

    def test_config_refusesCookieKeys(self):
        with self.assertRaises(ValueError):
            config.save_state({"sync": {"cookie": "x"}})


class StoreCookieTests(unittest.TestCase):
    def test_storeCookie_withoutTerminal_refuses(self):
        err = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO("x")), redirect_stderr(err):
            self.assertEqual(cli.main(["store-cookie"]), 2)

    def test_cleanCookieInput_stripsPrefixAndRejectsJunk(self):
        value = "0^" + "aB3/+=." * 30
        self.assertEqual(config.clean_cookie_input(f" NYT-S={value}\n"), value)
        for bad in ("", "short", value + '"; rm', "a b" * 20, "x" * 30 + "\\"):
            self.assertIsNone(config.clean_cookie_input(bad))

    def test_storeCookie_nonMac_writesOwnerOnlyFile(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"GRIDIQ_HOME": tmp}), mock.patch.object(config.sys, "platform", "linux"):
            os.environ.pop("NYT_S", None)
            self.assertEqual(config.store_cookie("v" * 40), "file")
            self.assertEqual(config.cookie_file().stat().st_mode & 0o777, 0o600)
            self.assertEqual(config.resolve_cookie(), ("v" * 40, "file"))

    def test_storeCookie_mac_sendsValueOnStdinNotArguments(self):
        with mock.patch.object(config.sys, "platform", "darwin"), \
                mock.patch.object(config.subprocess, "run") as run, \
                mock.patch.object(config, "_from_keychain", return_value="v" * 40):
            self.assertEqual(config.store_cookie("v" * 40), "keychain")
        args, kwargs = run.call_args
        self.assertNotIn("v" * 40, " ".join(args[0]))
        self.assertIn("v" * 40, kwargs["input"])
