"""Decides which analyses and charts this table has the columns for."""
import pandas as pd

from agents.analysis.columns import (
    _categorical_cols,
    _datetime_cols,
    _find_boolean_col_by_phrases,
    _find_categorical_col_by_phrases,
    _find_numeric_col_by_phrases,
    _find_revenue_col,
    _numeric_cols,
)
from agents.analysis.rankings import _find_profit_col


def _build_chart_plan(df, schema_blueprint):
    numeric_cols = _numeric_cols(df, schema_blueprint)
    categorical_cols = _categorical_cols(df, schema_blueprint)
    datetime_cols = _datetime_cols(df, schema_blueprint)
    revenue_col = _find_revenue_col(df, schema_blueprint)
    profit_col = _find_profit_col(df, schema_blueprint)
    derived_cols = [c for c in df.columns if c.startswith("derived_") and pd.api.types.is_numeric_dtype(df[c])]

    time_axis_cols = [c for c in df.columns if c.endswith(("_year", "_month", 
        "_quarter", "_day", "_day_of_week", "_is_weekend", "_week_of_year"))]
    has_time_axis = bool(datetime_cols or time_axis_cols)
    month_col_present = any(c.endswith("_month") for c in df.columns)

    discount_col = _find_numeric_col_by_phrases(
        df, schema_blueprint, ["discount percentage", "discount pct", "discount rate", "discount"]
    )
    returned_col = _find_boolean_col_by_phrases(df, ["returned", "is returned", "return flag"])
    margin_col = _find_numeric_col_by_phrases(df, schema_blueprint, ["profit margin", "margin pct", "margin"])
    category_col = _find_categorical_col_by_phrases(df, schema_blueprint, ["product category", "category"])
    rep_col = _find_categorical_col_by_phrases(df, schema_blueprint, ["sales representative", "representative"])
    segment_col = _find_categorical_col_by_phrases(df, schema_blueprint, ["customer segment", "segment"])
    region_col = _find_categorical_col_by_phrases(df, schema_blueprint, ["region"])
    shipping_col = _find_numeric_col_by_phrases(df, schema_blueprint, ["shipping cost", "shipping"])
    lead_time_col = "derived_days_to_ship" if "derived_days_to_ship" in df.columns else None

    if revenue_col and has_time_axis and categorical_cols:
        dataset_type = "sales_timeseries"
    elif revenue_col and categorical_cols:
        dataset_type = "sales_categorical"
    elif has_time_axis and numeric_cols:
        dataset_type = "time_series"
    elif categorical_cols and numeric_cols:
        dataset_type = "mixed_analytics"
    elif numeric_cols:
        dataset_type = "numeric_table"
    elif categorical_cols:
        dataset_type = "categorical_table"
    else:
        dataset_type = "general_table"

    return {
        "dataset_type": dataset_type,
        "numeric_columns": numeric_cols,
        "categorical_columns": categorical_cols,
        "datetime_columns": datetime_cols,
        "revenue_column": revenue_col,
        "profit_column": profit_col,
        "derived_columns": derived_cols,
        "has_time_axis": has_time_axis,
        "chart_families": {
            "descriptive": True,
            "correlation": len(numeric_cols) >= 2,
            "growth_rates": bool(revenue_col and has_time_axis),
            "top_bottom": bool(revenue_col and categorical_cols),
            "profit_breakdown": bool(profit_col and categorical_cols),
            "seasonality": bool(revenue_col and has_time_axis),
            "anomalies": len(numeric_cols) >= 1,
            "distributions": len(categorical_cols) >= 1,
            "regression": bool(revenue_col and has_time_axis),
            "distribution_charts": len(numeric_cols) >= 1,
            "derived_metrics": len(derived_cols) >= 1,
            "discount_return_rate": bool(discount_col and returned_col),
            "category_margin_trend": bool(margin_col and category_col and month_col_present),
            "rep_discount_margin": bool(rep_col and discount_col and margin_col),
            "segment_order_value": bool(segment_col and revenue_col),
            "region_shipping_cost": bool(shipping_col and region_col),
            "shipping_lead_time": bool(lead_time_col),
        },
    }
