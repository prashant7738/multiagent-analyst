"""Order-level questions: discounts, returns, margins and shipping."""
import pandas as pd
import matplotlib.pyplot as plt

from agents.analysis.charts import COLORS, _save
from agents.analysis.columns import (
    _categorical_cols,
    _find_boolean_col_by_phrases,
    _find_categorical_col_by_phrases,
    _find_numeric_col_by_phrases,
    _find_revenue_col,
    _revenue_label,
    _slug,
)

# ─────────────────────────────────────────────────────────────────────────────
# CROSS-DIMENSIONAL ANALYSIS (docs/known_issues.md #3)
# ─────────────────────────────────────────────────────────────────────────────
def _discount_vs_return_rate(df, schema_blueprint, quartiles=4):
    """Return rate by discount-percentage quartile bucket."""
    result = {}
    chart_candidates = []

    discount_col = _find_numeric_col_by_phrases(
        df, schema_blueprint, ["discount percentage", "discount pct", "discount rate", "discount"]
    )
    returned_col = _find_boolean_col_by_phrases(df, ["returned", "is returned", "return flag"])
    if not discount_col or not returned_col:
        return result, chart_candidates

    working = df[[discount_col, returned_col]].dropna()
    if working.empty or working[discount_col].nunique() < 2:
        return result, chart_candidates

    try:
        buckets = pd.qcut(working[discount_col], q=quartiles, duplicates="drop")
    except ValueError:
        return result, chart_candidates

    grouped = working[returned_col].groupby(buckets, observed=True).agg(["mean", "count"])
    if grouped.empty:
        return result, chart_candidates

    records = []
    for interval, row in grouped.iterrows():
        records.append({
            "discount_range": f"{interval.left:.3g}-{interval.right:.3g}",
            "return_rate_pct": round(float(row["mean"]) * 100, 2),
            "records": int(row["count"]),
        })

    result = {
        "discount_column": discount_col,
        "returned_column": returned_col,
        "buckets": records,
    }

    labels = [r["discount_range"] for r in records]
    values = [r["return_rate_pct"] for r in records]
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.bar(labels, values, color=COLORS["bars"][:len(records)], alpha=0.88)
    ax.set_xlabel(f"{discount_col} (quartile bucket)", fontsize=10)
    ax.set_ylabel("Return Rate (%)", fontsize=10)
    ax.set_title("Return Rate by Discount Quartile", fontsize=13, fontweight="bold")
    ax.tick_params(axis="x", labelsize=9)
    fig.tight_layout()
    chart_path = _save(fig, "return_rate_by_discount_quartile")
    spread = float(max(values) - min(values)) if values else 0.0
    chart_candidates.append({
        "path": chart_path, "family": "discount_return_rate",
        "score": round(min(100.0, spread * 4), 1),
        "reason": f"return rate spread across discount quartiles={spread:.1f}pp",
    })

    return result, chart_candidates


def _margin_by_category_over_time(df, schema_blueprint, max_categories=8):
    """Average profit margin % per Product_Category-style column, by month."""
    result = {}
    chart_candidates = []

    margin_col = _find_numeric_col_by_phrases(df, schema_blueprint, ["profit margin", "margin pct", "margin"])
    category_col = _find_categorical_col_by_phrases(df, schema_blueprint, ["product category", "category"])
    month_col = next((c for c in df.columns if c.endswith("_month")), None)
    if not margin_col or not category_col or not month_col:
        return result, chart_candidates

    working = df[[category_col, month_col, margin_col]].dropna()
    if working.empty:
        return result, chart_candidates

    grouped = working.groupby([category_col, month_col])[margin_col].mean().reset_index()
    if grouped.empty:
        return result, chart_candidates

    categories = list(grouped[category_col].unique())
    for cat in categories:
        rows = (
            grouped[grouped[category_col] == cat][[month_col, margin_col]]
            .rename(columns={month_col: "month", margin_col: "avg_margin_pct"})
            .round(2)
        )
        result[str(cat)] = rows.to_dict(orient="records")

    plotted_categories = categories[:max_categories]
    fig, ax = plt.subplots(figsize=(8, 4.5))
    for color, cat in zip(COLORS["bars"], plotted_categories):
        rows = result[str(cat)]
        ax.plot([r["month"] for r in rows], [r["avg_margin_pct"] for r in rows],
                marker="o", label=str(cat), color=color, linewidth=2)
    ax.set_xlabel("Month")
    ax.set_ylabel("Avg Profit Margin %")
    ax.set_title(f"Profit Margin by {category_col} Over Time", fontsize=13, fontweight="bold")
    ax.legend(fontsize=8, ncol=2)
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    fig.tight_layout()
    chart_path = _save(fig, f"margin_by_{_slug(category_col)}_over_time")
    chart_candidates.append({
        "path": chart_path, "family": "category_margin_trend",
        "score": 55.0,
        "reason": f"margin trend across {len(plotted_categories)} {category_col} groups",
    })

    return result, chart_candidates


