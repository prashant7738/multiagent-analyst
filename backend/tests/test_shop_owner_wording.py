"""What a shop owner reads must be true of the file and about their sales."""

import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from agents import agent_6
from agents.analysis import charts, trends
from api.services import chat_service, rag_service
from api.services.result_builder import build_result
from tests.test_sales_in_report import analyse


def season(start, periods):
    days = pd.date_range(start, periods=periods)
    # December has twice as many sales, each a little smaller.
    frame = pd.DataFrame([(d, 90.0 if d.month == 12 else 100.0 + d.day) for d in days for _ in range(2 if d.month == 12 else 1)],
                         columns=["date", "revenue"])
    frame["date_month"], frame["date_year"] = frame["date"].dt.month, frame["date"].dt.year
    frame["date_quarter"] = frame["date"].dt.quarter
    with tempfile.TemporaryDirectory() as folder, patch.object(charts, "CHARTS_DIR", folder):
        return trends._seasonality(frame, {"revenue": {"financial_role": "revenue", "semantic_tag": "currency"}})[0]


class TestSeasons(unittest.TestCase):
    def test_no_seasonal_claim_from_less_than_two_years(self):
        self.assertNotIn("best_month", season("2024-01-01", 200)["monthly"])
        self.assertNotIn("best_quarter", season("2024-01-01", 200)["quarterly"])

    def test_the_strongest_month_is_the_one_that_sold_the_most(self):
        self.assertEqual(season("2022-01-01", 730)["monthly"]["best_month"]["month"], "Dec")


class TestWording(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = analyse("madeup_phone_shop_discounts.csv")
        cls.facts = agent_6._extract_insight_facts(cls.state)
        cls.narrative = agent_6._fallback_narrative(cls.facts)

    def test_the_headline_is_about_sales(self):
        self.assertTrue(self.narrative["bottom_line"].startswith("Total sales were 7,694.45"))
        self.assertEqual(agent_6._kpi_cards(self.facts)[0]["label"], "Total sales")

    def test_next_steps_use_the_shops_own_words(self):
        text = " ".join(self.narrative["recommendations"] + self.narrative["plain_language_insights"]
                        + list(self.narrative["story"].values()))
        self.assertIn("Headphones", text)
        self.assertNotIn("derived_", text)
        self.assertNotIn("pipeline", text)

    def test_price_after_discount_is_not_reported_as_a_discovery(self):
        pairs = [{p["col1"], p["col2"]} for p in self.state["stats"]["correlation"]["strong_pairs"]]
        self.assertNotIn({"unit_price", "derived_revenue_per_unit"}, pairs)

    def test_chat_knows_the_sales_figures(self):
        context = chat_service.build_dataset_context(build_result("job-1", self.state, "sales.csv"))
        self.assertIn("7,694.45", chat_service._fallback_answer(context, "What were my total sales?")["answer"])
        document = next(d for d in rag_service._facts_to_documents(context) if d["doc_type"] == "sales")
        self.assertIn("7,694.45", document["text"])
        self.assertIn("sales", rag_service._ALWAYS_INCLUDE_FACT_TYPES)


if __name__ == "__main__":
    unittest.main()
