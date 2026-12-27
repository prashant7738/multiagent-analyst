"""Change over time: growth, seasons and straight-line trends."""
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from scipy import stats as scipy_stats

from agents.analysis.charts import COLORS, MAX_TIME_SERIES_CHART_POINTS, _save
from agents.analysis.columns import (
    _find_revenue_col,
    _has_meaningful_variation,
    _is_date_derived,
    _numeric_cols,
    _revenue_label,
    _slug,
)
from agents.report_style import humanize_number

# ─────────────────────────────────────────────────────────────────────────────
# GROWTH RATES (MoM and QoQ)
# ─────────────────────────────────────────────────────────────────────────────

def _time_series_movement_text(chart_data, value_col, growth_col, value_label, period_word):
    """Plain-language (descriptive, diagnostic) for a bar + growth-line time chart,
    grounded in this data's real start/end, up-vs-down periods and biggest swings.

    Legacy growth charts otherwise carry only a generic one-liner and no
    "why does it look like this" read — this fills both in from the actual series.
    """
    try:
        d = chart_data.dropna(subset=[value_col]).reset_index(drop=True)
    except Exception:  # noqa: BLE001 — narration is best-effort, never fatal
        return "", ""
    n = len(d)
    if n < 2:
        return "", ""
    noun = {"monthly": "month", "quarterly": "quarter", "yearly": "year"}.get(
        str(period_word).lower(), "period")
    first_v, last_v = float(d[value_col].iloc[0]), float(d[value_col].iloc[-1])
    first_lbl, last_lbl = str(d["label"].iloc[0]), str(d["label"].iloc[-1])
    net_pct = (last_v / first_v - 1.0) * 100 if first_v else 0.0
    peak_i, trough_i = int(d[value_col].idxmax()), int(d[value_col].idxmin())

    if growth_col in d.columns:
        g = d[growth_col].dropna()
    else:
        g = (d[value_col].pct_change() * 100).dropna()
    ups, downs = int((g > 0).sum()), int((g < 0).sum())
    typical = float(g.abs().median()) if not g.empty else 0.0
    up_lbl = dn_lbl = ""
    up_val = dn_val = 0.0
    if not g.empty:
        up_val, dn_val = float(g.max()), float(g.min())
        up_lbl = str(d["label"].iloc[int(g.idxmax())])
        dn_lbl = str(d["label"].iloc[int(g.idxmin())])

    descriptive = (
        f"{value_label} is shown for {n} {noun}s, from about {humanize_number(first_v)} in "
        f"{first_lbl} to {humanize_number(last_v)} in {last_lbl} "
        f"({'+' if net_pct >= 0 else ''}{net_pct:.0f}% across the whole span). It rose in "
        f"{ups} {noun}s and fell in {downs}. The high point was {d['label'].iloc[peak_i]} "
        f"({humanize_number(float(d[value_col].iloc[peak_i]))}); the low point "
        f"{d['label'].iloc[trough_i]} ({humanize_number(float(d[value_col].iloc[trough_i]))})."
    )

    if abs(net_pct) < 5 and ups and downs:
        shape = (
            f"{value_label} bounces up and down from one {noun} to the next with no clear overall "
            f"direction — the gains and losses roughly cancel out, so most of this is ordinary "
            f"{noun}-to-{noun} variation rather than a real trend."
        )
    elif net_pct >= 5 and ups >= downs:
        shape = (
            f"The {noun}s jump around, but the up moves outweigh the down ones, so "
            f"{value_label.lower()} is on a genuine upward path over the period; the dips are "
            f"noise around that rise."
        )
    elif net_pct <= -5 and downs >= ups:
        shape = (
            f"The up moves don't keep pace with the down ones, so {value_label.lower()} drifts "
            f"lower over the period — the occasional strong {noun} interrupts the decline without "
            f"reversing it."
        )
    else:
        shape = (
            f"{value_label} moves unevenly from {noun} to {noun} with no strong overall direction."
        )

    if up_lbl and dn_lbl:
        shape += (
            f" The sharpest single jump was {up_val:+.0f}% ({up_lbl}) and the sharpest drop "
            f"{dn_val:.0f}% ({dn_lbl})."
        )
    if (not g.empty and g.iloc[-1] == dn_val and dn_val < 0
            and abs(dn_val) > 3 * max(typical, 1e-9)):
        shape += (
            f" That biggest drop is the final bar ({last_lbl}) and is far larger than a normal "
            f"{noun}'s move, so it is most likely a partial or incomplete {noun} rather than a true "
            f"collapse — check where the data actually ends before acting on it."
        )
    return descriptive, shape


