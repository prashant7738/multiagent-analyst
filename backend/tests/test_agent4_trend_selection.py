import unittest

import numpy as np
import pandas as pd

from agents.analysis import trends
from agents.analysis.correlation import _correlation


class TestAgent4TrendSelection(unittest.TestCase):
    def test_correlation_includes_all_numeric_cols_and_excludes_date_parts(self):
        # Correlation should be schema-driven (any analysis-eligible numeric
        # column), not restricted to a fixed business-metric name whitelist -
        # otherwise datasets that aren't shaped like a sales CSV lose out.
        frame = pd.DataFrame({
            "order_date_year": [2022, 2022, 2023, 2023],
            "order_date_month": [1, 2, 1, 2],
            "order_date_quarter": [1, 1, 1, 1],
            "quantity": [1, 2, 3, 4],
            "unit_price": [10, 20, 30, 40],
            "total_sales": [10, 40, 90, 160],
            "unrelated_numeric_field": [4, 1, 3, 2],
        })

        correlation, _ = _correlation(frame, {})

        self.assertEqual(
            set(correlation["pearson"]),
            {"quantity", "unit_price", "total_sales", "unrelated_numeric_field"},
        )

    def test_regression_does_not_emit_date_parts_as_targets(self):
        frame = pd.DataFrame({
            "order_date_year": [2022, 2022, 2023, 2023],
            "order_date_month": [1, 2, 1, 2],
            "quantity": [4, 1, 3, 2],
        })

        regression, _ = trends._regression_trends(frame, {})

        self.assertNotIn("order_date_year", regression)
        self.assertNotIn("order_date_month", regression)
        self.assertEqual(regression["quantity"]["x_axis"], "order_date_year_month_index")
        self.assertTrue(np.isfinite(regression["quantity"]["r_squared"]))


if __name__ == "__main__":
    unittest.main()