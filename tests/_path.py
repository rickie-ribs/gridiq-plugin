"""Puts plugin/scripts on sys.path so tests can import gridiq and cli."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "plugin" / "scripts"
FIXTURES = ROOT / "tests" / "fixtures"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def _blocked_transport(url, headers):
    raise AssertionError(f"tests must not touch the network: {url}")


from gridiq import nyt as _nyt  # noqa: E402

_nyt.urllib_transport = _blocked_transport
