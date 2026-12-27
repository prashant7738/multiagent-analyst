"""The final numbers must add up to the original file, and any gap must be visible."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agents import agent_2, agent_3, agent_5, agent_6
from agents.agent_1 import agent1_structural_profiler
from agents.source_totals import apply_totals_to_quality, compare_with_source


def run(csv_text: str, tamper=None) -> dict:
    """Agents 1-3, optional tampering with the cleaned data, then Agent 5."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "sales.csv"
        path.write_text(csv_text, encoding="utf-8")
        with patch.object(agent_2, "chat_json", side_effect=RuntimeError("LLM disabled in test")), \
                patch.object(agent_3, "CLEANED_DIR", str(Path(folder) / "cleaned")):
            state = {"csv_path": str(path), "errors": [], "run_id": "run-1"}
            for step in (agent1_structural_profiler, agent_2.agent2_semantic_tagger, agent_3.agent3_preprocessor):
                state = {**state, **step(state)}
            if tamper:
                tamper(state["cleaned_df"])
            return {**state, **agent_5.agent5_output_validator(state)}


def column(state: dict, name: str) -> dict:
    checked = state["validation_report"]["source_totals"]["columns"]
    return next(item for item in checked if item["column"] == name)


SALES = "Date,Item,Amount\n" + "".join(f'2024-01-{d:02d},Tea,"Rs. 1,{d:03d}.50"\n' for d in range(1, 21))


class TestTotalsMatchTheFile(unittest.TestCase):
    def test_matching_totals_pass_and_are_reported(self):
        state = run(SALES)
        self.assertEqual(state["validation_report"]["source_totals"]["status"], "match")
        self.assertEqual(column(state, "Amount")["source_total"], 20220.0)
        self.assertEqual(column(state, "Amount")["final_total"], 20220.0)
        self.assertTrue(state["validation_report"]["passed"])

    def test_a_changed_amount_fails_and_says_why(self):
        def tamper(frame):
            frame.loc[3, "Amount"] += 10
        state = run(SALES, tamper)
        self.assertEqual(column(state, "Amount")["difference"], 10.0)
        self.assertFalse(state["validation_report"]["passed"])
        self.assertLess(state["data_quality"]["overall_quality_score"], 50)
        self.assertTrue(any("Amount" in e and "original file" in e for e in state["errors"]))

    def test_two_changes_that_cancel_out_still_fail(self):
        def tamper(frame):
            frame.loc[3, "Amount"] += 10
            frame.loc[4, "Amount"] -= 10
        self.assertFalse(run(SALES, tamper)["validation_report"]["passed"])

    def test_a_lost_row_fails(self):
        def tamper(frame):
            frame.drop(index=5, inplace=True)
        self.assertFalse(run(SALES, tamper)["validation_report"]["passed"])

    def test_an_amount_column_left_as_text_fails(self):
        def tamper(frame):
            frame["Amount"] = "Rs. " + frame["Amount"].astype(str)
        self.assertFalse(run(SALES, tamper)["validation_report"]["passed"])


class TestOriginalTable(unittest.TestCase):
    def test_cleaning_does_not_edit_the_loaded_table(self):
        original = run(SALES)["_df_cache"]
        self.assertEqual(list(original.columns), ["Date", "Item", "Amount"])
        self.assertEqual(original["Amount"].iloc[0], "Rs. 1,001.50")


class TestExplainedDifferences(unittest.TestCase):
    def test_unreadable_amounts_are_counted_and_stop_a_perfect_score(self):
        state = run(SALES + "2024-01-21,Tea,ask Ram\n")
        self.assertEqual(column(state, "Amount")["unreadable_cells"], 1)
        self.assertEqual(state["validation_report"]["source_totals"]["status"], "explained")
        self.assertTrue(state["validation_report"]["passed"])
        self.assertLess(state["data_quality"]["overall_quality_score"], 100)
        self.assertLess(state["validation_report"]["overall_validation_score"], 100)

    def test_repeated_receipts_explain_the_gap(self):
        lines = [f"R{d},2024-01-{d:02d},{d}0" for d in range(1, 13)]
        state = run("\n".join(["Receipt No,Date,Amount", *lines, lines[-1]]) + "\n")
        amount = column(state, "Amount")
        self.assertEqual((amount["source_total"], amount["repeated_rows_total"], amount["final_total"]), (900, 120, 780))
        self.assertEqual(amount["difference"], 0)
        self.assertEqual(state["validation_report"]["source_totals"]["status"], "explained")


class TestIndependentReading(unittest.TestCase):
    def total(self, *amounts: str) -> dict:
        lines = "".join(f'2024-01-{i:02d};"{a}"\n' for i, a in enumerate(amounts, 1))
        return column(run("Date;Amount\n" + lines), "Amount")

    def test_decimal_commas(self):
        amount = self.total("1.250,75", "10,50", "3,25", "8,00", "1.000,00", "9,99", "7,10", "6,20")
        self.assertEqual((amount["source_total"], amount["difference"]), (2295.79, 0))

    def test_refunds_and_lakhs(self):
        amount = self.total("(500)", "₹1,20,000", "-20", "75-", "300", "410", "220", "Rs 5/-")
        self.assertEqual((amount["source_total"], amount["difference"]), (120340, 0))


class TestScoreCap(unittest.TestCase):
    def test_missing_check_never_leaves_a_perfect_score(self):
        capped = apply_totals_to_quality({"overall_quality_score": 100.0}, {"status": "not_checked"})
        self.assertLess(capped["overall_quality_score"], 100)

    def test_match_keeps_the_score(self):
        self.assertEqual(
            apply_totals_to_quality({"overall_quality_score": 100.0}, {"status": "match"})["overall_quality_score"], 100.0
        )

    def test_unreadable_source_file_is_not_a_match(self):
        self.assertEqual(compare_with_source({"csv_path": "/nope.csv"})["status"], "not_checked")


class TestReportShowsTheCheck(unittest.TestCase):
    def render(self, state: dict) -> str:
        state = {**state, "stats": {}, "chart_paths": [], "chart_specs": []}
        facts = agent_6._extract_insight_facts(state)
        return agent_6._render_html(facts, {"source": "fallback"}, [], state)

    def test_match_is_shown_with_both_totals(self):
        html = self.render(run(SALES))
        self.assertIn("Totals match your file", html)
        self.assertIn("20,220.00", html)

    def test_unreadable_cells_and_left_out_lines_are_shown(self):
        html = self.render(run("Ram Store\n" + SALES + "2024-01-21,Tea,ask Ram\nTotal,,20220\n"))
        self.assertNotIn("Totals match your file", html)
        self.assertIn("Totals checked, with notes", html)
        self.assertIn("1 cell could not be read as a number", html)
        self.assertIn("Total,,20220", html)


if __name__ == "__main__":
    unittest.main()
