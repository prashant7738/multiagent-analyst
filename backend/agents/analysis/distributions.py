"""How values are spread: summaries, category shares and histograms."""
import math

import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker

from agents.analysis.charts import COLORS, _save
from agents.analysis.columns import _categorical_cols, _find_revenue_col, _numeric_cols, _revenue_label, _slug
from agents.report_style import humanize_number

# ─────────────────────────────────────────────────────────────────────────────
# DESCRIPTIVE STATISTICS
# ─────────────────────────────────────────────────────────────────────────────

def _defined(value) -> float:
    """Round a statistic, using 0 where it has no value.

    Spread and shape are undefined for a column that never varies or has very few
    rows, e.g. the month column of a file covering a single month. That is normal
    data, not a calculation error, so it must not reach validation as NaN.
    """
    value = float(value)
    return round(value, 4) if math.isfinite(value) else 0.0


def _descriptive_stats(df, schema_blueprint):
    result = {}
    for col in _numeric_cols(df, schema_blueprint):
        s = df[col].dropna().astype(float)
        if len(s) == 0:
            continue
        result[col] = {
            "count":    int(s.count()),
            "mean":     round(float(s.mean()), 4),
            "median":   round(float(s.median()), 4),
            "std":      _defined(s.std()),
            "variance": _defined(s.var()),
            "min":      round(float(s.min()), 4),
            "max":      round(float(s.max()), 4),
            "q1":       round(float(s.quantile(0.25)), 4),
            "q3":       round(float(s.quantile(0.75)), 4),
            "skewness": _defined(s.skew()),
            "kurtosis": _defined(s.kurt()),
        }
    return result


# ─────────────────────────────────────────────────────────────────────────────

# Above this many distinct categories, a one-bar-per-category chart is
# illegible regardless of the physical size cap - collapse the long tail into
# a single "Other" bucket instead (chosen per chart type: category charts get
# top-N+Other; time-series charts get coarser-grain aggregation, see
# _growth_rates below). Not a skip - the reader should still see a chart.
CATEGORY_CHART_MAX_BARS = 15
CATEGORY_CHART_TOP_N = 14


def _category_distributions(df, schema_blueprint):
    result = {}
    chart_candidates = []

    for col in _categorical_cols(df, schema_blueprint):
        counts = df[col].value_counts(dropna=False)
        pct    = (counts / len(df) * 100).round(2)
        dist   = pd.DataFrame({"count": counts, "pct": pct}).reset_index()
        dist.columns = [col, "count", "pct"]
        result[col] = dist.to_dict(orient="records")

        if len(counts) <= CATEGORY_CHART_MAX_BARS:
            chart_counts = counts
        else:
            top = counts.nlargest(CATEGORY_CHART_TOP_N)
            other_total = counts.sum() - top.sum()
            chart_counts = pd.concat([top, pd.Series({"Other": other_total})])
        chart_pct = (chart_counts / len(df) * 100).round(2)

        # Use explicit Python str() to avoid pandas 3.x StringDtype / pd.NA
        # values reaching matplotlib's category converter as floats.
        x_labels = [str(v) for v in chart_counts.index]
        # The report scales this PNG down to ~640px wide, so a figure that grows
        # 1"/bar turns 15 bars into unreadable mush. Cap the width and truncate
        # long category names instead.
        n_bars = len(chart_counts)
        fig, ax = plt.subplots(figsize=(min(max(6, n_bars * 0.7), 13), 4))
        bar_colors = [COLORS["bars"][i % len(COLORS["bars"])] for i in range(n_bars)]
        bars = ax.bar(x_labels, chart_counts.values, color=bar_colors, alpha=0.88)
        # On-bar % labels only when there are few enough bars to space them out;
        # past that they collide into each other (mirrors the interactive charts,
        # which label only <=8 bars). Skip sub-1% slivers so a long tail of
        # "0.0%"/"0.1%" doesn't stack up along the baseline either way.
        if n_bars <= 8:
            for bar, p in zip(bars, chart_pct.values):
                if p < 1.0:
                    continue
                ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height(),
                        f"{p:.0f}%" if p >= 10 else f"{p:.1f}%",
                        ha="center", va="bottom", fontsize=9)
        title = f"Distribution of {col}"
        if len(chart_counts) < len(counts):
            title += f" (top {CATEGORY_CHART_TOP_N} + Other, {len(counts)} categories total)"
        ax.set_title(title, fontsize=13, fontweight="bold")
        ax.set_ylabel("Count", fontsize=10)
        ax.set_xticks(range(n_bars))
        ax.set_xticklabels(
            [s if len(s) <= 16 else s[:15] + "…" for s in x_labels],
            rotation=40, ha="right", fontsize=8,
        )
        fig.tight_layout()
        dist_path = _save(fig, f"dist_{col.lower()}")
        # A distribution that's far from uniform (one category dominating
        # or a long tail) is more worth showing than a near-even split.
        uniform_pct = 100.0 / len(counts)
        imbalance = float(pct.max()) - uniform_pct
        chart_candidates.append({
            "path": dist_path, "family": "category_distribution",
            "score": round(max(15.0, min(100.0, imbalance)), 1),
            "reason": f"{col} top share={pct.max():.1f}% vs uniform={uniform_pct:.1f}%",
        })

    return result, chart_candidates