def _growth_rates(df, schema_blueprint):
    result = {}
    chart_candidates = []

    rev_col = _find_revenue_col(df, schema_blueprint)
    if not rev_col or not pd.api.types.is_numeric_dtype(df[rev_col]):
        return result, chart_candidates

    label = _revenue_label(rev_col)
    slug = _slug(label)

    month_col = next((c for c in df.columns if c.endswith("_month")), None)
    year_col  = next((c for c in df.columns if c.endswith("_year")), None)

    if month_col and year_col:
        monthly = (
            df.groupby([year_col, month_col])[rev_col]
            .sum()
            .reset_index()
            .sort_values([year_col, month_col])
        )
        monthly["mom_growth_pct"] = monthly[rev_col].pct_change() * 100
        monthly["label"] = (
            monthly[year_col].astype(str) + "-M"
            + monthly[month_col].astype(str).str.zfill(2)
        )
        result["monthly"] = monthly.dropna().to_dict(orient="records")

        if len(monthly) >= 2 and _has_meaningful_variation(monthly[rev_col]):
            # A monthly bar per period is illegible once there are dozens of
            # periods (e.g. a multi-decade dataset) - roll the CHART (not the
            # underlying `result["monthly"]` stats, which stay full-fidelity)
            # up to a yearly grain instead of drawing hundreds of bars.
            if len(monthly) > MAX_TIME_SERIES_CHART_POINTS:
                chart_data = monthly.groupby(year_col, as_index=False)[rev_col].sum()
                chart_data["label"] = chart_data[year_col].astype(str)
                chart_data["growth_pct"] = chart_data[rev_col].pct_change() * 100
                x_axis_label, period_word, growth_word = "Year", "Yearly", "YoY"
                title_suffix = f" (aggregated to yearly grain; {len(monthly)} months total)"
            else:
                chart_data = monthly.rename(columns={"mom_growth_pct": "growth_pct"})
                x_axis_label, period_word, growth_word = "Month", "Monthly", "MoM"
                title_suffix = ""

            fig, ax = plt.subplots(figsize=(min(max(8, len(chart_data) * 0.5), 16), 4.2))
            ax.bar(chart_data["label"], chart_data[rev_col],
                   color=COLORS["primary"], alpha=0.85, label=label)
            ax2 = ax.twinx()
            valid = chart_data.dropna(subset=["growth_pct"])
            ax2.plot(valid["label"], valid["growth_pct"],
                     color=COLORS["accent"], marker="o", linewidth=2, label=f"{growth_word} Growth %")
            ax2.axhline(0, color="gray", linewidth=0.8, linestyle="--")
            ax.set_xlabel(x_axis_label, fontsize=10)
            ax.set_ylabel(label, fontsize=10)
            ax.yaxis.set_major_formatter(
                mticker.FuncFormatter(lambda x, _: humanize_number(x)))
            ax2.set_ylabel(f"{growth_word} Growth %", fontsize=10)
            ax.set_title(f"{period_word} {label} & {growth_word} Growth{title_suffix}", fontsize=13, fontweight="bold")
            plt.xticks(rotation=45, ha="right")
            lines1, labels1 = ax.get_legend_handles_labels()
            lines2, labels2 = ax2.get_legend_handles_labels()
            ax.legend(lines1+lines2, labels1+labels2, loc="upper left", fontsize=9)
            fig.tight_layout()
            growth_path = _save(fig, f"monthly_{slug}_growth")
            max_swing = float(valid["growth_pct"].abs().max()) if not valid.empty else 0.0
            desc_txt, diag_txt = _time_series_movement_text(
                chart_data, rev_col, "growth_pct", label, period_word)
            chart_candidates.append({
                "path": growth_path, "family": "growth_rates_monthly",
                "score": round(min(100.0, max_swing), 1),
                "reason": f"max {growth_word} swing={max_swing:.1f}%",
                "descriptive": desc_txt, "diagnostic": diag_txt,
            })

    quarter_col = next((c for c in df.columns if c.endswith("_quarter")), None)
    if quarter_col and year_col:
        quarterly = (
            df.groupby([year_col, quarter_col])[rev_col]
            .sum()
            .reset_index()
            .sort_values([year_col, quarter_col])
        )
        quarterly["qoq_growth_pct"] = quarterly[rev_col].pct_change() * 100
        quarterly["label"] = (
            quarterly[year_col].astype(str) + "-Q"
            + quarterly[quarter_col].astype(str)
        )
        result["quarterly"] = quarterly.dropna().to_dict(orient="records")

        if len(quarterly) >= 2 and _has_meaningful_variation(quarterly[rev_col]):
            # Chart grain: one bar per quarter is unreadable once there are many
            # quarters (the labels and any on-bar numbers overlap into mush at the
            # report's display width). Roll the CHART up to yearly past the cap;
            # result["quarterly"] above stays full-fidelity for the stats.
            if len(quarterly) > MAX_TIME_SERIES_CHART_POINTS:
                chart_data = quarterly.groupby(year_col, as_index=False)[rev_col].sum()
                chart_data["label"] = chart_data[year_col].astype(str)
                chart_data["qoq_growth_pct"] = chart_data[rev_col].pct_change() * 100
                title = f"Yearly {label} (rolled up from {len(quarterly)} quarters)"
                growth_word, x_axis_label, period_word = "YoY", "Year", "Yearly"
            else:
                chart_data = quarterly
                title = f"Quarterly {label}"
                growth_word, x_axis_label, period_word = "QoQ", "Quarter", "Quarterly"

            fig, ax = plt.subplots(figsize=(min(max(7, len(chart_data) * 0.5 + 2), 16), 4.2))
            ax.bar(chart_data["label"], chart_data[rev_col],
                   color=COLORS["secondary"], alpha=0.85, label=label)
            # No per-bar value labels: with this many bars they overlap and the
            # y-axis + growth line already carry the magnitude. (Mirrors the
            # interactive charts, which only label when there are very few bars.)
            valid_line = chart_data.dropna(subset=["qoq_growth_pct"])
            if not valid_line.empty:
                ax2 = ax.twinx()
                ax2.plot(valid_line["label"], valid_line["qoq_growth_pct"],
                         color=COLORS["accent"], marker="o", linewidth=1.8,
                         markersize=4, label=f"{growth_word} Growth %")
                ax2.axhline(0, color="gray", linewidth=0.8, linestyle="--")
                ax2.set_ylabel(f"{growth_word} Growth %", fontsize=10)
                lines1, labels1 = ax.get_legend_handles_labels()
                lines2, labels2 = ax2.get_legend_handles_labels()
                ax.legend(lines1 + lines2, labels1 + labels2, loc="upper left", fontsize=8)
            ax.set_title(title, fontsize=13, fontweight="bold")
            ax.set_xlabel(x_axis_label, fontsize=10)
            ax.set_ylabel(label, fontsize=10)
            ax.yaxis.set_major_formatter(
                mticker.FuncFormatter(lambda x, _: humanize_number(x)))
            plt.setp(ax.get_xticklabels(), rotation=45, ha="right")
            fig.tight_layout()
            quarterly_path = _save(fig, f"quarterly_{slug}")
            valid_q = quarterly.dropna(subset=["qoq_growth_pct"])
            max_swing_q = float(valid_q["qoq_growth_pct"].abs().max()) if not valid_q.empty else 0.0
            desc_txt_q, diag_txt_q = _time_series_movement_text(
                chart_data, rev_col, "qoq_growth_pct", label, period_word)
            chart_candidates.append({
                "path": quarterly_path, "family": "growth_rates_quarterly",
                "score": round(min(100.0, max_swing_q), 1),
                "reason": f"max QoQ swing={max_swing_q:.1f}%",
                "descriptive": desc_txt_q, "diagnostic": diag_txt_q,
            })

    return result, chart_candidates


