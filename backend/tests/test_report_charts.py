"""The report's charts and tables say the same thing as the sales figures."""
import re
import unittest
from datetime import date, timedelta

import pandas as pd

from agents.analysis.sales import adds_to_sales, analyze_sales, currency_of
from agents.report_charts import day_chart, period_rows, with_rest


def shop(amounts, start="2024-01-01", **columns):
    days = [date.fromisoformat(start) + timedelta(days=i) for i in range(len(amounts))]
    return analyze_sales(pd.DataFrame({"Date": pd.to_datetime(days), "Item": ["Pen", "Bag"] * (len(amounts) // 2) + ["Pen"] * (len(amounts) % 2),
                                       "Amount (NPR)": amounts, **columns}), {})


class TestDayChart(unittest.TestCase):
    def test_every_day_has_a_bar_with_its_amount(self):
        svg = str(day_chart(shop([100.0, 250.0, 50.0])))
        self.assertEqual(re.findall(r"<title>([^<]+)", svg), ["1 Jan: 100.00", "2 Jan: 250.00", "3 Jan: 50.00"])

    def test_bars_stay_inside_the_drawing_even_with_refund_days(self):
        svg = str(day_chart(shop([100.0, -900.0, 250.0, 3.0])))
        for y, height in re.findall(r'<rect [^>]*? y="([\d.-]+)" width="[\d.]+" height="([\d.]+)"', svg):
            self.assertGreaterEqual(float(y), 0)
            self.assertLessEqual(float(y) + float(height), 236)

    def test_long_files_become_a_line(self):
        self.assertIn("<polyline", str(day_chart(shop([10.0] * 90))))

    def test_two_days_need_no_chart(self):
        self.assertEqual(str(day_chart(shop([10.0, 20.0]))), "")


class TestTables(unittest.TestCase):
    def test_rows_always_add_up_to_the_total(self):
        for amounts in ([10.0, 20.5, 30.0], [7.25] * 100):
            sales = shop(amounts)
            self.assertAlmostEqual(sum(r["total"] for r in period_rows(sales)["rows"]), sales["total"], places=2)

    def test_the_rest_is_shown_when_the_list_is_cut_short(self):
        rows = with_rest([{"name": "Pen", "total": 60.0, "share_pct": 60.0}], 100.0, "Everything else")
        self.assertEqual((rows[-1]["name"], rows[-1]["total"], rows[-1]["share_pct"]), ("Everything else", 40.0, 40.0))
        self.assertEqual(len(with_rest(rows[:1], 60.0, "Everything else")), 1)


class TestWhatTheShopWrote(unittest.TestCase):
    def test_currency_is_read_and_never_guessed(self):
        self.assertEqual(currency_of(["Amt (NPR)"]), "NPR")
        self.assertEqual(currency_of(["Total \u20b9"]), "\u20b9")
        self.assertIsNone(currency_of(["Total Sales"]))
        self.assertIsNone(currency_of(["USD total", "EUR total"]))

    def test_sales_by_branch_but_not_by_customer(self):
        sales = shop([10.0, 20.0] * 6, Branch=["North", "South"] * 6, Customer=["A", "B", "C"] * 4)
        self.assertEqual([g["column"] for g in sales["groups"]], ["Branch"])
        self.assertEqual(sum(r["total"] for r in sales["groups"][0]["rows"]), sales["total"])

    def test_charts_about_columns_stay_out_of_a_shop_report(self):
        self.assertFalse(adds_to_sales("distribution_boxplot"))
        self.assertTrue(adds_to_sales("profit_breakdown"))


if __name__ == "__main__":
    unittest.main()
