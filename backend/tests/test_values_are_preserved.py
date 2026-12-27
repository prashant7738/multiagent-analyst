"""Cleaning may reformat a shop's numbers, but must never change what they add up to."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from agents import agent_1, agent_2, agent_3


def clean(csv_text: str, llm_answer: dict | None = None) -> dict:
    """Run a CSV through Agents 1-3 with a scripted LLM answer, or with the LLM switched off."""
    llm = {"return_value": llm_answer} if llm_answer else {"side_effect": RuntimeError("LLM disabled in test")}
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "sales.csv"
        path.write_text(csv_text, encoding="utf-8")
        with patch.object(agent_2, "chat_json", **llm), \
                patch.object(agent_2, "SCHEMA_CACHE_DIR", str(Path(folder) / "cache")), \
                patch.object(agent_3, "CLEANED_DIR", str(Path(folder) / "cleaned")):
            state = {"csv_path": str(path), "errors": [], "run_id": "run-1"}
            state = {**state, **agent_1.agent1_structural_profiler(state)}
            state = {**state, **agent_2.agent2_semantic_tagger(state)}
            state = {**state, **agent_3.agent3_preprocessor(state)}
            export = state.get("cleaned_csv_path")
            state["exported"] = pd.read_csv(export) if export else None
            return state


def rows(header: str, *lines: str) -> str:
    return "\n".join([header, *lines]) + "\n"


class TestAmounts(unittest.TestCase):
    def test_three_decimal_prices_are_not_multiplied_by_a_thousand(self):
        result = clean(rows("Date,Item,Price", *[f"2024-01-{d:02d},Milk,1.{d:03d}" for d in range(1, 21)]))
        self.assertAlmostEqual(result["cleaned_df"]["Price"].sum(), 20.21, places=6)

    def test_very_large_amounts_do_not_stop_the_run(self):
        result = clean(rows("Date,Amount", *[f"2024-01-{d:02d},{d}000000000000" for d in range(1, 11)]))
        self.assertEqual(result["cleaned_df"]["Amount"].sum(), 55e12)

    def test_empty_amount_column_does_not_stop_the_run(self):
        result = clean(rows("Date,Item,Sales,Discount Amount", *[f"2024-01-{d:02d},Tea,{d}5," for d in range(1, 11)]))
        self.assertEqual(len(result["cleaned_df"]), 10)

    def test_one_big_sale_is_flagged_but_not_reduced(self):
        lines = [f"2024-01-{d:02d},Tea,{100 + d}" for d in range(1, 29)] + ["2024-01-29,Catering,50000"]
        result = clean(rows("Date,Item,Sales", *lines))
        self.assertEqual(result["cleaned_df"]["Sales"].max(), 50000)
        self.assertEqual(result["cleaned_df"]["Sales"].sum(), sum(100 + d for d in range(1, 29)) + 50000)

    def test_a_bulk_order_keeps_its_real_quantity(self):
        quantities = [d % 5 + 1 for d in range(1, 28)] + [500]
        result = clean(rows("Date,Item,Quantity", *[f"2024-01-{d:02d},Tea,{q}" for d, q in enumerate(quantities, 1)]))
        self.assertEqual(result["cleaned_df"]["Quantity"].tolist(), quantities)

    def test_plain_numbers_are_not_rescaled(self):
        ratings = [d % 5 + 1 for d in range(1, 29)]
        result = clean(rows("Date,Item,Rating", *[f"2024-01-{d:02d},Tea,{r}" for d, r in enumerate(ratings, 1)]))
        self.assertEqual(result["cleaned_df"]["Rating"].tolist(), ratings)

    def test_numbers_written_as_text_stay_numbers(self):
        lines = [f'2024-01-{d:02d},Tea,"1,{d:03d}"' for d in range(1, 21)]
        result = clean(rows("Date,Item,Grand Total", *lines))
        self.assertEqual(result["cleaned_df"]["Grand Total"].sum(), 20 * 1000 + 210)

    def test_all_different_amounts_are_not_treated_as_ids(self):
        result = clean(rows("Date,Item,Net", *[f"2024-01-{d:02d},Tea,{d * 7}.{d:02d}" for d in range(1, 29)]))
        meta = result["schema_blueprint"]["Net"]
        self.assertEqual(meta["semantic_tag"], "currency")
        self.assertFalse(meta["is_identifier"])

    def test_codes_that_look_numeric_stay_text(self):
        lines = [f"53{d:04d},{d:05d},{d}.50" for d in range(1, 20)] + ["C530001,85123A,2.00"]
        result = clean(rows("InvoiceNo,StockCode,Amount", *lines))
        self.assertIn("C530001", result["cleaned_df"]["InvoiceNo"].tolist())
        self.assertIn("85123A", result["cleaned_df"]["StockCode"].tolist())
        self.assertEqual(result["cleaned_df"]["StockCode"].iloc[0], "00001")


class TestRows(unittest.TestCase):
    def test_identical_sales_without_a_receipt_number_are_all_kept(self):
        result = clean(rows("Date,Item,Amount", *["2024-01-05,Coffee,3.50"] * 6, "2024-01-06,Tea,2.00"))
        self.assertEqual(result["cleaned_df"]["Amount"].sum(), 23.0)
        self.assertEqual(result["column_ledger"]["row_accounting"]["possible_duplicates_kept"], 5)

    def test_repeated_receipt_is_removed_once_proven(self):
        lines = [f"R{d:03d},2024-01-{d:02d},Tea,{d}.00" for d in range(1, 21)]
        result = clean(rows("Receipt No,Date,Item,Amount", *lines, lines[4]))
        self.assertEqual(len(result["cleaned_df"]), 20)
        self.assertEqual(result["cleaned_df"]["Amount"].sum(), 210)

    def test_two_identical_lines_on_one_invoice_are_kept(self):
        lines = [f"INV{d // 2:03d},Item{d},{d}.00" for d in range(20)]
        result = clean(rows("Invoice No,Item,Amount", *lines, lines[4]))
        self.assertEqual(len(result["cleaned_df"]), 21)

    def test_sales_without_a_customer_id_are_kept(self):
        lines = [f"2024-01-{d:02d},{'' if d % 3 == 0 else 1000 + d},{d}.00" for d in range(1, 29)]
        result = clean(rows("Date,Customer ID,Amount", *lines))
        self.assertEqual(len(result["cleaned_df"]), 28)
        self.assertEqual(result["cleaned_df"]["Amount"].sum(), 406)

    def test_blank_quantities_are_flagged_not_invented(self):
        lines = [f"2024-01-{d:02d},Tea,{'' if d in (5, 6) else 3}" for d in range(1, 29)]
        result = clean(rows("Date,Item,Quantity", *lines))
        self.assertEqual(result["cleaned_df"]["Quantity"].isna().sum(), 2)
        self.assertEqual(result["cleaned_df"]["Quantity"].sum(), 26 * 3)


class TestNamesStayAsTheShopWroteThem(unittest.TestCase):
    def items(self, *names):
        result = clean(rows("Date,Item,Paid By,Amount", *[f"2024-01-{i % 28 + 1:02d},{n},UPI,{i}.5" for i, n in enumerate(names)]))
        return result["cleaned_df"]

    def test_capital_letters_are_kept(self):
        frame = self.items(*["iPhone 13", "USB Cable", "milk"] * 20)
        self.assertEqual(set(frame["Item"]), {"iPhone 13", "USB Cable", "Milk"})
        self.assertEqual(set(frame["Paid By"]), {"UPI"})

    def test_different_spellings_become_the_most_used_one(self):
        frame = self.items(*["USB Cable", "USB Cable", "usb cable", "Usb_Cable", "Tea"] * 10)
        self.assertEqual(set(frame["Item"]), {"USB Cable", "Tea"})

    def test_a_rare_size_is_not_a_typo_of_the_popular_size(self):
        frame = self.items(*["Tea 500g", "Coffee 1kg", "Sugar 2kg", "Rice 5kg"] * 40, "Tea 250g")
        self.assertIn("Tea 250g", set(frame["Item"]))


class TestWrongModelAnswers(unittest.TestCase):
    def test_a_bad_schema_answer_cannot_drop_or_invent_sales(self):
        bad = {
            "Customer ID": {"semantic_tag": "identifier", "is_identifier": True, "null_policy": {"action": "drop_rows"}},
            "Quantity": {"semantic_tag": "count", "intended_type": "int", "null_policy": {"action": "impute_median"}},
            "Amount": {"semantic_tag": "identifier", "intended_type": "string", "null_policy": {"action": "drop_rows"}},
        }
        lines = [f"{'' if d % 9 == 0 else d},{'' if d == 7 else 2.5},{'' if d == 8 else d}" for d in range(1, 29)]
        result = clean(rows("Customer ID,Quantity,Amount", *lines), llm_answer=bad)
        frame = result["cleaned_df"]
        self.assertEqual((len(frame), frame["Quantity"].sum(), frame["Amount"].sum()), (28, 67.5, 398))


class TestExport(unittest.TestCase):
    CSV = rows("Date,Item,Sales", *[f"2024-01-{d:02d},{'Tea' if d % 2 else 'Coffee'},{d}.25" for d in range(1, 21)])

    def test_export_has_only_the_original_columns_and_real_values(self):
        result = clean(self.CSV)
        self.assertEqual(result["exported"].columns.tolist(), ["Date", "Item", "Sales"])
        self.assertAlmostEqual(result["exported"]["Sales"].sum(), 215.0)

    def test_each_run_gets_its_own_file(self):
        self.assertIn("run-1", clean(self.CSV)["cleaned_csv_path"])


if __name__ == "__main__":
    unittest.main()
