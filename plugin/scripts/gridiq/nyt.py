"""Every NYT network call lives here.

Follows the GridIQ app's sync rules:
- the same endpoints and limits
- the cookie goes only to www.nytimes.com, and 401/403 means the session expired
- the same fallback chain, and the same errors that trigger it
- the same reading of a solve's time, checks and reveals

The transport is injectable so tests replay recorded responses without a network.
The cookie value is only ever placed in a request header; it is never logged or raised.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import __version__

HOST = "www.nytimes.com"
BASE = f"https://{HOST}"

# The same values as the app.
GAME_TYPES = {
    "daily": {"listName": "crossword_daily", "stateName": "crossword_daily", "legacyPublishType": "daily"},
    "mini": {"listName": "crossword_mini", "stateName": "crossword_mini", "legacyPublishType": "mini"},
}
ARCHIVE_URL = BASE + "/svc/games/v1/archive/{listName}/{start}/{end}"
ARCHIVE_MAX_DAYS = 31
LEGACY_V3_URL = (
    BASE + "/svc/crosswords/v3/puzzles.json?publish_type={legacyPublishType}"
    "&sort_order=asc&sort_by=print_date&date_start={start}&date_end={end}"
)
LEGACY_V3_MAX_DAYS = 100
GAMES_STATE_URL = BASE + "/svc/games/state/{stateName}/latests?puzzle_ids={ids}"
GAMES_STATE_CHUNK = 30
LEGACY_V6_URL = BASE + "/svc/crosswords/v6/game/{puzzleId}.json"

LIST_ORDER = ("archive", "legacyV3")
STATE_ORDER = ("gamesState", "legacyV6")

REQUEST_SPACING_S = 0.4
MAX_RETRIES = 5
TIMEOUT_S = 30
USER_AGENT = f"GridIQ-Plugin/{__version__}"

EXPIRED_MESSAGE = "Your NYT cookie has expired or is invalid. Refresh it and run /gridiq:sync again."


# MARK: - Errors


class NYTError(Exception):
    """Base class. Messages never contain the cookie."""


class NotAuthenticated(NYTError):
    def __init__(self) -> None:
        super().__init__("No NYT cookie found. Run /gridiq:setup to store one.")


class SessionExpired(NYTError):
    def __init__(self) -> None:
        super().__init__(EXPIRED_MESSAGE)


class HTTPStatusError(NYTError):
    def __init__(self, status: int, url: str) -> None:
        super().__init__(f"NYT returned HTTP {status} for {_redact(url)}")
        self.status = status


class DecodingError(NYTError):
    """The response no longer has the shape this code expects."""


class NetworkError(NYTError):
    pass


class InvalidURL(NYTError):
    pass


def is_fallback_eligible(error: BaseException) -> bool:
    """Port of `FallbackChain.isFallbackEligible`: the endpoint changed, so another may work."""
    if isinstance(error, HTTPStatusError):
        return error.status in (400, 404, 410) or 500 <= error.status <= 599
    return isinstance(error, (DecodingError, InvalidURL))


def _redact(url: str) -> str:
    """URLs carry puzzle ids, never the cookie; strip the query anyway to keep messages short."""
    return url.split("?", 1)[0]


# MARK: - Models


@dataclass(frozen=True)
class ListedPuzzle:
    """Source-independent puzzle list entry."""

    puzzle_id: int
    print_date: str
    byline: Optional[str] = None
    editor: Optional[str] = None
    solved: Optional[bool] = None  # None when the source has no solved flag (archive)


@dataclass
class ParsedSolve:
    """A completed solve, plus the raw entry it came from."""

    puzzle_id: int
    print_date: str
    puzzle_type: str
    seconds: int
    byline: Optional[str]
    is_clean: bool
    checks_used: int
    reveals_used: int
    autocheck: Optional[bool]
    star: Optional[str]
    source: str
    raw: Dict[str, Any] = field(repr=False, default_factory=dict)
    solved_at: Optional[str] = None  # when it was first finished, local time


# MARK: - Parsing


def _valid_date(text: Any) -> bool:
    if not isinstance(text, str):
        return False
    try:
        date.fromisoformat(text)
        return True
    except ValueError:
        return False


def parse_archive(payload: Any) -> List[ListedPuzzle]:
    """`svc/games/v1/archive` → listed puzzles. An error object or a missing field is a decoding error."""
    if not isinstance(payload, list):
        raise DecodingError("archive response is not a list")
    listed = []
    for item in payload:
        if not isinstance(item, dict) or not isinstance(item.get("id"), int) or not _valid_date(item.get("print_date")):
            raise DecodingError("archive entry is missing id or print_date")
        listed.append(
            ListedPuzzle(
                puzzle_id=item["id"],
                print_date=item["print_date"],
                byline=item.get("byline") or None,
                editor=item.get("editor") or None,
            )
        )
    return listed


def parse_legacy_v3(payload: Any) -> List[ListedPuzzle]:
    """Legacy `v3/puzzles.json`. Entries without id or print date are dropped; solved defaults to False."""
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise DecodingError("v3 response has no results list")
    listed = []
    for item in payload["results"]:
        if not isinstance(item, dict):
            continue
        pid, printed = item.get("puzzle_id"), item.get("print_date")
        if not isinstance(pid, int) or not isinstance(printed, str):
            continue
        listed.append(
            ListedPuzzle(
                puzzle_id=pid,
                print_date=printed,
                byline=item.get("author") or None,
                editor=item.get("editor") or None,
                solved=bool(item.get("solved", False)),
            )
        )
    return listed


def game_data_seconds(data: Dict[str, Any]) -> Optional[int]:
    """`GameData.solveSeconds`: `firstSolve` (time to first completion), else `playTimeSeconds`."""
    for key in ("firstSolve", "playTimeSeconds"):
        value = data.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            return int(value)
    return None


def game_data_is_clean(data: Dict[str, Any]) -> bool:
    """`GameData.isClean`: neither first-solve aid flag set. Star colour is not used."""
    return not data.get("firstSolveUsedAid") and not data.get("firstSolveRevealedOrReset")


def local_time(value: Any) -> Optional[str]:
    """NYT's first-solve time as `YYYY-MM-DD HH:MM:SS` in the solver's local time.

    `firstSolveDate` is ISO text that carries the solver's own UTC offset, so its wall-clock time is
    kept. UTC text ("…Z") and v6's Unix seconds have no offset and use this computer's time zone.
    """
    try:
        if isinstance(value, str) and len(value) >= 19:
            stamp = datetime.fromisoformat(value[:19])
            if value.endswith("Z"):
                stamp = stamp.replace(tzinfo=timezone.utc).astimezone()
        elif isinstance(value, (int, float)) and value > 0:
            stamp = datetime.fromtimestamp(value)
        else:
            return None
    except (ValueError, OverflowError, OSError):
        return None
    return stamp.strftime("%Y-%m-%d %H:%M:%S")


def parse_games_state(payload: Any, puzzle_type: str, listed: Iterable[ListedPuzzle] = ()) -> List[ParsedSolve]:
    """`games/state/{type}/latests` → completed solves. Unsolved puzzles are absent from `states`.

    Differs from the app, which matches on the state's `print_date`: NYT sometimes returns the
    wrong date there (Mini 23982), which would overwrite another day's solve. States are matched
    to the listed puzzle by id, and the list's date and byline are used.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("states"), list):
        raise DecodingError("games/state response has no states list")
    by_id = {p.puzzle_id: p for p in listed}
    solves = []
    for state in payload["states"]:
        if not isinstance(state, dict):
            continue
        data = state.get("game_data")
        try:
            pid = int(state.get("puzzle_id"))
        except (TypeError, ValueError):
            continue
        puzzle = by_id.get(pid)
        printed = puzzle.print_date if puzzle else state.get("print_date")
        if not isinstance(data, dict) or not _valid_date(printed):
            continue
        if data.get("completionFraction") != 1:
            continue
        seconds = game_data_seconds(data)
        if seconds is None:
            continue
        checked, revealed = data.get("checked"), data.get("revealed")
        autocheck = data.get("isAutocheckEnabled")
        solves.append(
            ParsedSolve(
                puzzle_id=pid,
                print_date=printed,
                puzzle_type=puzzle_type,
                seconds=seconds,
                byline=puzzle.byline if puzzle else None,
                is_clean=game_data_is_clean(data),
                checks_used=len(checked) if isinstance(checked, list) else 0,
                reveals_used=len(revealed) if isinstance(revealed, list) else 0,
                autocheck=autocheck if isinstance(autocheck, bool) else None,
                star=data.get("star") or None,
                source="games_state",
                raw=state,
                solved_at=local_time(data.get("firstSolveDate")),
            )
        )
    return solves


