import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from tests import _path  # noqa: F401
from gridiq import config
import cli

SECRET = "s3cr3t-cookie-value"


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"GRIDIQ_HOME": self.tmp.name}, clear=False)
        self.env.start()
        os.environ.pop("NYT_S", None)
        self.keychain = mock.patch.object(config, "_from_keychain", return_value=None)
        self.keychain.start()

    def tearDown(self):
        self.keychain.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_home_withOverride_usesEnvironmentPath(self):
        self.assertEqual(str(config.home()), self.tmp.name)

    def test_resolveCookie_nothingStored_returnsNone(self):
        self.assertEqual(config.resolve_cookie(), (None, None))

    def test_resolveCookie_envWithPrefix_stripsPrefix(self):
        with mock.patch.dict(os.environ, {"NYT_S": f"NYT-S={SECRET}\n"}):
            self.assertEqual(config.resolve_cookie(), (SECRET, "env"))

    def test_resolveCookie_keychainBeatsFile(self):
        config.cookie_file().write_text("from-file")
        with mock.patch.object(config, "_from_keychain", return_value="from-keychain"):
            self.assertEqual(config.resolve_cookie(), ("from-keychain", "keychain"))

    def test_resolveCookie_fileOnly_readsFile(self):
        config.cookie_file().write_text(f"  {SECRET}  \n")
        self.assertEqual(config.resolve_cookie(), (SECRET, "file"))

    def test_resolveCookie_emptyFile_returnsNone(self):
        config.cookie_file().write_text("\n")
        self.assertEqual(config.resolve_cookie(), (None, None))

    def test_doctor_cookiePresent_neverPrintsValue(self):
        with mock.patch.dict(os.environ, {"NYT_S": SECRET}):
            for flags in (["--offline"], ["--offline", "--json"]):
                out = io.StringIO()
                with redirect_stdout(out):
                    code = cli.main(["doctor", *flags])
                self.assertEqual(code, 0)
                self.assertNotIn(SECRET, out.getvalue())
                self.assertIn("NYT_S", out.getvalue())


if __name__ == "__main__":
    unittest.main()
