"""Averages, percentiles, trends, streaks, PRs, constructor ratings and time formatting: the GridIQ
app's test cases with the same inputs and expected values, plus plugin-only ones."""
import unittest
from datetime import datetime

from tests.helpers import d, make_solve as S, plus
from gridiq import metrics as m

MON, TUE = d(2024, 3, 4), d(2024, 3, 5)
MONDAYS = [plus(MON, 7 * i) for i in range(4)]
TUESDAYS = [plus(TUE, 7 * i) for i in range(4)]


def weekly(times, start=MON):
    return [S(plus(start, 7 * i), t) for i, t in enumerate(times)]


def run(start, days):
    return [S(plus(start, i), 400) for i in range(days)]


class FormattingTests(unittest.TestCase):
    def test_formatSolveTime_mSS(self):
        for seconds, text in ((0, "0:00"), (9, "0:09"), (60, "1:00"), (754, "12:34"), (3661, "61:01")):
            self.assertEqual(m.format_solve_time(seconds), text)

    def test_formatSolveTimeLong_hours(self):
        for seconds, text in ((59, "0:59"), (754, "12:34"), (3600, "1:00:00"), (3661, "1:01:01")):
            self.assertEqual(m.format_solve_time_long(seconds), text)


class AverageTests(unittest.TestCase):
    def test_average_meanOrNone(self):
        self.assertAlmostEqual(m.average([S(MON, 300), S(MON, 500), S(MON, 700)]), 500)
        self.assertIsNone(m.average([]))

    def test_averageByWeekday_groupsCorrectly(self):
        self.assertEqual(m.average_by_weekday(weekly([400, 600]) + [S(TUE, 900)]), {2: 500.0, 3: 900.0})

    def test_improvementPercentage_cases(self):
        for now, then, pct in ((400, 500, 20), (600, 500, -20), (500, 0, 0), (500, 500, 0), (0, 500, 100)):
            self.assertAlmostEqual(m.improvement_percentage(now, then), pct)

    def test_constructorMultiplier_cases(self):
        self.assertAlmostEqual(m.constructor_difficulty_multiplier([S(MON, 660)], {2: 600}), 1.1)
        self.assertAlmostEqual(m.constructor_difficulty_multiplier([S(MON, 600), S(TUE, 720)], {2: 600, 3: 900}), 0.9)
        self.assertAlmostEqual(m.constructor_difficulty_multiplier([S(MON, 600), S(TUE, 450)], {2: 0, 3: 900}), 0.5)
        self.assertIsNone(m.constructor_difficulty_multiplier([S(MON, 600)], {}))
        self.assertIsNone(m.constructor_difficulty_multiplier([], {2: 600}))


class PercentileTests(unittest.TestCase):
    def test_percentile_cases(self):
        self.assertEqual(m.percentile(300, []), 0)
        self.assertEqual(m.percentile(100, [S(MON, 100)]), 0)
        self.assertEqual(m.percentile(1000, weekly([100, 200, 300, 400, 1000])), 0)
        self.assertEqual(m.percentile(300, weekly([100, 200, 400, 500])), 0.5)
        self.assertEqual(m.percentile(50, weekly([100, 200, 300])), 1)

    def test_percentileByWeekday_filtersToSameDay(self):
        solves = weekly([100, 300, 200]) + [S(TUE, 500)]
        self.assertAlmostEqual(m.percentile_by_weekday(solves[2], solves), 1 / 3)

    def test_percentileLabel_boundaries(self):
        for value, label in ((1.0, "Top 5%"), (0.96, "Top 5%"), (0.91, "Top 10%"), (0.90, "Top 10%"), (0.75, "Top 25%"),
                             (0.5, "Above Average"), (0.25, "Below Average"), (0.24, "Bottom 25%"), (0, "Bottom 25%")):
            self.assertEqual(m.percentile_label(value), label)

    def test_dayDistribution_cases(self):
        self.assertIsNone(m.day_distribution(2, weekly([400, 450, 500])))
        self.assertEqual(m.day_distribution(2, weekly([300, 100, 500, 200, 400]) + [S(TUE, 9999)]),
                         {"min": 100, "q1": 200, "median": 300, "q3": 400, "max": 500, "n": 5})