def firsts_used_hints(firsts: Optional[Dict[str, Any]]) -> bool:
    """`FirstsData.hasUsedHints`: any check, reveal or autocheck."""
    if not isinstance(firsts, dict):
        return False
    return (firsts.get("checked") or 0) > 0 or (firsts.get("revealed") or 0) > 0 or bool(firsts.get("autocheck"))


def parse_v6_detail(payload: Any, puzzle: ListedPuzzle, puzzle_type: str) -> Optional[ParsedSolve]:
    """Legacy `v6/game/{id}.json` (fallback). None unless solved with a positive time.

    `firsts.checked` / `firsts.revealed` hold the time of the first check/reveal, not a count,
    so they are stored as 1/0.
    """
    if not isinstance(payload, dict):
        raise DecodingError("v6 detail is not an object")
    calcs = payload.get("calcs") if isinstance(payload.get("calcs"), dict) else {}
    seconds = calcs.get("secondsSpentSolving")
    if calcs.get("solved") is not True or not isinstance(seconds, int) or seconds <= 0:
        return None
    if not _valid_date(puzzle.print_date):
        return None
    firsts = payload.get("firsts") if isinstance(payload.get("firsts"), dict) else None
    autocheck = firsts.get("autocheck") if firsts else None
    return ParsedSolve(
        puzzle_id=puzzle.puzzle_id,
        print_date=puzzle.print_date,
        puzzle_type=puzzle_type,
        seconds=seconds,
        byline=puzzle.byline,
        is_clean=not firsts_used_hints(firsts),
        checks_used=1 if firsts and (firsts.get("checked") or 0) > 0 else 0,
        reveals_used=1 if firsts and (firsts.get("revealed") or 0) > 0 else 0,
        autocheck=bool(autocheck) if autocheck is not None else None,
        star=None,
        source="v6",
        solved_at=local_time(firsts.get("solved")) if firsts else None,
        raw=payload,
    )


