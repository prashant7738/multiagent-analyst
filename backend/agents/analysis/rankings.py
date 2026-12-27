"""Best and worst groups by revenue or profit."""
import re

import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker

from agents.analysis.charts import COLORS, _save
from agents.analysis.columns import _categorical_cols, _find_revenue_col, _numeric_cols, _revenue_label, _slug

# ─────────────────────────────────────────────────────────────────────────────
# TOP / BOTTOM N RANKINGS
# ─────────────────────────────────────────────────────────────────────────────

# docs/known_issues.md #3: Region/Product_Category/Customer_Segment/
# Sales_Representative-style dimensions were never guaranteed a ranking slot -
# they simply lost the "top 3 most differentiated" selection race against
# noisier columns (e.g. Customer_City, Product_Name). Matched by keyword
# (not hardcoded exact column names) so it generalizes to similarly-named
# columns in other datasets.
PRIORITY_DIMENSION_KEYWORDS = ("region", "category", "segment", "representative")
MAX_RANKING_DIMENSIONS = 6  # was an unconditional top-3; raised to leave room for priority dims


def _is_priority_dimension(col):
    tokens = re.findall(r"[a-z0-9]+", col.lower())
    return any(kw in tokens for kw in PRIORITY_DIMENSION_KEYWORDS)


def _select_ranking_dimensions(df, cat_cols, metric_col):
    """Pick categorical columns to rank `metric_col` by.

    Business-priority dimensions (region/category/segment/representative-style
    columns, matched by keyword) always get a slot if they pass the basic
    cardinality sanity check, topped up with the most metric-differentiated of
    the rest, up to MAX_RANKING_DIMENSIONS total. A column with <2 unique
    values can't be ranked; one with >20 groups makes "bottom N" meaningless
    single-row noise rather than a real underperformer.
    """
    priority_cols = []
    other_candidates = []
    for cat_col in cat_cols:
        nunique = df[cat_col].nunique(dropna=True)
        if nunique < 2 or nunique > 20:
            continue
        totals = df.groupby(cat_col)[metric_col].sum()
        grand_total = totals.sum()
        if grand_total == 0:
            continue
        shares = totals / grand_total * 100
        spread = float(shares.max() - shares.min())
        if _is_priority_dimension(cat_col):
            priority_cols.append(cat_col)
        else:
            other_candidates.append((cat_col, spread))

    other_candidates.sort(key=lambda c: c[1], reverse=True)
    remaining_slots = max(0, MAX_RANKING_DIMENSIONS - len(priority_cols))
    return priority_cols + [c for c, _ in other_candidates[:remaining_slots]]


def _find_profit_col(df, schema_blueprint):
    """Locate the primary profit column, explicitly excluding margin/percentage
    columns (e.g. "Profit_Margin") so profit breakdowns sum an absolute
    currency amount, not a percentage."""
    numeric_cols = _numeric_cols(df, schema_blueprint)
    exact = [c for c in numeric_cols if c.lower() == "profit"]
    if exact:
        return exact[0]
    for col in numeric_cols:
        tokens = re.findall(r"[a-z0-9]+", col.lower())
        if "profit" in tokens and "margin" not in tokens:
            return col
    return None