class TrendTests(unittest.TestCase):
    base = d(2024, 1, 1)

    def test_consistencyScore_cases(self):
        self.assertIsNone(m.consistency_score([]))
        self.assertIsNone(m.consistency_score([S(MON, 500)]))
        self.assertAlmostEqual(m.consistency_score(run(MON, 5)), 100)
        self.assertLess(m.consistency_score([S(MON, 100), S(TUE, 9900)]), 50)
        self.assertGreater(m.consistency_score(weekly([500, 520, 490, 510, 530])), 90)

    def test_rollingAverage_windowExcludesOlderSolves(self):
        solves = [S(plus(self.base, n), t) for n, t in ((40, 200), (0, 600), (25, 400))]
        points = m.rolling_average(solves, 30)
        self.assertEqual([p[1] for p in points], [600, 500, 300])
        self.assertEqual(m.rolling_average([]), [])

    def test_rollingAverage_boundaryDay_isIncluded(self):
        self.assertEqual(m.rolling_average([S(self.base, 600), S(plus(self.base, 30), 200)], 30)[1][1], 400)

    def test_rollingByWeekday_usesLastWindowSolves(self):
        points = m.rolling_average_by_weekday(weekly([100, 200, 300, 400]), window=2)[2]
        self.assertEqual([p[1] for p in points], [100, 150, 250, 350])

    def test_consistencyByWeekday_singleSolveOmitted(self):
        self.assertEqual(list(m.consistency_by_weekday(weekly([500, 550]) + [S(TUE, 1)])), [2])

    def test_yearOverYear_dayMixChange_isNotProgress(self):
        # Same times per weekday in both years, but far more (fast) Mondays recently.
        as_of = d(2025, 12, 29)
        solves = [S(plus(as_of, -7 * i), 300) for i in range(80)]
        solves += [S(plus(as_of, 1 - 7 * i), 900) for i in range(45, 104)] + [S(plus(as_of, 1 - 7 * i), 900) for i in range(1, 6)]
        self.assertAlmostEqual(m.year_over_year(solves, as_of)["improvement_pct"], 0)

    def test_yearOverYear_tooFewSolves_returnsNone(self):
        self.assertIsNone(m.year_over_year(weekly([500, 400]), d(2024, 6, 1)))


class StreakTests(unittest.TestCase):
    far = d(2026, 1, 1)
    base = d(2024, 3, 1)

    def test_streak_pastRuns_onlyLongestCounts(self):
        self.assertEqual(m.streak([], self.far)["longest"], 0)
        for solves, longest in ((run(d(2023, 1, 10), 1), 1), (run(d(2023, 6, 1), 3), 3),
                                (run(d(2023, 1, 1), 2) + run(d(2023, 1, 4), 2), 2),
                                (run(d(2022, 5, 1), 5) + run(d(2022, 5, 10), 3), 5),
                                (run(d(2023, 3, 15), 2) + run(d(2023, 3, 15), 1), 2),
                                (list(reversed(run(d(2023, 9, 1), 3))), 3)):
            result = m.streak(solves, self.far)
            self.assertEqual((result["current"], result["longest"]), (0, longest))

    def test_streak_longestDates(self):
        result = m.streak(run(d(2023, 8, 7), 4), self.far)
        self.assertEqual((result["longest_start"], result["longest_end"]), (d(2023, 8, 7), d(2023, 8, 10)))

    def test_streak_asOf_anchoring(self):
        for offset, current, solved in ((4, 5, True), (5, 5, False), (6, 0, False)):
            result = m.streak(run(self.base, 5), plus(self.base, offset))
            self.assertEqual((result["current"], result["longest"], result["solved_as_of"]), (current, 5, solved))

    def test_streak_ignoresSolvesAfterAsOf(self):
        result = m.streak(run(self.base, 10), plus(self.base, 2))
        self.assertEqual((result["current"], result["longest"]), (3, 3))

    def test_streak_resetAfterLongRun_bestKept(self):
        result = m.streak(run(self.base, 61) + run(plus(self.base, 62), 1), plus(self.base, 62))
        self.assertEqual((result["current"], result["longest"], result["is_longest_ever"]), (1, 61, False))

    def test_streak_currentTiesBest_ownsLongestDates(self):
        result = m.streak(run(self.base, 4) + run(plus(self.base, 10), 4), plus(self.base, 13))
        self.assertTrue(result["is_longest_ever"])
        self.assertEqual(result["longest_start"], plus(self.base, 10))

    def test_streak_milestone_onlyOnTheDayReached(self):
        self.assertEqual(m.streak(run(self.base, 30), plus(self.base, 29))["milestone"], "early")
        self.assertIsNone(m.streak(run(self.base, 30), plus(self.base, 30))["milestone"])

    def test_milestoneTier_schedule(self):
        for n, tier in ((7, "early"), (30, "early"), (50, "early"), (100, "century"), (200, "century"), (365, "year"),
                        (400, "century"), (500, "century"), (700, "century"), (730, "year"), (800, "century"), (1095, "year")):
            self.assertEqual(m.milestone_tier(n), tier)
        for n in (0, 1, 6, 8, 60, 150, 300, 366, 450, 729):
            self.assertIsNone(m.milestone_tier(n))
        self.assertEqual([m.milestone_label(n) for n in (1, 100, 365, 730)], ["1 day", "100 days", "1 year", "2 years"])
        self.assertEqual([m.next_milestone(n) for n in (0, 7, 200, 365)], [7, 30, 365, 400])