# MARK: - Date ranges


def date_chunks(start: date, end: date, max_days: int) -> List[Tuple[date, date]]:
    """Inclusive `start..end` as consecutive inclusive chunks of ≤ max_days, oldest first."""
    if max_days <= 0:
        raise ValueError("max_days must be positive")
    chunks = []
    chunk_start = start
    while chunk_start <= end:
        chunk_end = min(chunk_start + timedelta(days=max_days - 1), end)
        chunks.append((chunk_start, chunk_end))
        chunk_start = chunk_end + timedelta(days=1)
    return chunks


# MARK: - Fallback chain


class FallbackChain:
    """Ordered interchangeable strategies; the last one that worked is tried first."""

    def __init__(self, order: Sequence[str]) -> None:
        self.order = list(order)
        self.preferred: Optional[str] = None

    @property
    def attempt_order(self) -> List[str]:
        if self.preferred is None or self.preferred not in self.order:
            return list(self.order)
        return [self.preferred] + [s for s in self.order if s != self.preferred]

    def record_success(self, strategy: str) -> None:
        self.preferred = strategy

    def reset(self) -> None:
        self.preferred = None


# MARK: - Transport

# A transport takes (url, headers) and returns (status, body bytes).
Transport = Callable[[str, Dict[str, str]], Tuple[int, bytes]]


