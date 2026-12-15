"""Splitting bylines into constructors, with the app's cases."""
import unittest

from tests import helpers  # noqa: F401
from gridiq.metrics import DAY_ORDER, apple_weekday, constructors_from_byline as names


class BylineTests(unittest.TestCase):
    def test_constructors_singleName_returnsIt(self):
        self.assertEqual(names("Robyn Weintraub"), ["Robyn Weintraub"])

    def test_constructors_missingOrBlank_returnsEmpty(self):
        self.assertEqual(names(None), [])
        self.assertEqual(names("  "), [])

    def test_constructors_twoNames_splitsOnAnd(self):
        self.assertEqual(names("Joon Pahk and Erik Agard"), ["Joon Pahk", "Erik Agard"])
        self.assertEqual(names("Joon Pahk & Erik Agard"), ["Joon Pahk", "Erik Agard"])

    def test_constructors_threeNamesWithSerialComma_splitsAll(self):
        self.assertEqual(names("Adam Wagner, Michael Lieberman, and Rafael Musa"),
                         ["Adam Wagner", "Michael Lieberman", "Rafael Musa"])

    def test_constructors_sharedSurname_isGivenToSingleWordNames(self):
        self.assertEqual(names("Byron and Harrison Walden"), ["Byron Walden", "Harrison Walden"])
        self.assertEqual(names("David and Karen and Paul Steinberg"),
                         ["David Steinberg", "Karen Steinberg", "Paul Steinberg"])

    def test_constructors_suffix_staysWithName(self):
        self.assertEqual(names("Lee Park, Jr."), ["Lee Park, Jr."])
        self.assertEqual(names("Lee Park, Jr. and Ann Byrd"), ["Lee Park, Jr.", "Ann Byrd"])
        self.assertEqual(names("Sam and Lee Park III"), ["Sam Park", "Lee Park III"])

    def test_constructors_group_countsAsConstructor(self):
        self.assertEqual(names("Natan Last, the J.A.S.A. Crossword Class, and  Andy Kravis"),
                         ["Natan Last", "the J.A.S.A. Crossword Class", "Andy Kravis"])

    def test_constructors_nameContainingAnd_isNotSplit(self):
        self.assertEqual(names("Sandy Anders"), ["Sandy Anders"])
        self.assertEqual(names("Amanda Rafkin and Andrea Carla Michaels"),
                         ["Amanda Rafkin", "Andrea Carla Michaels"])

    def test_constructors_duplicateIgnoringCase_countedOnce(self):
        self.assertEqual(names("Ann Byrd and ANN BYRD"), ["Ann Byrd"])


class DayEncodingTests(unittest.TestCase):
    def test_appleWeekday_matchesAppEncoding(self):
        self.assertEqual(apple_weekday(helpers.d(2026, 12, 13)), 1)  # Sunday
        self.assertEqual(apple_weekday(helpers.d(2026, 12, 14)), 2)  # Monday
        self.assertEqual(apple_weekday(helpers.d(2026, 12, 19)), 7)  # Saturday

    def test_dayOrder_isMondayToSunday(self):
        self.assertEqual(DAY_ORDER, [2, 3, 4, 5, 6, 7, 1])