class PRTests(unittest.TestCase):
    def test_prsByWeekday_fastestWins_tiesGoToNewer(self):
        self.assertEqual(m.prs_by_weekday([]), {})
        prs = m.prs_by_weekday(weekly([600, 450, 800]) + [S(TUE, 700)])
        self.assertEqual({k: v.seconds for k, v in prs.items()}, {2: 450, 3: 700})
        self.assertEqual(m.prs_by_weekday(weekly([300, 300]))[2].day, MONDAYS[1])

    def test_overallPR(self):
        self.assertIsNone(m.overall_pr([]))
        self.assertEqual(m.overall_pr(weekly([600, 400]) + [S(TUE, 200)]).seconds, 200)

    def test_checkPR_cases(self):
        only = S(MON, 500)
        self.assertEqual(m.check_pr(only, [only]), {"is_pr": True, "previous": None, "improvement": None})
        for new, is_pr, improvement in ((400, True, 200), (600, True, 0), (700, False, None)):
            solves = weekly([600, new])
            self.assertEqual(m.check_pr(solves[1], solves), {"is_pr": is_pr, "previous": 600, "improvement": improvement})

    def test_nearMiss_threshold(self):
        for new, expected in ((315, 300), (400, None), (300, None), (200, None)):
            solves = weekly([300, new])
            self.assertEqual(m.near_miss(solves[1], solves), expected)
        self.assertIsNone(m.near_miss(S(MON, 500), [S(MON, 500)]))

    def test_prProgression_strictImprovementsInOrder(self):
        self.assertEqual(m.pr_progression([]), {})
        steps = m.pr_progression(list(reversed(weekly([600, 450, 450, 700]))))[2]
        self.assertEqual([(s["number"], s["day"], s["seconds"], s["improvement"]) for s in steps],
                         [(1, MONDAYS[0], 600, None), (2, MONDAYS[1], 450, 150)])
        self.assertAlmostEqual(steps[1]["improvement_pct"], 0.25)