# ─────────────────────────────────────────────────────────────────────────────
# SEASONALITY DETECTION
# ─────────────────────────────────────────────────────────────────────────────

def _average_period_total(df, period_col, value_col):
    """Average total per month or quarter of the year, and how many years the file covers."""
    year_col = next((c for c in df.columns if c.endswith("_year")), None)
    keys = [year_col, period_col] if year_col else [period_col]
    totals = df.groupby(keys)[value_col].sum(min_count=1)
    return totals.groupby(level=period_col).mean().reset_index(), len(totals)


def _seasonality(df, schema_blueprint):
    result = {}
    chart_candidates = []

    rev_col = _find_revenue_col(df, schema_blueprint)
    if not rev_col or not pd.api.types.is_numeric_dtype(df[rev_col]):
        return result, chart_candidates

    label = _revenue_label(rev_col)
    slug = _slug(label)

    month_names = {1:"Jan",2:"Feb",3:"Mar",4:"Apr",5:"May",6:"Jun",
                   7:"Jul",8:"Aug",9:"Sep",10:"Oct",11:"Nov",12:"Dec"}

    month_col = next((c for c in df.columns if c.endswith("_month")), None)
    if month_col:
        monthly_avg, months_covered = _average_period_total(df, month_col, rev_col)
        monthly_avg["month_name"] = monthly_avg[month_col].map(month_names)
        best_month  = monthly_avg.loc[monthly_avg[rev_col].idxmax()]
        worst_month = monthly_avg.loc[monthly_avg[rev_col].idxmin()]

        result["monthly"] = {
            "avg_by_month": monthly_avg.to_dict(orient="records"),
        }
        if months_covered >= 24:  # a season has to repeat before it can be called one
            result["monthly"]["best_month"] = {"month": best_month["month_name"], "avg_revenue": round(float(best_month[rev_col]), 2)}
            result["monthly"]["worst_month"] = {"month": worst_month["month_name"], "avg_revenue": round(float(worst_month[rev_col]), 2)}

        if _has_meaningful_variation(monthly_avg[rev_col]):
            fig, ax = plt.subplots(figsize=(10, 4))
            ax.plot(monthly_avg["month_name"], monthly_avg[rev_col],
                    marker="o", color=COLORS["primary"], linewidth=2.5, markersize=7)
            ax.fill_between(range(len(monthly_avg)), monthly_avg[rev_col],
                            alpha=0.1, color=COLORS["primary"])
            ax.set_xticks(range(len(monthly_avg)))
            ax.set_xticklabels(monthly_avg["month_name"])
            ax.set_title(f"Average {label} by Month", fontsize=13, fontweight="bold")
            ax.set_ylabel(f"Avg {label}", fontsize=10)
            ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
            ax.grid(axis="y", linestyle="--", alpha=0.5)
            fig.tight_layout()
            monthly_path = _save(fig, f"monthly_{slug}_seasonality")
            spread = abs(float(best_month[rev_col]) - float(worst_month[rev_col]))
            relative_spread = spread / max(abs(float(worst_month[rev_col])), 1e-9) * 100
            chart_candidates.append({
                "path": monthly_path, "family": "seasonality_monthly",
                "score": round(min(100.0, relative_spread), 1),
                "reason": f"best/worst month spread={relative_spread:.1f}%",
            })

    quarter_col = next((c for c in df.columns if c.endswith("_quarter")), None)
    if quarter_col:
        quarterly_avg, quarters_covered = _average_period_total(df, quarter_col, rev_col)
        quarterly_avg["quarter_name"] = "Q" + quarterly_avg[quarter_col].astype(str)
        best_q  = quarterly_avg.loc[quarterly_avg[rev_col].idxmax()]
        worst_q = quarterly_avg.loc[quarterly_avg[rev_col].idxmin()]

        result["quarterly"] = {
            "avg_by_quarter": quarterly_avg.to_dict(orient="records"),
        }
        if quarters_covered >= 8:
            result["quarterly"]["best_quarter"] = {"quarter": best_q["quarter_name"], "avg_revenue": round(float(best_q[rev_col]), 2)}
            result["quarterly"]["worst_quarter"] = {"quarter": worst_q["quarter_name"], "avg_revenue": round(float(worst_q[rev_col]), 2)}

        if _has_meaningful_variation(quarterly_avg[rev_col]):
            fig, ax = plt.subplots(figsize=(6, 4))
            bars = ax.bar(quarterly_avg["quarter_name"], quarterly_avg[rev_col],
                          color=COLORS["bars"][:4], alpha=0.88, width=0.5)
            for bar, val in zip(bars, quarterly_avg[rev_col]):
                ax.text(bar.get_x() + bar.get_width()/2, bar.get_height(),
                        humanize_number(val), ha="center", va="bottom", fontsize=9)
            ax.set_title(f"Average {label} by Quarter", fontsize=13, fontweight="bold")
            ax.set_ylabel(f"Avg {label}", fontsize=10)
            ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: humanize_number(x)))
            fig.tight_layout()
            quarterly_path = _save(fig, f"quarterly_{slug}_seasonality")
            spread_q = abs(float(best_q[rev_col]) - float(worst_q[rev_col]))
            relative_spread_q = spread_q / max(abs(float(worst_q[rev_col])), 1e-9) * 100
            chart_candidates.append({
                "path": quarterly_path, "family": "seasonality_quarterly",
                "score": round(min(100.0, relative_spread_q), 1),
                "reason": f"best/worst quarter spread={relative_spread_q:.1f}%",
            })

    dow_col = next((c for c in df.columns if c.endswith("_day_of_week")), None)
    if dow_col:
        day_names = {0:"Mon",1:"Tue",2:"Wed",3:"Thu",4:"Fri",5:"Sat",6:"Sun"}
        dow_avg = df.groupby(dow_col)[rev_col].mean().reset_index()
        dow_avg["day_name"] = dow_avg[dow_col].map(day_names)
        result["day_of_week"] = dow_avg.to_dict(orient="records")

    return result, chart_candidates


