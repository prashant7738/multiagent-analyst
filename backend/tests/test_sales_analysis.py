"""What a small shop owner is told about their sales."""

import unittest
from datetime import date, timedelta

import pandas as pd

from agents.analysis.sales import analyze_sales


def shop(days=28, start=date(2024, 1, 1), **columns):
    """One sale a day of 10.00 unless told otherwise; 1 January 2024 is a Monday."""
    frame = {"Date": pd.to_datetime([start + timedelta(days=i) for i in range(days)]),
             "Item": ["Tea", "Cake"] * (days // 2) + ["Tea"] * (days % 2), "Amount": [10.0] * days}
    return pd.DataFrame({**frame, **columns})


def analyze(frame, **blueprint):
    return analyze_sales(frame, blueprint)


class TestWhichColumnIsTheSales(unittest.TestCase):
    def amount_from(self, *names):
        frame = pd.DataFrame({"Date": pd.date_range("2024-01-01", periods=20), "Item": ["Tea"] * 20,
                              **{name: [float(i + n) for i in range(20)] for n, name in enumerate(names, 1)}})
        return (analyze(frame) or {}).get("amount_from")

    def test_what_the_customer_paid_wins(self):
        for names, expected in (
            (("Subtotal", "Tax", "Total"), "Total"), (("Amount", "Discount", "Net Amount"), "Net Amount"),
            (("Total", "Grand Total"), "Grand Total"), (("Gross_Sales", "Discount", "Net_Sales"), "Net_Sales"),
            (("Total Items", "Bill Amount"), "Bill Amount"), (("Cost", "Profit", "Sales"), "Sales"),
        ):
            with self.subTest(names):
                self.assertEqual(self.amount_from(*names), expected)

    def test_quantity_times_price_when_there_is_no_total(self):
        frame = shop().drop(columns="Amount").assign(Qty=3, Rate=2.5)
        result = analyze(frame)
        self.assertEqual(result["amount_from"], "Qty × Rate")
        self.assertEqual(result["total"], 210.0)

    def test_payment_columns_added_up_when_there_is_no_total(self):
        frame = shop().drop(columns=["Amount", "Item"]).assign(Cash=5.0, UPI=7.0)
        result = analyze(frame)
        self.assertEqual(result["total"], 336.0)
        self.assertEqual({p["name"]: p["total"] for p in result["payments"]}, {"Cash": 140.0, "UPI": 196.0})

    def test_loans_bank_statements_and_expenses_are_not_sales(self):
        for extra in ("Balance", "Loan Status", "Expense Category", "EMI", "Salary"):
            with self.subTest(extra):
                self.assertIsNone(analyze(shop(**{extra: [1.0] * 28})))

    def test_no_dates_or_no_amounts_means_no_sales_section(self):
        self.assertIsNone(analyze(shop().drop(columns="Date")))
        self.assertIsNone(analyze(shop().drop(columns="Amount")))

    def test_mostly_negative_amounts_are_not_sales(self):
        self.assertIsNone(analyze(shop(Amount=[-10.0] * 20 + [10.0] * 8)))

    def test_an_invoice_total_repeated_on_every_line_counts_once(self):
        frame = shop(20, **{"Invoice No": [f"A{i // 2}" for i in range(20)]})
        frame["Total"] = [100.0 + i // 2 for i in range(20)]
        frame = frame.drop(columns="Amount")
        result = analyze(frame)
        self.assertEqual(result["total"], sum(100.0 + i for i in range(10)))
        self.assertEqual(result["items"], [])
        self.assertIn("counted once", " ".join(result["notes"]))


class TestWhatTheOwnerSees(unittest.TestCase):
    def test_average_sale_per_receipt(self):
        frame = shop(20, **{"Receipt No": [f"R{i // 4}" for i in range(20)]}, Amount=[float(i + 1) for i in range(20)])
        result = analyze(frame)
        self.assertEqual((result["sale_count"], result["average_sale"]), (5, 42.0))
        self.assertTrue(result["counted_by_receipt"])

    def test_refunds_are_separate_from_sales(self):
        result = analyze(shop(Amount=[10.0] * 27 + [-4.0]))
        self.assertEqual((result["total"], result["sold"], result["refunds"], result["refund_count"]), (266.0, 270.0, -4.0, 1))

    def test_best_weekday_is_an_average_per_open_day(self):
        frame = shop(28)
        frame.loc[frame["Date"].dt.dayofweek == 5, "Amount"] = 50.0
        frame = pd.concat([frame, shop(28).query("Date.dt.dayofweek == 0")] * 1)
        result = analyze(frame)
        self.assertEqual(result["best_weekday"], {"name": "Saturday", "average": 50.0, "days": 4})

    def test_no_weekday_claims_from_less_than_two_weeks(self):
        self.assertEqual(analyze(shop(10))["weekdays"], [])

    def test_weekly_figures_have_no_weekday_pattern(self):
        frame = shop(20)
        frame["Date"] = pd.date_range("2024-01-06", periods=20, freq="7D")
        result = analyze(frame)
        self.assertEqual((result["frequency"], result["weekdays"]), ("weekly", []))

    def test_last_week_against_the_week_before(self):
        change = analyze(shop(28, Amount=[10.0] * 21 + [15.0] * 7))["comparison"]
        self.assertEqual((change["current"], change["previous"], change["change_pct"]), (105.0, 70.0, 50.0))

    def test_only_full_months_are_compared(self):
        change = analyze(shop(100))["comparison"]
        self.assertEqual((change["current_label"], change["previous_label"]), ("March 2024", "February 2024"))

    def test_no_comparison_with_too_little_history(self):
        self.assertIsNone(analyze(shop(9))["comparison"])

    def test_sales_without_a_date_are_mentioned(self):
        frame = shop()
        frame.loc[0, "Date"] = pd.NaT
        result = analyze(frame)
        self.assertEqual(result["total"], 280.0)
        self.assertIn("1 sale has no readable date", " ".join(result["notes"]))

    def test_cancelled_orders_are_mentioned(self):
        result = analyze(shop(**{"Order Status": ["Completed"] * 26 + ["Cancelled"] * 2}))
        self.assertIn("20.00 is marked Cancelled", " ".join(result["notes"]))

    def test_blank_amounts_are_mentioned(self):
        self.assertIn("1 line has no readable amount", " ".join(analyze(shop(Amount=[None] + [10.0] * 27))["notes"]))


if __name__ == "__main__":
    unittest.main()