class ConstructorTests(unittest.TestCase):
    def ann(self, day, seconds, **kw):
        return S(day, seconds, byline="Ann Byrd", **kw)

    def lee(self, day, seconds):
        return S(day, seconds, byline="Lee Park")

    def rating(self, name, solves):
        return next(r for r in m.constructor_ratings(solves) if r["name"] == name)

    def report(self, name, solves):
        return m.constructor_report(name, solves, solves)

    def test_creditedToAny_sharedByline_countedOnce(self):
        solves = [self.ann(MONDAYS[0], 600), self.lee(MONDAYS[1], 600),
                  S(MONDAYS[2], 600, byline="lee park and Ann Byrd"), S(MONDAYS[3], 600, byline="Sandy Anders")]
        self.assertEqual([s.day for s in m.credited_to_any(solves, ["Ann Byrd", "Lee Park"])], MONDAYS[:3])
        self.assertEqual(m.credited_to_any(solves, []), [])

    def test_ratings_averageDifferenceFromUsual(self):
        solves = [self.ann(MONDAYS[0], 480), self.ann(MONDAYS[1], 540), self.lee(MONDAYS[2], 780)]
        self.assertAlmostEqual(self.rating("Ann Byrd", solves)["difference"], -0.15)
        self.assertIsNone(self.rating("Lee Park", solves)["difference"])
        self.assertEqual(m.constructor_ratings([S(MON, 600)]), [])

    def test_sortRatings_tiesByCountThenName(self):
        ratings = [{"name": n, "solves": c, "difference": x} for n, c, x in
                   (("Cal", 2, 0.1), ("Bea", 2, -0.2), ("Abe", 2, -0.2), ("Dot", 5, -0.2), ("Eve", 1, None))]
        for order, names in (("friendliest", ["Dot", "Abe", "Bea", "Cal"]), ("toughest", ["Cal", "Dot", "Abe", "Bea"]),
                             ("most_solved", ["Dot", "Abe", "Bea", "Cal"])):
            self.assertEqual([r["name"] for r in m.sort_ratings(ratings, order)], names)

    def test_report_bestAndToughest_usePercentage(self):
        report = self.report("Ann Byrd", [self.ann(MONDAYS[0], 540), self.ann(MONDAYS[1], 660),
                                          self.ann(TUESDAYS[0], 900), self.lee(TUESDAYS[1], 1500)])
        self.assertEqual((report["best"]["solve"].day, report["best"]["usual_seconds"]), (TUESDAYS[0], 1200))
        self.assertAlmostEqual(report["best"]["difference"], -0.25)

    def test_report_highlight_usesWholeSecondAverage(self):
        # Monday mean 600.5 → 600, as the app shows it.
        report = self.report("Ann Byrd", [self.ann(MONDAYS[0], 601), self.lee(MONDAYS[1], 600)])
        self.assertEqual((report["best"]["usual_seconds"], report["best"]["difference"]), (600, 1 / 600))

    def test_report_toughest_isPercentageBased(self):
        report = self.report("Ann Byrd", [self.ann(MONDAYS[0], 540), self.ann(MONDAYS[1], 660),
                                          self.ann(TUESDAYS[0], 900), self.lee(TUESDAYS[1], 1500)])
        self.assertEqual(report["toughest"]["solve"].day, MONDAYS[1])

    def test_report_tiedBest_picksNewer(self):
        report = self.report("Ann Byrd", [self.ann(MONDAYS[0], 500), self.ann(MONDAYS[2], 500), self.lee(MONDAYS[1], 800)])
        self.assertEqual(report["best"]["solve"].day, MONDAYS[2])

    def test_report_rank(self):
        solves = [self.ann(MONDAYS[0], 400), self.ann(MONDAYS[1], 400), self.lee(MONDAYS[2], 800), self.lee(MONDAYS[3], 800)]
        ann, lee = self.report("Ann Byrd", solves), self.report("lee park", solves)
        self.assertEqual((ann["rank"], ann["friendlier_share"], ann["rated"]), (1, 1, 2))
        self.assertEqual((lee["rank"], lee["friendlier_share"], lee["name"]), (2, 0, "Lee Park"))
        self.assertIsNone(self.report("Ann Byrd", solves[:2])["rank"])

    def test_report_hiddenSolve_listedNotCounted(self):
        report = self.report("Ann Byrd", [self.ann(MONDAYS[0], 600), self.ann(MONDAYS[1], 600),
                                          self.ann(MONDAYS[2], 9000, is_clean=False, is_excluded=True)])
        self.assertEqual((len(report["recent"]), report["solves"], report["total"], report["clean"]), (3, 2, 2, 2))
        self.assertAlmostEqual(report["difference"], 0)

    def test_copy(self):
        self.assertEqual([m.difference_copy(x) for x in (-0.031, 0.2, 0.004)], ["3% faster", "20% slower", "Same as usual"])
        for share, rank, text in ((0.6, 94, "Friendlier than 60%"), (0.999, 2, "Friendlier than 99%"),
                                  (0.001, 233, "Friendlier than 1%"), (1, 1, "Friendliest"), (0, 234, "Toughest")):
            self.assertTrue(m.ranking_copy(share, rank, 234).startswith(text))