# ─────────────────────────────────────────────────────────────────────────────
# LINEAR REGRESSION (time-series trend)
# ─────────────────────────────────────────────────────────────────────────────

def _regression_trends(df, schema_blueprint):
    result = {}
    chart_candidates = []

    # Build a monotonic time index from year+month (if available) so that the
    # regression x-axis increases across years rather than cycling 1-12.
    year_col  = next((c for c in df.columns if c.endswith("_year")),  None)
    month_col = next((c for c in df.columns if c.endswith("_month")), None)

    if year_col and month_col:
        time_index = (
            pd.to_numeric(df[year_col],  errors="coerce") * 12
            + pd.to_numeric(df[month_col], errors="coerce")
        )
        time_label = f"{year_col[:-5]}_year_month_index"  # e.g. order_date_year_month_index
    elif month_col:
        time_index = pd.Series(range(len(df)), index=df.index, dtype="float64")
        time_label = "row_index"
    else:
        # Fall back to row position (original ingestion order)
        time_index = pd.Series(range(len(df)), index=df.index, dtype="float64")
        time_label = "row_index"

    if time_index is None or time_index.dropna().empty:
        return result, chart_candidates

    # Columns eligible for regression: exclude date-derived columns entirely
    # (they are trivially correlated with the time axis itself), and exclude
    # the time index columns to prevent self-regression (r²=1.0).
    _date_col_names = {year_col, month_col} if year_col else {month_col}
    _date_col_names = {c for c in _date_col_names if c}  # drop None

    eligible_cols = [
        col for col in _numeric_cols(df, schema_blueprint)
        if not _is_date_derived(col)
        and col not in _date_col_names
    ]

    for col in eligible_cols:
        if not pd.api.types.is_numeric_dtype(df[col]):
            continue
        pair = pd.DataFrame({"_x": time_index, "_y": pd.to_numeric(df[col], errors="coerce")}).dropna()
        if len(pair) < 3:
            continue
        x = pair["_x"].to_numpy(dtype="float64")
        y = pair["_y"].to_numpy(dtype="float64")
        mask = ~(np.isnan(x) | np.isnan(y))
        x, y = x[mask], y[mask]
        if len(x) < 3:
            continue
        try:
            slope, intercept, r_value, p_value, std_err = scipy_stats.linregress(x, y)
            slope     = float(np.atleast_1d(slope)[0])
            intercept = float(np.atleast_1d(intercept)[0])
            r_value   = float(np.atleast_1d(r_value)[0])
            p_value   = float(np.atleast_1d(p_value)[0])
            std_err   = float(np.atleast_1d(std_err)[0])
        except Exception:
            continue

        result[col] = {
            "slope":       round(slope, 6),
            "intercept":   round(intercept, 4),
            "r_squared":   round(r_value ** 2, 4),
            "p_value":     round(p_value, 4),
            "std_err":     round(std_err, 6),
            "trend":       "upward" if slope > 0 else "downward",
            "significant": p_value < 0.05,
            "x_axis":      time_label,
            "n":           int(len(x)),
        }

    # Revenue trend line chart — only draw it when the trend is statistically
    # significant. A regression line fit to noise (p >= 0.05) isn't a meaningful
    # insight and misleads readers into seeing a trend that isn't really there.
    rev_col = _find_revenue_col(df, schema_blueprint)
    if (
        rev_col
        and rev_col in result
        and result[rev_col]["significant"]
        and pd.api.types.is_numeric_dtype(df[rev_col])
    ):
        pair = pd.DataFrame({"_x": time_index, "_y": pd.to_numeric(df[rev_col], errors="coerce")}).dropna()
        pair = pair.sort_values("_x")
        x = pair["_x"].to_numpy(dtype="float64")
        y = pair["_y"].to_numpy(dtype="float64")
        if len(x) >= 3:
            slope     = result[rev_col]["slope"]
            intercept = result[rev_col]["intercept"]
            y_pred    = slope * x + intercept
            label = _revenue_label(rev_col)

            fig, ax = plt.subplots(figsize=(8, 4))
            ax.scatter(x, y, color=COLORS["primary"], s=60, zorder=5, label="Actual")
            ax.plot(x, y_pred, color=COLORS["accent"], linewidth=2,
                    linestyle="--", label=f"Trend (R²={result[rev_col]['r_squared']:.3f})")
            ax.set_xlabel(time_label, fontsize=10)
            ax.set_ylabel(label, fontsize=10)
            ax.set_title(f"{label} Linear Trend", fontsize=13, fontweight="bold")
            ax.legend(fontsize=9)
            ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
            fig.tight_layout()
            trend_path = _save(fig, f"{_slug(label)}_trend_regression")
            chart_candidates.append({
                "path": trend_path, "family": "regression_trend",
                "score": round(result[rev_col]["r_squared"] * 100, 1),
                "reason": f"R²={result[rev_col]['r_squared']:.3f}",
            })

    return result, chart_candidates