# ─────────────────────────────────────────────────────────────────────────────
# DISTRIBUTION CHARTS (box + histogram for key numeric cols)
# ─────────────────────────────────────────────────────────────────────────────

def _distribution_charts(df, schema_blueprint):
    chart_candidates = []
    num_cols = _numeric_cols(df, schema_blueprint)[:6]

    if not num_cols:
        return chart_candidates

    # Standardize each column (z-score) before combining them on one boxplot.
    # Numeric columns are rarely on the same scale (e.g. price in currency vs.
    # a percentage vs. a raw count) - plotting raw values together lets the
    # largest-magnitude column dominate the axis and flattens the rest into
    # invisible lines. Standardizing puts every column's spread/skew on a
    # comparable footing so the chart is actually readable.
    data = []
    for col in num_cols:
        s = df[col].dropna().astype(float)
        std = s.std()
        data.append(((s - s.mean()) / std).values if std > 0 else (s - s.mean()).values)

    fig, ax = plt.subplots(figsize=(max(8, len(num_cols)*1.5), 5))
    bp = ax.boxplot(data, patch_artist=True, notch=False)
    for patch, color in zip(bp["boxes"], COLORS["bars"]):
        patch.set_facecolor(color)
        patch.set_alpha(0.7)
    ax.axhline(0, color="gray", linewidth=0.8, linestyle="--")
    ax.set_xticks(range(1, len(num_cols)+1))
    ax.set_xticklabels(num_cols, rotation=30, ha="right", fontsize=9)
    ax.set_ylabel("Standardized value (z-score)", fontsize=10)
    ax.set_title("Numeric Columns — Distribution Comparison (standardized)", fontsize=13, fontweight="bold")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    fig.tight_layout()
    boxplot_path = _save(fig, "boxplot_numeric_cols")
    chart_candidates.append({
        "path": boxplot_path, "family": "distribution_boxplot",
        "score": 55.0,
        "reason": f"overview across {len(num_cols)} numeric columns",
    })

    rev_col = _find_revenue_col(df, schema_blueprint)
    if rev_col and pd.api.types.is_numeric_dtype(df[rev_col]):
        s = df[rev_col].dropna().astype(float)
        label = _revenue_label(rev_col)
        fig, ax = plt.subplots(figsize=(7, 4))
        ax.hist(s, bins=min(20, len(s)), color=COLORS["primary"], alpha=0.8, edgecolor="white")
        ax.axvline(s.mean(),   color=COLORS["accent"],  linewidth=2, linestyle="--", label=f"Mean: {s.mean():,.0f}")
        ax.axvline(s.median(), color=COLORS["warning"], linewidth=2, linestyle="-",  label=f"Median: {s.median():,.0f}")
        ax.set_title(f"{label} Distribution", fontsize=13, fontweight="bold")
        ax.set_xlabel(label, fontsize=10)
        ax.set_ylabel("Frequency", fontsize=10)
        ax.legend(fontsize=9)
        ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
        fig.tight_layout()
        hist_path = _save(fig, f"{_slug(label)}_histogram")
        # A skewed distribution (long tail of high/low values) is more worth
        # showing than a plain, roughly-symmetric bell curve.
        skew_score = min(100.0, abs(float(s.skew())) * 15 + 35)
        chart_candidates.append({
            "path": hist_path, "family": "revenue_histogram",
            "score": round(skew_score, 1),
            "reason": f"{label} skewness={s.skew():.2f}",
        })

    return chart_candidates


