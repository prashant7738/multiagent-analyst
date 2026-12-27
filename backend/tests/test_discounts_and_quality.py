"""An ordinary shop file must not be marked down, or have its discount taken off twice."""

import unittest

import pandas as pd

from agents.agent_3 import _derive_business_metrics, _reconcile_derived_metrics
from agents.analysis.quality import _check_formula_reconciliation, _detect_data_quality_issues
from agents.agent_6 import _extract_numeric_claims
from tests.test_sales_in_report import analyse


def shop(revenue_name, revenue):
    return pd.DataFrame({"units": [2, 1, 4, 3, 5] * 4, "unit_price": [50.0, 200.0, 30.0, 80.0, 60.0] * 4,
                         "discount": [10.0, 20.0, 0.0, 24.0, 30.0] * 4, revenue_name: revenue * 4})


NET = [90.0, 180.0, 120.0, 216.0, 270.0]
GROSS = [100.0, 200.0, 120.0, 240.0, 300.0]


class TestDiscounts(unittest.TestCase):
    def test_discount_is_not_taken_off_a_net_amount_again(self):
        result, _, _ = _derive_business_metrics(shop("net_sales", NET))
        self.assertNotIn("derived_revenue_after_discount", result)
        self.assertAlmostEqual(result["derived_discount_pct"].iloc[0], 10.0)

    def test_discount_is_taken_off_a_gross_amount(self):
        result, _, _ = _derive_business_metrics(shop("revenue", GROSS))
        self.assertEqual(result["derived_revenue_after_discount"].tolist()[:5], NET)

    def test_nothing_is_guessed_when_the_file_does_not_settle_it(self):
        result, _, _ = _derive_business_metrics(shop("revenue", GROSS).drop(columns=["units"]))
        self.assertNotIn("derived_revenue_after_discount", result)
        self.assertNotIn("derived_discount_pct", result)

    def test_a_discount_is_not_a_wrong_formula(self):
        result, _, mapping = _derive_business_metrics(shop("net_sales", NET))
        self.assertEqual(_reconcile_derived_metrics(result, mapping)[1], [])


class TestQualityScore(unittest.TestCase):
    def test_discount_money_above_100_is_not_an_error(self):
        frame = pd.DataFrame({"discount": [5.0, 20.0, 60.0, 150.0]})
        self.assertEqual(_detect_data_quality_issues(frame, {})["issues_by_rule"], {})

    def test_discount_percent_above_100_is_an_error(self):
        frame = pd.DataFrame({"discount_pct": [5.0, 20.0, 60.0, 150.0]})
        self.assertEqual(sum(_detect_data_quality_issues(frame, {})["issues_by_rule"].values()), 1)

    def test_a_clean_discount_file_scores_well(self):
        self.assertGreater(analyse("madeup_phone_shop_discounts.csv")["data_quality"]["overall_quality_score"], 95)

    def test_selling_the_same_thing_twice_is_not_marked_down(self):
        quality = analyse("madeup_bakery_same_sale_twice.csv")["data_quality"]
        self.assertGreater(quality["overall_quality_score"], 95)

    def test_missing_role_is_accepted(self):
        self.assertEqual(_check_formula_reconciliation(pd.DataFrame({"a": [1]}), {"a": {"financial_role": None}}), {})


class TestClaims(unittest.TestCase):
    def test_dates_are_not_claims(self):
        self.assertEqual(_extract_numeric_claims("Sales were 1,250.50 from 30 March 2024 to 2024-04-12."), [1250.5])


if __name__ == "__main__":
    unittest.main()