def _discount_and_margin_by_rep(df, schema_blueprint, max_charted=15):
    """Average discount % and profit margin % per Sales_Representative-style column."""
    result = {}
    chart_candidates = []

    rep_col = _find_categorical_col_by_phrases(df, schema_blueprint, ["sales representative", "representative"])
    discount_col = _find_numeric_col_by_phrases(df, schema_blueprint, ["discount percentage", "discount"])
    margin_col = _find_numeric_col_by_phrases(df, schema_blueprint, ["profit margin", "margin"])
    if not rep_col or not discount_col or not margin_col:
        return result, chart_candidates

    nunique = df[rep_col].nunique(dropna=True)
    if nunique < 2 or nunique > 30:
        return result, chart_candidates

    grouped = (
        df.groupby(rep_col)[[discount_col, margin_col]]
        .mean()
        .rename(columns={discount_col: "avg_discount_pct", margin_col: "avg_margin_pct"})
        .reset_index()
        .round(2)
        .sort_values("avg_margin_pct", ascending=False)
    )
    result = {"rep_column": rep_col, "records": grouped.to_dict(orient="records")}

    top = grouped.head(max_charted)
    fig, ax = plt.subplots(figsize=(9, max(3, len(top) * 0.35 + 1)))
    ax.barh(top[rep_col].astype(str), top["avg_margin_pct"], color=COLORS["primary"], alpha=0.85)
    ax.set_xlabel("Avg Profit Margin %")
    ax.set_title(f"Avg Margin by {rep_col}", fontsize=13, fontweight="bold")
    ax.invert_yaxis()
    fig.tight_layout()
    chart_path = _save(fig, f"margin_by_{_slug(rep_col)}")
    spread = float(top["avg_margin_pct"].max() - top["avg_margin_pct"].min()) if not top.empty else 0.0
    chart_candidates.append({
        "path": chart_path, "family": "rep_discount_margin",
        "score": round(min(100.0, spread * 3), 1),
        "reason": f"avg margin spread across {rep_col}={spread:.1f}pp",
    })

    return result, chart_candidates


def _avg_order_value_by_segment(df, schema_blueprint):
    """Average order value (revenue per row) per Customer_Segment-style column."""
    result = {}
    chart_candidates = []

    segment_col = _find_categorical_col_by_phrases(df, schema_blueprint, ["customer segment", "segment"])
    rev_col = _find_revenue_col(df, schema_blueprint)
    if not segment_col or not rev_col:
        return result, chart_candidates

    nunique = df[segment_col].nunique(dropna=True)
    if nunique < 2 or nunique > 20:
        return result, chart_candidates

    grouped = (
        df.groupby(segment_col)[rev_col]
        .mean()
        .reset_index()
        .rename(columns={rev_col: "avg_order_value"})
        .round(2)
        .sort_values("avg_order_value", ascending=False)
    )
    result = {"segment_column": segment_col, "revenue_column": rev_col, "records": grouped.to_dict(orient="records")}

    fig, ax = plt.subplots(figsize=(7, 4))
    ax.bar(grouped[segment_col].astype(str), grouped["avg_order_value"], color=COLORS["bars"][:len(grouped)], alpha=0.88)
    ax.set_ylabel(f"Avg {_revenue_label(rev_col)}")
    ax.set_title(f"Avg Order Value by {segment_col}", fontsize=13, fontweight="bold")
    fig.tight_layout()
    chart_path = _save(fig, f"avg_order_value_by_{_slug(segment_col)}")
    mean_value = float(grouped["avg_order_value"].mean()) if not grouped.empty else 0.0
    spread = float(grouped["avg_order_value"].max() - grouped["avg_order_value"].min()) if not grouped.empty else 0.0
    chart_candidates.append({
        "path": chart_path, "family": "segment_order_value",
        "score": round(min(100.0, (spread / mean_value * 40) if mean_value else 0.0), 1),
        "reason": f"avg order value spread across {segment_col}",
    })

    return result, chart_candidates


