"""Takes a picture of a rendered dashboard with a Chromium browser already on this computer, if there is one."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

WIDTH, MAX_HEIGHT = 1000, 8000
_MAC = ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium")
_WINDOWS = ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe")
_COMMANDS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge")


class SnapshotError(Exception):
    pass


def find_browser() -> Optional[str]:
    if sys.platform == "darwin":
        candidates = [Path(f"/Applications/{name}.app/Contents/MacOS/{name}") for name in _MAC]
    elif sys.platform == "win32":
        roots = [os.environ.get(key) for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        candidates = [Path(root) / name for name in _WINDOWS for root in roots if root]
    else:
        candidates = []
    for path in candidates:
        if path.is_file():
            return str(path)
    return next((found for found in map(shutil.which, _COMMANDS) if found), None)


def page_height(dom: str) -> int:
    """The height the page's script recorded on <html>, kept within bounds."""
    match = re.search(r'<html[^>]*\bdata-height="(\d+)"', dom)
    if not match:
        raise SnapshotError("The browser didn't draw the dashboard.")
    return min(int(match.group(1)), MAX_HEIGHT)


def _run(browser: str, profile: str, page: Path, height: int, *extra: str) -> str:
    command: List[str] = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
                          "--disable-background-networking", "--disable-sync", f"--user-data-dir={profile}",
                          f"--window-size={WIDTH},{height}", *extra, page.resolve().as_uri()]
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise SnapshotError(f"The browser couldn't take the picture ({type(error).__name__}).")


def take(page: Path, image: Path) -> None:
    """Write a PNG of the whole page. Uses a throwaway browser profile, never the user's own."""
    browser = find_browser()
    if browser is None:
        raise SnapshotError("No Chrome, Edge, Brave or Chromium found to take the picture with.")
    folder = tempfile.mkdtemp()
    try:
        shot = Path(folder) / "shot.png"
        profile = str(Path(folder) / "profile")
        height = page_height(_run(browser, profile, page, 900, "--dump-dom"))
        _run(browser, profile, page, height, "--force-device-scale-factor=2", f"--screenshot={shot}")
        if not shot.is_file():
            raise SnapshotError("The browser didn't save the picture.")
        shutil.copyfile(shot, image)
    finally:
        shutil.rmtree(folder, ignore_errors=True)  # the browser may still be letting go of its profile
    image.chmod(0o600)