def _top_bottom_rankings(df, schema_blueprint, n=5):
    result = {}
    chart_candidates = []

    rev_col = _find_revenue_col(df, schema_blueprint)
    if not rev_col or not pd.api.types.is_numeric_dtype(df[rev_col]):
        return result, chart_candidates

    label = _revenue_label(rev_col)
    slug = _slug(label)
    cat_cols = _categorical_cols(df, schema_blueprint)
    selected_cat_cols = _select_ranking_dimensions(df, cat_cols, rev_col)

    for cat_col in selected_cat_cols:
        grouped = (
            df.groupby(cat_col)[rev_col]
            .agg(["sum", "mean", "count"])
            .reset_index()
            .rename(columns={"sum": "total_revenue", "mean": "avg_revenue", "count": "records"})
            .sort_values("total_revenue", ascending=False)
        )
        grouped["revenue_share_pct"] = (
            grouped["total_revenue"] / grouped["total_revenue"].sum() * 100
        ).round(2)

        top_n    = grouped.head(n)
        bottom_n = grouped.tail(n)

        result[cat_col] = {
            "top":    top_n.to_dict(orient="records"),
            "bottom": bottom_n.to_dict(orient="records"),
            "total_categories": len(grouped),
            "metric_label": label,
        }

        fig, ax = plt.subplots(figsize=(8, max(3, len(top_n) * 0.6 + 1)))
        bars = ax.barh(
            top_n[cat_col].astype(str),
            top_n["total_revenue"],
            color=COLORS["bars"][:len(top_n)],
            alpha=0.88,
        )
        for bar, pct in zip(bars, top_n["revenue_share_pct"]):
            ax.text(bar.get_width(), bar.get_y() + bar.get_height()/2,
                    f"  {pct:.1f}%", va="center", fontsize=9)
        ax.set_xlabel(f"Total {label}", fontsize=10)
        ax.set_title(f"Top {n} {cat_col} by {label}", fontsize=13, fontweight="bold")
        ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
        ax.invert_yaxis()
        fig.tight_layout()
        ranking_path = _save(fig, f"top_{n}_{cat_col.lower()}_{slug}")
        spread = float(grouped["revenue_share_pct"].max() - grouped["revenue_share_pct"].min())
        chart_candidates.append({
            "path": ranking_path, "family": "top_bottom_ranking",
            "score": round(min(100.0, spread), 1),
            "reason": f"{cat_col} revenue share spread={spread:.1f}pp",
        })

    return result, chart_candidates


def _profit_breakdown_by_dimension(df, schema_blueprint, n=5):
    """Same ranking treatment as `_top_bottom_rankings` but for profit instead
    of revenue - kept as a separate stats key (`profit_breakdown`) rather than
    reshaping `top_bottom`'s existing dict, so existing consumers of
    `total_revenue`/`avg_revenue`/`revenue_share_pct` are unaffected."""
    result = {}
    chart_candidates = []

    profit_col = _find_profit_col(df, schema_blueprint)
    if not profit_col or not pd.api.types.is_numeric_dtype(df[profit_col]):
        return result, chart_candidates

    label = profit_col.replace("_", " ").strip().title()
    slug = _slug(label)
    cat_cols = _categorical_cols(df, schema_blueprint)
    selected_cat_cols = _select_ranking_dimensions(df, cat_cols, profit_col)

    for cat_col in selected_cat_cols:
        grouped = (
            df.groupby(cat_col)[profit_col]
            .agg(["sum", "mean", "count"])
            .reset_index()
            .rename(columns={"sum": "total_profit", "mean": "avg_profit", "count": "records"})
            .sort_values("total_profit", ascending=False)
        )
        total = grouped["total_profit"].sum()
        grouped["profit_share_pct"] = (grouped["total_profit"] / total * 100).round(2) if total else 0.0

        top_n = grouped.head(n)
        bottom_n = grouped.tail(n)

        result[cat_col] = {
            "top": top_n.to_dict(orient="records"),
            "bottom": bottom_n.to_dict(orient="records"),
            "total_categories": len(grouped),
            "metric_label": label,
        }

        fig, ax = plt.subplots(figsize=(8, max(3, len(top_n) * 0.6 + 1)))
        bars = ax.barh(
            top_n[cat_col].astype(str),
            top_n["total_profit"],
            color=COLORS["bars"][:len(top_n)],
            alpha=0.88,
        )
        for bar, pct in zip(bars, top_n["profit_share_pct"]):
            ax.text(bar.get_width(), bar.get_y() + bar.get_height()/2,
                    f"  {pct:.1f}%", va="center", fontsize=9)
        ax.set_xlabel(f"Total {label}", fontsize=10)
        ax.set_title(f"Top {n} {cat_col} by {label}", fontsize=13, fontweight="bold")
        ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
        ax.invert_yaxis()
        fig.tight_layout()
        chart_path = _save(fig, f"top_{n}_{cat_col.lower()}_{slug}")
        spread = float(grouped["profit_share_pct"].max() - grouped["profit_share_pct"].min()) if not grouped.empty else 0.0
        chart_candidates.append({
            "path": chart_path, "family": "profit_breakdown",
            "score": round(min(100.0, spread), 1),
            "reason": f"{cat_col} profit share spread={spread:.1f}pp",
        })

    return result, chart_candidates