class WeeklyTests(unittest.TestCase):
    def setUp(self):
        self.slow = [S(plus(MON, i), 1000) for i in range(7)]
        self.fast = [S(plus(MON, 7 + i), 500 + i) for i in range(7)]
        self.this = [S(plus(MON, 14 + i), 700) for i in range(3)]
        self.solves = self.slow + self.fast + self.this

    def test_weekly_partialWeek_comparedWithFastest(self):
        day = plus(MON, 16)
        report = m.weekly_report(self.solves, day, day)
        self.assertEqual((report["start"], report["completed"], report["total"]), (plus(MON, 14), 3, 2100))
        self.assertEqual(report["cumulative"], {2: 700, 3: 1400, 4: 2100})
        self.assertEqual(report["delta_vs_fastest"], {2: 200, 3: 199, 4: 198})
        full = report["scopes"]["full"]
        self.assertEqual((full["fastest_start"], full["rank"], full["complete"]), (plus(MON, 7), None, False))

    def test_weekly_completeWeek_isRankedAmongOthers(self):
        report = m.weekly_report(self.solves, MON, plus(MON, 16))
        self.assertEqual((report["scopes"]["full"]["rank"], report["scopes"]["full"]["other_complete_weeks"]), (2, 1))

    def test_weekly_liveWeek_neverIsFastest(self):
        day = plus(MON, 13)
        self.assertEqual(m.weekly_report(self.solves, day, day)["scopes"]["full"]["fastest_start"], MON)

    def test_weekly_noSolves_isEmpty(self):
        report = m.weekly_report([], MON, MON)
        self.assertEqual((report["total"], report["scopes"]["full"]["rank"], report["pr_days"]), (0, None, []))


class InsightTests(unittest.TestCase):
    def test_insights_nearMissAndRun(self):
        solves = weekly([300, 400, 310])
        self.assertEqual(m.insights(solves[2], solves),
                         ["So close! Just 0:10 off your Monday PR", "You have completed 3 Mondays in a row!"])

    def test_insights_recentImprovement_needsTenPercent(self):
        solves = weekly([1000] * 12 + [500] * 8)
        # The app's window is 56 days inclusive, so 9 Mondays: mean 555.6 against 800 all-time.
        self.assertIn("Your Monday average is 30% faster over the last 8 weeks", m.insights(solves[-1], solves))
        self.assertFalse(any("8 weeks" in line for line in m.insights(*(lambda x: (x[-1], x))(weekly([1000] * 20)))))

    def test_insights_constructor_countsPastSolves(self):
        solves = [S(MONDAYS[0], 400, byline="Ann Byrd"), S(MONDAYS[2], 800), S(TUESDAYS[0], 900, byline="Ann Byrd")]
        self.assertIn("You typically finish Ann Byrd's puzzles 33% faster than your average across 1 previous solve",
                      m.insights(solves[2], solves))


