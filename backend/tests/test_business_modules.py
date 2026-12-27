"""Agent 4 = general statistics + one module per kind of business file."""
import contextlib
import io
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from agents import agent_4
from agents.analysis import business, charts
from agents.chart_spec import make_spec

LOANS = pd.DataFrame({
    "loan_id": range(1, 41),
    "issue_date": pd.date_range("2024-01-01", periods=40),
    "loan_amount": [1000.0 + 25 * i for i in range(40)],
})
SALES = pd.DataFrame({
    "date": pd.date_range("2024-01-01", periods=40),
    "item": ["Tea", "Cake"] * 20,
    "total": [3.0 + i for i in range(40)],
})


def analyse(frame: pd.DataFrame) -> dict:
    with tempfile.TemporaryDirectory() as folder, patch.object(charts, "CHARTS_DIR", folder), \
            contextlib.redirect_stdout(io.StringIO()):
        return agent_4.agent4_analysis({"cleaned_df": frame, "schema_blueprint": {}, "errors": []})


def loan_module() -> business.BusinessModule:
    return business.BusinessModule(
        name="loans",
        analyze=lambda frame, schema: {"lent": float(frame["loan_amount"].sum())} if "loan_amount" in frame else None,
        charts=lambda result: [make_spec(
            spec_id="lent", family="money_lent", chart_type="line", title="Money lent", why_it_matters="Lending by day.",
            data={"x": ["Mon", "Tue"], "y": [1.0, 2.0]}, priority=1000,
        )],
    )


class TestBusinessModules(unittest.TestCase):
    def test_a_loan_file_gets_general_statistics_only(self):
        stats = analyse(LOANS)["stats"]
        self.assertIsNone(stats["sales"])
        self.assertIn("loan_amount", stats["descriptive"])

    def test_a_new_module_needs_no_change_to_agent_4(self):
        with patch.object(business, "MODULES", (*business.MODULES, loan_module())):
            result = analyse(LOANS)
        self.assertEqual(result["stats"]["loans"], {"lent": float(LOANS["loan_amount"].sum())})
        self.assertIn("Money lent", [spec["title"] for spec in result["chart_specs"]])

    def test_a_file_belongs_to_the_first_module_that_recognises_it(self):
        everything = business.BusinessModule(name="other", analyze=lambda frame, schema: {"x": 1}, charts=lambda r: [])
        with patch.object(business, "MODULES", (*business.MODULES, everything)):
            stats = analyse(SALES)["stats"]
        self.assertTrue(stats["sales"])
        self.assertIsNone(stats["other"])


class TestTinyFiles(unittest.TestCase):
    def test_too_few_whole_numbers_to_measure_shape_is_not_a_crash(self):
        for rows in (1, 2, 3):
            with self.subTest(rows=rows):
                frame = pd.DataFrame({"qty": pd.Series([1, 2, 4][:rows], dtype="Int64")})
                self.assertEqual(analyse(frame)["stats"]["descriptive"]["qty"]["count"], rows)


if __name__ == "__main__":
    unittest.main()
