"""The sales figures reach the report, and the headline is checked against the file."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agents import agent_2, agent_3, agent_4, agent_5, agent_6
from agents.analysis import charts
from agents.agent_1 import agent1_structural_profiler
from agents.source_totals import check_sales_total
from api.services.result_builder import build_result

FOLDER = Path(__file__).parent / "sales_files"


def analyse(name: str, tamper=None) -> dict:
    """Agents 1-5 with charts in a temporary folder; `tamper` may change the stats before Agent 5."""
    with tempfile.TemporaryDirectory() as folder, \
            patch.object(agent_2, "chat_json", side_effect=RuntimeError("LLM disabled in test")), \
            patch.object(agent_3, "CLEANED_DIR", folder + "/cleaned"), patch.object(charts, "CHARTS_DIR", folder + "/charts"):
        state = {"csv_path": str(FOLDER / name), "errors": [], "run_id": "run-1"}
        for step in (agent1_structural_profiler, agent_2.agent2_semantic_tagger, agent_3.agent3_preprocessor,
                     agent_4.agent4_analysis):
            state = {**state, **step(state)}
        if tamper:
            tamper(state["stats"])
        return {**state, **agent_5.agent5_output_validator(state)}


class TestHeadlineCheck(unittest.TestCase):
    def test_every_file_agrees_with_an_independent_sum(self):
        for answer in json.loads((FOLDER / "answers.json").read_text(encoding="utf-8")):
            with self.subTest(answer["file"]):
                state = analyse(answer["file"])
                checked = check_sales_total(state)
                self.assertEqual((checked["status"], checked["source_total"]), ("match", answer["sales_total"]))
                self.assertEqual(state["errors"], [])

    def test_a_wrong_headline_stops_the_report(self):
        def tamper(stats):
            stats["sales"]["total"] += 100
        state = analyse("madeup_cafe_us_till.csv", tamper)
        self.assertFalse(state["validation_report"]["passed"])
        self.assertLess(state["data_quality"]["overall_quality_score"], 50)
        self.assertTrue(any("Total sales" in e for e in state["errors"]))


class TestOneMeaningOfSales(unittest.TestCase):
    def test_general_charts_use_the_same_amount_column(self):
        state = analyse("madeup_cafe_us_till.csv")
        self.assertEqual(state["stats"]["chart_plan"]["revenue_column"], "Total")

    def test_sales_charts_come_first(self):
        specs = analyse("madeup_grocery_india.csv")["chart_specs"]
        self.assertEqual([s["id"] for s in specs[:2]], ["sales_by_day", "sales_by_weekday"])


class TestReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = analyse("madeup_boutique_refunds.csv")
        cls.facts = agent_6._extract_insight_facts(cls.state)
        cls.narrative = agent_6._fallback_narrative(cls.facts)

    def test_the_summary_starts_with_the_money(self):
        self.assertTrue(self.narrative["executive_summary"].startswith("Total sales were 79,268.00"))
        self.assertIn("4,490.00 in refunds", self.narrative["executive_summary"])

    def test_the_report_has_a_sales_section(self):
        html = agent_6._render_html(self.facts, self.narrative, [], self.state)
        self.assertIn('id="your-sales"', html)
        for expected in ("79,268.00", "Net Amount", "Coat", "Payment"):
            self.assertIn(expected, html)

    def test_the_model_is_given_the_figures(self):
        self.assertEqual(agent_6._build_narrative_prompt_facts(self.facts)["sales"]["total"], 79268.0)

    def test_the_api_returns_the_figures(self):
        self.assertEqual(build_result("job-1", self.state, "sales.csv")["sales"]["total"], 79268.0)

    def test_the_api_returns_sentences_and_date_warnings(self):
        sales = build_result("job-1", analyse("madeup_pharmacy_early_days.csv"), "sales.csv")["sales"]
        self.assertTrue(sales["sentences"][0].startswith("Total sales were"))
        self.assertTrue(any("day or the month" in note for note in sales["date_notes"]))

    def test_other_data_has_no_sales_section(self):
        facts = {**self.facts, "sales": None}
        self.assertNotIn('id="your-sales"', agent_6._render_html(facts, self.narrative, [], self.state))


if __name__ == "__main__":
    unittest.main()