class PluginAdditionTests(unittest.TestCase):
    """Metrics the app doesn't have."""

    @staticmethod
    def finished(times, hour=9):
        return [S(s.day, s.seconds, solved_at=datetime(s.day.year, s.day.month, s.day.day, hour)) for s in weekly(times)]

    def test_boxPlot_slowSolve_isAnOutlierBeyondTheWhisker(self):
        box = m.box_plot(weekly([100, 110, 120, 130, 140, 400]))
        self.assertEqual((box["q1"], box["median"], box["q3"]), (112, 125, 137))
        self.assertEqual((box["low"], box["high"], box["max"]), (100, 140, 400))
        self.assertEqual([s.seconds for s in box["outliers"]], [400])

    def test_boxPlot_matchesDayDistribution(self):
        solves = weekly([500, 610, 480, 700, 530, 655, 900])
        box, app = m.box_plot(solves), m.day_distribution(2, solves)
        for key in ("min", "q1", "median", "q3", "max"):
            self.assertEqual(box[key], app[key])

    def test_boxPlot_tooFewOrEqualTimes(self):
        self.assertIsNone(m.box_plot(weekly([100, 110, 120])))
        box = m.box_plot(weekly([300] * 5))
        self.assertEqual((box["low"], box["high"], box["outliers"]), (300, 300, []))

    def test_paceRatios_steadyImprovement_doesNotLookLikeAGoodHabit(self):
        ratios = m.pace_ratios(self.finished([2000 - 10 * i for i in range(100)]))
        middle = [r for _, r in ratios[12:-12]]
        self.assertTrue(all(abs(r - 1) < 1e-9 for r in middle))

    def test_paceRatios_needAFinishTimeAndNeighbours(self):
        self.assertEqual(m.pace_ratios(weekly([600] * 10)), [])
        self.assertEqual(m.pace_ratios(self.finished([600] * 4)), [])
        self.assertEqual([r for _, r in m.pace_ratios(self.finished([600] * 5))], [1.0] * 5)

    def test_paceRatios_useFinishOrderNotPuzzleDate(self):
        solves = self.finished([600] * 30)
        late = S(solves[0].day, 900, solved_at=datetime(2030, 1, 1, 22))  # an old puzzle, done last
        ratio = {s: r for s, r in m.pace_ratios(solves[1:] + [late])}[late]
        self.assertAlmostEqual(ratio, 900 / ((12 * 600 + 900) / 13))

    def test_paceByHour_groupsAndAverages(self):
        early, late = self.finished([600] * 2, 9), self.finished([600], 22)
        rows = m.pace_by_hour([(early[0], 0.9), (early[1], 1.0), (late[0], 1.2)])
        self.assertEqual([(r["hour"], r["n"]) for r in rows], [(9, 2), (22, 1)])
        self.assertAlmostEqual(rows[0]["average"], -0.05)
        self.assertEqual(m.pace_by_hour([]), [])

    def test_thenAndNow_comparesFirstAndLastFullYears(self):
        solves = [S(plus(d(year, 1, 1), i), seconds) for year, seconds in ((2023, 900), (2024, 700), (2025, 600)) for i in range(80)]
        solves.append(S(d(2022, 12, 31), 5000))  # one solve doesn't make a year
        result = m.then_and_now(solves)
        self.assertEqual((result["then"], result["now"]), (2023, 2025))
        self.assertEqual([r["weekday"] for r in result["by_weekday"]], m.DAY_ORDER)
        self.assertEqual({(r["then"], r["now"]) for r in result["by_weekday"]}, {(900, 600)})
        self.assertIsNone(m.then_and_now(solves[:80]))

    def test_helpByYear_countsSolvesThatAreNotClean(self):
        solves = [S(d(2023, 5, 1), 600, is_clean=False), S(d(2023, 5, 2), 600), S(d(2024, 5, 1), 600)]
        self.assertEqual(m.help_by_year(solves), [{"year": 2023, "n": 2, "helped": 1}, {"year": 2024, "n": 1, "helped": 0}])
        self.assertEqual(m.help_by_year([]), [])


class RangeTests(unittest.TestCase):
    def test_rangeBounds_cases(self):
        today = d(2026, 12, 14)
        self.assertEqual(m.range_bounds("all", today), (None, today))
        self.assertEqual(m.range_bounds("12m", today), (d(2025, 12, 14), today))
        self.assertEqual(m.range_bounds("12m", d(2024, 2, 29)), (d(2023, 2, 28), d(2024, 2, 29)))
        self.assertEqual(m.range_bounds("2025", today), (d(2025, 1, 1), d(2025, 12, 31)))
        self.assertEqual(m.range_bounds("2026", today)[1], today)
        for bad in ("", "52w", "20255", "0001"):
            with self.assertRaises(ValueError):
                m.range_bounds(bad, today)

    def test_solveRate_sinceFirstSolve(self):
        self.assertEqual(m.solve_rate(run(MON, 5), None, plus(MON, 9)), {"solved": 5, "total": 10, "rate": 0.5})
        self.assertIsNone(m.solve_rate([], None, MON))


if __name__ == "__main__":
    unittest.main()