def urllib_transport(url: str, headers: Dict[str, str]) -> Tuple[int, bytes]:
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except (urllib.error.URLError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise NetworkError(f"Couldn't reach {HOST}: {reason}") from None


# MARK: - Client


class Client:
    """NYT client with the app's fallback chains, polite spacing and backoff."""

    def __init__(
        self,
        cookie: Optional[str],
        transport: Optional[Transport] = None,
        spacing: float = REQUEST_SPACING_S,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        max_retries: int = MAX_RETRIES,
    ) -> None:
        self._cookie = cookie
        self._transport = transport or urllib_transport
        self._spacing = spacing
        self._sleep = sleep
        self._clock = clock
        self._max_retries = max_retries
        self._last_request: Optional[float] = None
        self.list_chain = FallbackChain(LIST_ORDER)
        self.state_chain = FallbackChain(STATE_ORDER)
        self.requests = 0
        self.log: Callable[[str], None] = lambda message: None

    def __repr__(self) -> str:  # never show the cookie
        return f"Client(cookie={'set' if self._cookie else 'missing'})"

    # -- HTTP --

    def _wait_for_spacing(self) -> None:
        if self._last_request is not None and self._spacing > 0:
            remaining = self._spacing - (self._clock() - self._last_request)
            if remaining > 0:
                self._sleep(remaining)

    def get_json(self, url: str, with_cookie: bool) -> Any:
        parsed = urllib.parse.urlsplit(url)
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if with_cookie:
            if parsed.scheme != "https" or (parsed.hostname or "").lower() != HOST:
                raise InvalidURL(f"Refusing to send the NYT cookie to {parsed.hostname}")
            if not self._cookie:
                raise NotAuthenticated()
            headers["Cookie"] = f"NYT-S={self._cookie}"

        attempt = 0
        while True:
            self._wait_for_spacing()
            self._last_request = self._clock()
            self.requests += 1
            status, body = self._transport(url, headers)
            if 200 <= status <= 299:
                try:
                    return json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    raise DecodingError(f"{_redact(url)} did not return JSON") from None
            if status in (401, 403):
                raise SessionExpired()
            if (status == 429 or 500 <= status <= 599) and attempt < self._max_retries:
                wait = 2.0 * (2 ** attempt)
                self.log(f"  HTTP {status}; retrying in {wait:.0f}s")
                self._sleep(wait)
                attempt += 1
                continue
            raise HTTPStatusError(status, url)

    # -- Fallback runner (SyncService.firstSuccess) --

    def _first_success(self, chain: FallbackChain, stage: str, attempt: Callable[[str], Any]) -> Any:
        last_error: NYTError = DecodingError(f"no {stage} strategy available")
        for strategy in chain.attempt_order:
            try:
                value = attempt(strategy)
            except NYTError as error:
                if not is_fallback_eligible(error):
                    raise
                self.log(f"  {stage} via {strategy} failed ({error}); trying next method")
                last_error = error
                continue
            if chain.preferred != strategy and chain.preferred is not None:
                self.log(f"  {stage} method: {strategy}")
            chain.record_success(strategy)
            return value
        raise last_error

    # -- Puzzle list --

    def list_puzzles(self, puzzle_type: str, start: date, end: date) -> List[ListedPuzzle]:
        names = GAME_TYPES[puzzle_type]

        def attempt(strategy: str) -> List[ListedPuzzle]:
            listed: List[ListedPuzzle] = []
            if strategy == "archive":
                for lo, hi in date_chunks(start, end, ARCHIVE_MAX_DAYS):
                    url = ARCHIVE_URL.format(listName=names["listName"], start=lo.isoformat(), end=hi.isoformat())
                    listed += parse_archive(self.get_json(url, with_cookie=False))
            elif strategy == "legacyV3":
                for lo, hi in date_chunks(start, end, LEGACY_V3_MAX_DAYS):
                    url = LEGACY_V3_URL.format(
                        legacyPublishType=names["legacyPublishType"], start=lo.isoformat(), end=hi.isoformat()
                    )
                    listed += parse_legacy_v3(self.get_json(url, with_cookie=True))
            else:
                raise InvalidURL(f"unknown list strategy {strategy}")
            return listed

        return self._first_success(self.list_chain, "list", attempt)

    # -- Solve state --

    def _games_state_chunks(self, puzzle_type: str, ids: List[int]) -> List[Any]:
        """`fetchInChunks`: ≤ 30 ids per call; a chunk rejected with 400 is halved and retried."""
        state_name = GAME_TYPES[puzzle_type]["stateName"]
        pending = [ids[i:i + GAMES_STATE_CHUNK] for i in range(0, len(ids), GAMES_STATE_CHUNK)]
        payloads = []
        while pending:
            chunk = pending.pop(0)
            url = GAMES_STATE_URL.format(stateName=state_name, ids=",".join(str(i) for i in chunk))
            try:
                payloads.append(self.get_json(url, with_cookie=True))
            except HTTPStatusError as error:
                if error.status != 400 or len(chunk) <= 1:
                    raise
                mid = len(chunk) // 2
                self.log(f"  state request rejected {len(chunk)} ids; retrying as {mid} + {len(chunk) - mid}")
                pending[0:0] = [chunk[:mid], chunk[mid:]]
        return payloads

    def fetch_solves(self, puzzle_type: str, puzzles: Iterable[ListedPuzzle]) -> List[ParsedSolve]:
        puzzles = list(puzzles)
        if not puzzles:
            return []

        def attempt(strategy: str) -> List[ParsedSolve]:
            if strategy == "gamesState":
                solves: List[ParsedSolve] = []
                for payload in self._games_state_chunks(puzzle_type, [p.puzzle_id for p in puzzles]):
                    solves += parse_games_state(payload, puzzle_type, puzzles)
                return solves
            if strategy == "legacyV6":
                solves = []
                for puzzle in puzzles:
                    payload = self.get_json(LEGACY_V6_URL.format(puzzleId=puzzle.puzzle_id), with_cookie=True)
                    solve = parse_v6_detail(payload, puzzle, puzzle_type)
                    if solve:
                        solves.append(solve)
                return solves
            raise InvalidURL(f"unknown state strategy {strategy}")

        return self._first_success(self.state_chain, "state", attempt)
