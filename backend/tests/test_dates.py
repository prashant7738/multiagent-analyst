"""One day/month order per column, and say so when the file cannot prove it."""

import unittest

import pandas as pd

from agents.agent_6 import _extract_source_totals
from agents.dates import read_dates
from tests.test_source_totals import run


def read(*texts):
    parsed, reading = read_dates(pd.Series(texts, dtype=object))
    return [None if pd.isna(d) else d.strftime("%Y-%m-%d") for d in parsed], reading


class TestReadDates(unittest.TestCase):
    def test_one_day_above_twelve_settles_the_whole_column(self):
        dates, reading = read("03/01/2024", "13/01/2024")
        self.assertEqual(dates, ["2024-01-03", "2024-01-13"])
        self.assertEqual((reading["order"], reading["sure"]), ("day first", True))

    def test_month_first(self):
        dates, reading = read("01/03/2024", "01/13/2024")
        self.assertEqual(dates, ["2024-01-03", "2024-01-13"])
        self.assertEqual((reading["order"], reading["sure"]), ("month first", True))

    def test_neighbouring_days_are_likelier_than_the_same_day_each_month(self):
        dates, reading = read("01/05/2024", "02/05/2024", "03/05/2024", "04/05/2024")
        self.assertEqual(dates, ["2024-05-01", "2024-05-02", "2024-05-03", "2024-05-04"])
        self.assertFalse(reading["sure"])

    def test_month_first_neighbouring_days(self):
        dates, _ = read("05/02/2024", "05/03/2024", "05/04/2024")
        self.assertEqual(dates, ["2024-05-02", "2024-05-03", "2024-05-04"])

    def test_firsts_of_the_month_stay_monthly(self):
        for texts in (("01/01/2024", "02/01/2024", "03/01/2024"), ("01/01/2024", "01/02/2024", "01/03/2024")):
            self.assertEqual(read(*texts)[0], ["2024-01-01", "2024-02-01", "2024-03-01"])

    def test_year_first_dates_are_never_swapped(self):
        for texts in (("2024-01-05", "2024-02-06"), ("2024/01/05", "2024/02/06")):
            dates, reading = read(*texts)
            self.assertEqual(dates, ["2024-01-05", "2024-02-06"])
            self.assertIsNone(reading["order"])

    def test_dots_mean_day_first(self):
        self.assertEqual(read("05.01.2024")[0], ["2024-01-05"])

    def test_times_two_digit_years_and_blanks(self):
        dates, reading = read("13/01/24 09:30", None, "02/01/24 5:00 PM", "soon")
        self.assertEqual(dates, ["2024-01-13", None, "2024-01-02", None])
        self.assertEqual(reading["unreadable"], 1)

    def test_a_column_that_proves_both_orders_is_not_sure(self):
        dates, reading = read("13/01/2024", "14/01/2024", "01/15/2024", "02/01/2024")
        self.assertEqual(dates, ["2024-01-13", "2024-01-14", "2024-01-15", "2024-01-02"])
        self.assertFalse(reading["sure"])


class TestTheReaderIsTold(unittest.TestCase):
    def notes(self, dates):
        state = run("Date,Item,Amount\n" + "".join(f"{d},Tea,{i}.50\n" for i, d in enumerate(dates, 1)))
        return _extract_source_totals(state)["date_notes"]

    def test_an_unproven_order_is_disclosed_with_an_example(self):
        notes = self.notes([f"{d:02d}/05/2024" for d in range(1, 11)])
        self.assertEqual(len(notes), 1)
        self.assertIn("01/05/2024 was read as 1 May 2024", notes[0])

    def test_unreadable_dates_are_disclosed(self):
        notes = self.notes([f"{d:02d}/05/2024" for d in range(10, 30)] + ["soon"])
        self.assertIn("1 date could not be read", " ".join(notes))

    def test_nothing_to_say_when_dates_are_clear(self):
        self.assertEqual(self.notes([f"2024-05-{d:02d}" for d in range(1, 21)]), [])


if __name__ == "__main__":
    unittest.main()
