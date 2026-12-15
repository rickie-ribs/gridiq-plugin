"""Parsing, fallback and transport rules."""
import unittest

from tests.helpers import FakeNYT, client_for, d, fixture, state_entry
from gridiq import nyt


def parse_one(listed=(nyt.ListedPuzzle(24144, "2026-06-30", "John Liber"),), **kwargs):
    entry = state_entry(kwargs.pop("puzzle_id", "24144"), kwargs.pop("print_date", "2026-06-30"), **kwargs)
    return nyt.parse_games_state({"states": [entry]}, "daily", listed)


class GamesStateParsingTests(unittest.TestCase):
    def test_parseGameState_completedCleanSolve_mapsAllFields(self):
        solve = parse_one(seconds=649)[0]
        self.assertEqual((solve.puzzle_id, solve.seconds, solve.is_clean, solve.byline, solve.puzzle_type),
                         (24144, 649, True, "John Liber", "daily"))
        self.assertEqual(solve.source, "games_state")

    def test_parseGameState_aidedSolve_isNotClean(self):
        self.assertFalse(parse_one(aid=True)[0].is_clean)

    def test_parseGameState_revealedOrReset_isNotClean(self):
        self.assertFalse(parse_one(revealed_or_reset=True)[0].is_clean)

    def test_parseGameState_incomplete_isExcluded(self):
        self.assertEqual(parse_one(fraction=0.5), [])

    def test_parseGameState_prefersFirstSolveOverPlayTime(self):
        self.assertEqual(parse_one(seconds=300)[0].seconds, 300)  # playTimeSeconds is 320

    def test_parseGameState_noFirstSolve_usesPlayTime(self):
        self.assertEqual(parse_one(firstSolve=0, playTimeSeconds=900)[0].seconds, 900)

    def test_parseGameState_noTime_isSkipped(self):
        self.assertEqual(parse_one(firstSolve=None, playTimeSeconds=0), [])

    def test_parseGameState_missingGameData_isSkipped(self):
        self.assertEqual(nyt.parse_games_state({"states": [{"puzzle_id": "1", "print_date": "2026-06-30"}]}, "daily"), [])

    def test_parseGameState_miniBlueStar_isCleanIgnoresStarColor(self):
        self.assertTrue(parse_one(star="blue")[0].is_clean)

    def test_parseGameState_checkedRevealedCountsMapped(self):
        solve = parse_one(aid=True, checked=[1, 2, 3], revealed=[7])[0]
        self.assertEqual((solve.checks_used, solve.reveals_used), (3, 1))

    def test_parseGameState_invalidPrintDate_isSkipped(self):
        self.assertEqual(parse_one(print_date="not-a-date", listed=()), [])

    def test_parseGameState_wrongPrintDate_usesListedPuzzleById(self):
        # Seen live: games/state dated Mini 23982 2026-05-03; the archive says 2026-04-23.
        listed = [nyt.ListedPuzzle(23982, "2026-04-23", "Ann Byrd"), nyt.ListedPuzzle(23958, "2026-05-03", "Lee Park")]
        solve = parse_one(puzzle_id="23982", print_date="2026-05-03", listed=listed)[0]
        self.assertEqual((solve.print_date, solve.byline), ("2026-04-23", "Ann Byrd"))

    def test_parseGameState_missingStates_raisesDecoding(self):
        with self.assertRaises(nyt.DecodingError):
            nyt.parse_games_state({"error": "x"}, "daily")

    def test_parseGameState_appFixture_parsesEverySolvedPuzzle(self):
        payload = fixture("games_state_daily.json")
        expected = [s for s in payload["states"] if s["game_data"].get("completionFraction") == 1]
        self.assertEqual(len(nyt.parse_games_state(payload, "daily")), len(expected))


class ListParsingTests(unittest.TestCase):
    def test_archive_appFixture_mapsFields(self):
        listed = nyt.parse_archive(fixture("archive_mini.json"))
        self.assertEqual(len(listed), 7)
        self.assertEqual(listed[0].byline, "Sam Ezersky")
        self.assertIsNone(listed[0].solved)

    def test_archive_errorObject_raises(self):
        with self.assertRaises(nyt.DecodingError):
            nyt.parse_archive({"status": "ERROR"})

    def test_v3_dropsMissingIdOrDate_defaultsSolvedFalse(self):
        listed = nyt.parse_legacy_v3({"results": [
            {"puzzle_id": 1, "print_date": "2026-01-01", "author": "A"},
            {"print_date": "2026-01-02"},
            {"puzzle_id": 3, "print_date": "2026-01-03", "solved": True},
        ]})
        self.assertEqual([(p.puzzle_id, p.solved) for p in listed], [(1, False), (3, True)])