def _shipping_cost_by_region(df, schema_blueprint):
    """Average shipping cost per Region-style column."""
    result = {}
    chart_candidates = []

    shipping_col = _find_numeric_col_by_phrases(df, schema_blueprint, ["shipping cost", "shipping"])
    region_col = _find_categorical_col_by_phrases(df, schema_blueprint, ["region"])
    if not shipping_col or not region_col:
        return result, chart_candidates

    nunique = df[region_col].nunique(dropna=True)
    if nunique < 2 or nunique > 20:
        return result, chart_candidates

    grouped = (
        df.groupby(region_col)[shipping_col]
        .mean()
        .reset_index()
        .rename(columns={shipping_col: "avg_shipping_cost"})
        .round(2)
        .sort_values("avg_shipping_cost", ascending=False)
    )
    result = {"region_column": region_col, "shipping_column": shipping_col, "records": grouped.to_dict(orient="records")}

    fig, ax = plt.subplots(figsize=(7, 4))
    ax.bar(grouped[region_col].astype(str), grouped["avg_shipping_cost"], color=COLORS["bars"][:len(grouped)], alpha=0.88)
    ax.set_ylabel("Avg Shipping Cost")
    ax.set_title(f"Avg Shipping Cost by {region_col}", fontsize=13, fontweight="bold")
    fig.tight_layout()
    chart_path = _save(fig, f"avg_shipping_cost_by_{_slug(region_col)}")
    mean_value = float(grouped["avg_shipping_cost"].mean()) if not grouped.empty else 0.0
    spread = float(grouped["avg_shipping_cost"].max() - grouped["avg_shipping_cost"].min()) if not grouped.empty else 0.0
    chart_candidates.append({
        "path": chart_path, "family": "region_shipping_cost",
        "score": round(min(100.0, (spread / mean_value * 40) if mean_value else 0.0), 1),
        "reason": f"avg shipping cost spread across {region_col}",
    })

    return result, chart_candidates


def _shipping_lead_time_analysis(df, schema_blueprint):
    lead_time_col = "derived_days_to_ship"
    if lead_time_col not in df.columns:
        return {}, []

    lead_time = pd.to_numeric(df[lead_time_col], errors="coerce")
    valid = lead_time.dropna()
    if valid.empty:
        return {}, []

    result = {
        "column": lead_time_col,
        "distribution": {
            "count": int(valid.size),
            "mean_days": round(float(valid.mean()), 2),
            "median_days": round(float(valid.median()), 2),
            "min_days": round(float(valid.min()), 2),
            "max_days": round(float(valid.max()), 2),
        },
        "by_dimension": {},
    }
    chart_candidates = []

    fig, ax = plt.subplots(figsize=(7, 4))
    ax.hist(valid, bins=min(20, max(5, valid.nunique())), color=COLORS["primary"], alpha=0.88)
    ax.set_xlabel("Days to Ship")
    ax.set_ylabel("Orders")
    ax.set_title("Shipping Lead-Time Distribution", fontsize=13, fontweight="bold")
    fig.tight_layout()
    chart_path = _save(fig, "shipping_lead_time_distribution")
    chart_candidates.append({
        "path": chart_path,
        "family": "shipping_lead_time",
        "score": round(min(100.0, max(15.0, float(valid.std()) * 10)), 1),
        "reason": "shipping lead-time distribution",
    })

    for dimension in _categorical_cols(df, schema_blueprint):
        if dimension not in df.columns or not 2 <= df[dimension].nunique(dropna=True) <= 20:
            continue
        grouped = (
            pd.DataFrame({dimension: df[dimension], lead_time_col: lead_time})
            .dropna()
            .groupby(dimension)[lead_time_col]
            .agg(["mean", "median", "count"])
            .reset_index()
            .rename(columns={"mean": "mean_days", "median": "median_days", "count": "orders"})
            .sort_values("mean_days", ascending=False)
        )
        result["by_dimension"][dimension] = {
            "top": grouped.head(5).to_dict(orient="records"),
            "bottom": grouped.tail(5).to_dict(orient="records"),
        }

    return result, chart_candidates
