"""Paths and cookie resolution.

User data lives outside the plugin, in ~/.gridiq (or $GRIDIQ_HOME).
The cookie value is returned only to callers that send it to NYT, and is never printed. It is
written only by `store_cookie`, to the Keychain or an owner-only file.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional, Tuple

KEYCHAIN_SERVICE = "gridiq"
KEYCHAIN_ACCOUNT = "nyt-s"


def home() -> Path:
    """The user-data folder: $GRIDIQ_HOME, else ~/.gridiq."""
    override = os.environ.get("GRIDIQ_HOME")
    return Path(override).expanduser() if override else Path.home() / ".gridiq"


def db_path() -> Path:
    return home() / "gridiq.db"


def config_path() -> Path:
    return home() / "config.json"


def dashboards_dir() -> Path:
    return home() / "dashboards"


def cookie_file() -> Path:
    return home() / "cookie.txt"


def ensure_home() -> Path:
    """Create the user-data folders (owner-only) if they don't exist."""
    root = home()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    dashboards_dir().mkdir(mode=0o700, exist_ok=True)
    return root


def _normalize(raw: str) -> Optional[str]:
    value = raw.strip()
    if value.startswith("NYT-S="):
        value = value[len("NYT-S="):]
    return value or None


def _from_keychain() -> Optional[str]:
    if sys.platform != "darwin":
        return None
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT, "-w"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return _normalize(result.stdout) if result.returncode == 0 else None


def resolve_cookie() -> Tuple[Optional[str], Optional[str]]:
    """Return (value, source) where source is 'env', 'keychain' or 'file'; (None, None) if absent.

    Callers must never print, log or persist the value.
    """
    env = os.environ.get("NYT_S")
    if env and _normalize(env):
        return _normalize(env), "env"
    keychain = _from_keychain()
    if keychain:
        return keychain, "keychain"
    path = cookie_file()
    if path.is_file():
        value = _normalize(path.read_text(encoding="utf-8", errors="replace"))
        if value:
            return value, "file"
    return None, None


# MARK: - Storing the cookie (only ever called by `cli.py store-cookie`, run by the user)

# Printable ASCII without space, double quote or backslash.
_SAFE_VALUE = re.compile(r"[!#-\[\]-~]+")


def clean_cookie_input(raw: str) -> Optional[str]:
    """The pasted value without surrounding space or an `NYT-S=` prefix; None if it can't be a cookie."""
    value = _normalize(raw)
    if value is None or len(value) < 20 or not _SAFE_VALUE.fullmatch(value):
        return None
    return value


def store_cookie(value: str) -> str:
    """Store the cookie: Keychain on macOS, else an owner-only file. Returns the source name.

    The value goes to `security -i` on stdin, so it is never in a process argument list.
    """
    if sys.platform == "darwin":
        command = f'add-generic-password -U -s {KEYCHAIN_SERVICE} -a {KEYCHAIN_ACCOUNT} -w "{value}"\n'
        subprocess.run(["security", "-i"], input=command, capture_output=True, text=True, timeout=30)
        if _from_keychain() == value:
            return "keychain"
        raise OSError("The Keychain didn't save the cookie.")
    ensure_home()
    path = cookie_file()
    descriptor = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(value + "\n")
    os.chmod(path, 0o600)
    return "file"


# MARK: - config.json (sync state and preferences; never the cookie)


def load_state() -> dict:
    """Read ~/.gridiq/config.json; {} if missing or unreadable."""
    import json

    path = config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def publishing() -> Optional[bool]:
    """Whether reports may go to claude.ai as artifacts; None until the user has said."""
    choice = load_state().get("publish_artifacts")
    return choice if isinstance(choice, bool) else None


def save_publishing(allowed: bool) -> None:
    state = load_state()
    state["publish_artifacts"] = allowed
    save_state(state)


def artifact_link(name: str) -> Optional[str]:
    """Where the user's dashboard of this name is published, so it can be updated in place."""
    links = load_state().get("artifacts")
    return links.get(name) if isinstance(links, dict) else None


def save_artifact_link(name: str, url: Optional[str]) -> None:
    """Remember the link; None forgets it."""
    state = load_state()
    links = dict(state.get("artifacts") or {})
    links.pop(name, None)
    if url:
        links[name] = url
    state["artifacts"] = links
    save_state(state)


def save_state(state: dict) -> None:
    """Write config.json atomically (owner-only). Refuses keys that look like a cookie."""
    import json

    def check(value) -> None:
        if isinstance(value, dict):
            for key, inner in value.items():
                if "cookie" in str(key).lower() or str(key).lower() in ("nyt_s", "nyt-s"):
                    raise ValueError("config.json must never hold the NYT cookie")
                check(inner)

    check(state)
    ensure_home()
    path = config_path()
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