class V6ParsingTests(unittest.TestCase):
    puzzle = nyt.ListedPuzzle(99, "2026-06-30", "Ann Byrd")

    def test_v6_solvedFixture_withChecks_isNotClean(self):
        solve = nyt.parse_v6_detail(fixture("v6_detail_solved.json"), self.puzzle, "daily")
        self.assertEqual(solve.seconds, 480)
        self.assertFalse(solve.is_clean)
        self.assertEqual(solve.byline, "Ann Byrd")

    def test_v6_stubFixture_returnsNone(self):
        self.assertIsNone(nyt.parse_v6_detail(fixture("v6_detail_stub.json"), self.puzzle, "daily"))

    def test_v6_missingFirsts_treatedAsClean(self):
        detail = {"calcs": {"solved": True, "secondsSpentSolving": 480}}
        self.assertTrue(nyt.parse_v6_detail(detail, self.puzzle, "daily").is_clean)

    def test_v6_autocheck_isNotClean(self):
        detail = {"calcs": {"solved": True, "secondsSpentSolving": 480}, "firsts": {"autocheck": True}}
        self.assertFalse(nyt.parse_v6_detail(detail, self.puzzle, "daily").is_clean)


class ChunkTests(unittest.TestCase):
    def test_chunks_rangeWithinLimit_returnsSingleChunk(self):
        self.assertEqual(nyt.date_chunks(d(2026, 1, 1), d(2026, 1, 31), 31), [(d(2026, 1, 1), d(2026, 1, 31))])

    def test_chunks_oneDayOverLimit_splitsWithoutDroppingFirstDay(self):
        self.assertEqual(nyt.date_chunks(d(2026, 1, 1), d(2026, 2, 1), 31),
                         [(d(2026, 1, 1), d(2026, 1, 31)), (d(2026, 2, 1), d(2026, 2, 1))])

    def test_chunks_hundredDays_coversRangeContiguously(self):
        chunks = nyt.date_chunks(d(2026, 1, 1), d(2026, 4, 10), 31)
        self.assertEqual(chunks[0][0], d(2026, 1, 1))
        self.assertEqual(chunks[-1][1], d(2026, 4, 10))
        for (_, end), (start, _) in zip(chunks, chunks[1:]):
            self.assertEqual((start - end).days, 1)

    def test_chunks_endBeforeStart_returnsEmpty(self):
        self.assertEqual(nyt.date_chunks(d(2026, 1, 2), d(2026, 1, 1), 31), [])


class FallbackTests(unittest.TestCase):
    def test_fallbackChain_afterFallbackSucceeds_triesItFirstThenRest(self):
        chain = nyt.FallbackChain(["a", "b"])
        self.assertEqual(chain.attempt_order, ["a", "b"])
        chain.record_success("b")
        self.assertEqual(chain.attempt_order, ["b", "a"])
        chain.reset()
        self.assertEqual(chain.attempt_order, ["a", "b"])

    def test_isFallbackEligible_endpointGoneOrChanged_returnsTrue(self):
        for status in (400, 404, 410, 500, 503):
            self.assertTrue(nyt.is_fallback_eligible(nyt.HTTPStatusError(status, "u")))
        self.assertTrue(nyt.is_fallback_eligible(nyt.DecodingError("x")))

    def test_isFallbackEligible_authAndConnectivity_returnsFalse(self):
        for error in (nyt.SessionExpired(), nyt.NotAuthenticated(), nyt.NetworkError("x"), nyt.HTTPStatusError(429, "u")):
            self.assertFalse(nyt.is_fallback_eligible(error))

    def test_solveState_gamesStateGone_fallsBackToV6(self):
        server = FakeNYT(d(2026, 1, 1), {("daily", "2026-06-01"): 700})
        server.state_status = 404
        client = client_for(server)
        listed = client.list_puzzles("daily", d(2026, 6, 1), d(2026, 6, 2))
        solves = client.fetch_solves("daily", listed)
        self.assertEqual([(s.print_date, s.seconds, s.source) for s in solves], [("2026-06-01", 700, "v6")])
        self.assertEqual(client.state_chain.preferred, "legacyV6")