# ─────────────────────────────────────────────────────────────────────────────
# DERIVED METRICS CHARTS
# ─────────────────────────────────────────────────────────────────────────────

def _derived_metrics_charts(df):
    chart_candidates = []

    derived_cols = [c for c in df.columns if c.startswith("derived_")
                    and pd.api.types.is_numeric_dtype(df[c])]

    if not derived_cols:
        return chart_candidates

    margin_col = next((c for c in derived_cols if "margin" in c), None)
    month_col  = next((c for c in df.columns if c.endswith("_month")), None)

    if margin_col and month_col:
        monthly = df.groupby(month_col)[margin_col].mean().reset_index()
        if len(monthly) >= 2:
            fig, ax = plt.subplots(figsize=(8, 4))
            ax.plot(monthly[month_col].astype(str), monthly[margin_col],
                    marker="o", color=COLORS["purple"], linewidth=2.5, markersize=7)
            ax.axhline(monthly[margin_col].mean(), color="gray",
                       linestyle="--", linewidth=1, label=f"Avg: {monthly[margin_col].mean():.1f}%")
            ax.set_title("Profit Margin % Over Time", fontsize=13, fontweight="bold")
            ax.set_xlabel("Month")
            ax.set_ylabel("Profit Margin %")
            ax.legend(fontsize=9)
            ax.grid(axis="y", linestyle="--", alpha=0.4)
            fig.tight_layout()
            margin_path = _save(fig, "profit_margin_trend")
            margin_mean = monthly[margin_col].mean()
            cv = float(monthly[margin_col].std() / abs(margin_mean)) if margin_mean else 0.0
            chart_candidates.append({
                "path": margin_path, "family": "derived_margin_trend",
                "score": round(min(100.0, cv * 200 + 30), 1),
                "reason": f"margin CV={cv:.2f}",
            })

    if len(derived_cols) >= 2:
        # Each derived metric can be on a wildly different unit (currency profit
        # vs. a percentage margin vs. a raw quantity), so a single shared y-axis
        # bar chart is misleading - one metric's scale swamps the others. Give
        # each metric its own small subplot instead; actual values stay visible
        # and comparable within their own scale.
        cols_to_plot = derived_cols[:6]
        fig, axes = plt.subplots(1, len(cols_to_plot),
                                  figsize=(max(7, len(cols_to_plot) * 2.2), 4))
        if len(cols_to_plot) == 1:
            axes = [axes]
        for ax, col, color in zip(axes, cols_to_plot, COLORS["bars"]):
            val = df[col].mean()
            label = col.replace("derived_", "").replace("_", " ").title()
            ax.bar([label], [val], color=color, alpha=0.88, width=0.5)
            # humanize_number ("16.0M") instead of "16,047,501.1" + a "1e7" axis
            # offset that otherwise overlaps the panel title in these narrow subplots.
            ax.text(0, val, humanize_number(val), ha="center",
                    va="bottom" if val >= 0 else "top", fontsize=9)
            ax.ticklabel_format(axis="y", style="plain", useOffset=False)
            ax.yaxis.set_major_formatter(
                mticker.FuncFormatter(lambda x, _: humanize_number(x)))
            ax.tick_params(axis="y", labelsize=7)
            ax.set_title(label, fontsize=10)
            ax.set_xticks([])
            ax.margins(y=0.18)
        fig.suptitle("Derived Business Metrics — Averages", fontsize=13, fontweight="bold")
        fig.tight_layout()
        summary_path = _save(fig, "derived_metrics_summary")
        chart_candidates.append({
            "path": summary_path, "family": "derived_metrics_summary",
            "score": 40.0,
            "reason": f"averages across {len(cols_to_plot)} derived metrics",
        })

    return chart_candidates