class ClientTests(unittest.TestCase):
    def test_stateRequest_tooManyIds_isHalvedAndRetried(self):
        server = FakeNYT(d(2026, 1, 1), {("daily", f"2026-06-{n:02d}"): 600 for n in range(1, 31)})
        server.max_state_ids = 8
        client = client_for(server)
        listed = client.list_puzzles("daily", d(2026, 6, 1), d(2026, 6, 30))
        self.assertEqual(len(client.fetch_solves("daily", listed)), 30)

    def test_forbidden_raisesSessionExpired_withSpecMessage(self):
        server = FakeNYT(d(2026, 1, 1))
        server.expired = True
        with self.assertRaises(nyt.SessionExpired) as caught:
            client_for(server).fetch_solves("daily", [nyt.ListedPuzzle(1, "2026-06-01")])
        self.assertEqual(str(caught.exception),
                         "Your NYT cookie has expired or is invalid. Refresh it and run /gridiq:sync again.")

    def test_archive_neverSendsCookie(self):
        server = FakeNYT(d(2026, 1, 1))
        client_for(server).list_puzzles("daily", d(2026, 6, 1), d(2026, 6, 2))
        self.assertEqual([has_cookie for _, _, has_cookie in server.calls], [False])

    def test_cookie_otherHost_isRefused(self):
        client = client_for(lambda url, headers: self.fail("request must not be sent"))
        for url in ("https://evil.example/x", "http://www.nytimes.com/x", "https://www.nytimes.com.evil.example/x"):
            with self.assertRaises(nyt.InvalidURL):
                client.get_json(url, with_cookie=True)

    def test_missingCookie_raisesNotAuthenticated(self):
        with self.assertRaises(nyt.NotAuthenticated):
            client_for(FakeNYT(d(2026, 1, 1)), cookie=None).get_json(nyt.BASE + "/x", with_cookie=True)

    def test_serverError_backsOffThenGivesUp(self):
        sleeps = []
        client = client_for(lambda url, headers: (503, b""), sleeps=sleeps)
        with self.assertRaises(nyt.HTTPStatusError):
            client.get_json(nyt.BASE + "/x", with_cookie=False)
        self.assertEqual(sleeps, [2, 4, 8, 16, 32])

    def test_spacing_waitsBetweenRequests(self):
        sleeps, clock = [], iter([0.0, 0.1, 0.1, 5.0, 5.0, 5.0])
        client = nyt.Client(None, transport=lambda u, h: (200, b"[]"), spacing=0.4, sleep=sleeps.append,
                            clock=lambda: next(clock))
        client.get_json(nyt.BASE + "/x", with_cookie=False)
        client.get_json(nyt.BASE + "/x", with_cookie=False)
        self.assertEqual([round(s, 3) for s in sleeps], [0.3])

    def test_errorsAndRepr_neverContainCookie(self):
        client = client_for(lambda url, headers: (404, b""), cookie="s3cr3t")
        self.assertNotIn("s3cr3t", repr(client))
        with self.assertRaises(nyt.NYTError) as caught:
            client.get_json(nyt.BASE + "/x?y=1", with_cookie=True)
        self.assertNotIn("s3cr3t", str(caught.exception))


class LocalTimeTests(unittest.TestCase):
    def test_localTime_offsetText_keepsTheSolversClock(self):
        self.assertEqual(nyt.local_time("2026-12-14T08:58:59-05:00"), "2026-12-14 08:58:59")
        self.assertEqual(nyt.local_time("2026-12-14T08:58:59.123+09:00"), "2026-12-14 08:58:59")

    def test_localTime_utcTextAndUnixSeconds_agree(self):
        self.assertEqual(nyt.local_time("2026-12-14T13:58:59Z"), nyt.local_time(1797256739))

    def test_localTime_junk_isNone(self):
        for value in (None, "", "soon", "2026-99-99T00:00:00Z", 0, -5, {}):
            self.assertIsNone(nyt.local_time(value))
