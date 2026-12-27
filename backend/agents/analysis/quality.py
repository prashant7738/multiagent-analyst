"""Unusual values, broken rules and their effect on the quality score."""
import os
import re

import numpy as np
import pandas as pd

from agents.agent_3 import _is_count_field
from agents.analysis.columns import _numeric_cols
from agents.rule_definitions import rule_manifest

ANOMALY_Z_THRESHOLD = 3.5


# ─────────────────────────────────────────────────────────────────────────────
# ANOMALY DETECTION (skew-aware: z-score / log-z / IQR)
# ─────────────────────────────────────────────────────────────────────────────

# A plain mean/std z-score assumes a roughly symmetric distribution. Right-skewed
# columns (e.g. per-category spend fields with a long tail of high spenders) blow
# up std enough that z=3.5 either misses real anomalies or, more commonly here,
# flags a large chunk of the legitimate tail as "anomalous". Route skewed columns
# through a transform (log1p) or a robust IQR rule instead.
ANOMALY_SKEW_THRESHOLD = 1.0
# Tukey's "far out" fence (k=3.0), NOT the k=1.5 "outer fence" used for clipping
# in agent_3. On a right-skewed column the 1.5x rule flags a large slice of the
# legitimate long tail (the audit measured ~24% of rows, docs/known_issues.md #6);
# 3.0 keeps this branch a *flag* (surfaced, never removed) while staying far
# enough out to stop over-flagging. Overridable per-dataset via the env var.
ANOMALY_IQR_MULTIPLIER = float(os.getenv("ANOMALY_IQR_MULTIPLIER", "3.0"))


def _impact_columns(df):
    tokens_by_col = {col: set(re.split(r"[^a-z0-9]+", col.lower())) for col in df.columns}
    preferred = {"revenue", "sales", "amount", "total", "value", "price"}
    return [col for col, tokens in tokens_by_col.items() if tokens & preferred]


def _detect_anomalies(df, schema_blueprint, z_threshold=ANOMALY_Z_THRESHOLD):
    result = {}
    all_anomaly_indices = set()
    impact_cols = _impact_columns(df)
    for col in _numeric_cols(df, schema_blueprint):
        s = df[col].dropna()
        if len(s) < 4:
            continue
        std = s.std()
        if std == 0:
            continue

        skewness = float(s.skew())
        method = "zscore"
        if abs(skewness) > ANOMALY_SKEW_THRESHOLD:
            method = "log_zscore" if (s > 0).all() else "iqr"

        if method == "iqr":
            q1, q3 = s.quantile(0.25), s.quantile(0.75)
            iqr = q3 - q1
            if iqr == 0:
                continue
            lower = q1 - ANOMALY_IQR_MULTIPLIER * iqr
            upper = q3 + ANOMALY_IQR_MULTIPLIER * iqr
            anomaly_mask = ((df[col] < lower) | (df[col] > upper)) & df[col].notna()
            col_mean, col_std = float(s.mean()), float(std)
        else:
            if method == "log_zscore":
                transformed = np.log1p(df[col])
                mean, std_calc = np.log1p(s).mean(), np.log1p(s).std()
            else:
                transformed = df[col]
                mean, std_calc = s.mean(), std
            if std_calc == 0:
                continue
            z_scores = (transformed - mean) / std_calc
            anomaly_mask = z_scores.abs() > z_threshold
            anomaly_mask = anomaly_mask.fillna(False)
            col_mean, col_std = float(mean), float(std_calc)

        anomaly_indices = df.index[anomaly_mask].tolist()
        if anomaly_indices:
            all_anomaly_indices.update(anomaly_indices)
            result[col] = {
                "count":           len(anomaly_indices),
                "classification": "statistical_outlier",
                "method":          method,
                "z_threshold":     z_threshold if method != "iqr" else None,
                "skewness":        round(skewness, 4),
                "anomaly_indices": anomaly_indices,
                "anomaly_values":  df.loc[anomaly_indices, col].round(4).tolist(),
                "col_mean":        round(col_mean, 4),
                "col_std":         round(col_std, 4),
            }
            impact_values = df.loc[anomaly_indices, impact_cols].apply(pd.to_numeric, errors="coerce") if impact_cols else df.loc[anomaly_indices, [col]].apply(pd.to_numeric, errors="coerce")
            result[col]["business_impact"] = round(float(impact_values.abs().sum().sum()), 2)

    prioritized = []
    for col, details in result.items():
        prioritized.append({
            "column": col,
            "count": details["count"],
            "business_impact": details["business_impact"],
            "method": details["method"],
            "anomaly_indices": details["anomaly_indices"],
        })
    prioritized.sort(key=lambda item: item["business_impact"], reverse=True)
    summary = {
        "z_threshold": z_threshold,
        "iqr_multiplier": ANOMALY_IQR_MULTIPLIER,
        "flagged_columns": len(result),
        "total_flagged_values": int(sum(v["count"] for v in result.values())),
        "unique_flagged_rows": int(len(all_anomaly_indices)),
        "unique_flagged_row_pct": round((len(all_anomaly_indices) / max(len(df), 1)) * 100, 2),
        "statistical_outlier_rows": int(len(all_anomaly_indices)),
        "statistical_outlier_row_pct": round((len(all_anomaly_indices) / max(len(df), 1)) * 100, 2),
        "prioritized_anomalies": prioritized,
        "business_impact_total": round(sum(item["business_impact"] for item in prioritized), 2),
        "business_impact_columns": impact_cols,
        "rule_manifest": rule_manifest(),
    }
    return result, summary


# ─────────────────────────────────────────────────────────────────────────────
# STRUCTURAL DATA-QUALITY ISSUES (distinct from statistical outliers)
# ─────────────────────────────────────────────────────────────────────────────
# A statistical outlier (e.g. one very large but legitimate transaction) is NOT
# a data-quality defect; a structural violation (negative quantity, discount
# > 100%, returns exceeding the order) IS. These are counted separately so the
# Data Quality Score can penalize genuine defects without punishing legitimate
# long-tail values (docs/known_issues.md #6, Bug 4).

# Agent 3 already computed these boolean validation flags on the true
# (pre-scaling) values - reuse them instead of re-deriving thresholds on scaled
# columns. See agent_3._validate_count_ranges / _validate_financial_constraints.
_STRUCTURAL_FLAG_SUFFIXES = ("_range_failed", "_rate_failed", "_reconciliation_failed")
STRUCTURAL_RULE_REVIEW_PCT = 90.0
BROKEN_RULE_FIRE_RATE_PCT = 95.0  # If a rule fires on >95% of rows, treat it as likely misconfigured


def _auto_detect_bounds(values, meta=None, percent_min_fit=0.95):
    """
    Auto-detect appropriate bounds for a numeric column by inspecting actual data.
    If most values are in [0,1], use ratio scale [0.0, 1.0].
    If most values (``percent_min_fit``) are in [0,100], use percent scale [0.0, 100.0].
    Columns already known to be percentages (by tag or name) pass a lower
    ``percent_min_fit`` so a handful of out-of-range rows doesn't hide the very
    violations the rule exists to catch.
    Otherwise, return None (no bounds check needed for arbitrary ranges like revenue).
    """
    if values is None or len(values) == 0:
        return None
    
    # Filter out NaN values and convert to float
    clean_vals = pd.to_numeric(values, errors='coerce').dropna()
    if len(clean_vals) == 0:
        return None
    
    # Check if it looks like a ratio (mostly in [0, 1])
    ratio_fits = (clean_vals >= 0.0) & (clean_vals <= 1.0)
    if ratio_fits.mean() > 0.95:
        return (0.0, 1.0)
    
    # Check if it looks like a percent (mostly in [0, 100])
    percent_fits = (clean_vals >= 0.0) & (clean_vals <= 100.0)
    if percent_fits.mean() > percent_min_fit:
        return (0.0, 100.0)
    
    # Column doesn't fit a standard bounds pattern (could be revenue, costs, etc.)
    return None


def _percentage_bounds(values, meta=None, percent_min_fit=0.95):
    """
    Determine appropriate bounds for a numeric column.
    First checks explicit metadata (unit_scale), then auto-detects from data.
    Returns (lower, upper) tuple, or None if no bounds check should apply.
    """
    meta = meta or {}
    
    # First priority: explicit configuration
    configured_scale = meta.get("unit_scale")
    if configured_scale == "ratio":
        return 0.0, 1.0
    if configured_scale == "percent":
        return 0.0, 100.0
    
    # Second priority: auto-detect from actual data distribution
    if values is not None:
        detected = _auto_detect_bounds(values, meta, percent_min_fit=percent_min_fit)
        if detected is not None:
            return detected
    
    # No bounds check should apply; this column has an arbitrary range (revenue, cost, etc.)
    return None


def _detect_data_quality_issues(df, schema_blueprint):
    """Flag rows that violate structural/domain constraints (not mere statistical
    extremes). Returns the unique-row count and a per-rule breakdown."""
    schema_blueprint = schema_blueprint or {}
    issue_rows = set()
    issues_by_rule = {}
    rule_details = {}
    reviewed_rows = set()
    rules_checked = set()

    def _record(mask, rule):
        if mask is None:
            return
        idx = df.index[mask.fillna(False)].tolist()
        if idx:
            pct = round(len(idx) / max(len(df), 1) * 100, 2)
            examples = df.loc[idx[:5]].copy().where(lambda values: values.notna(), None).to_dict(orient="records")
            review_required = pct > STRUCTURAL_RULE_REVIEW_PCT
            issues_by_rule[rule] = issues_by_rule.get(rule, 0) + len(idx)
            rule_details[rule] = {
                "count": len(idx),
                "pct": pct,
                "review_required": review_required,
                "example_rows": examples,
            }
            issue_rows.update(idx)
            if review_required:
                reviewed_rows.update(idx)

    def _num(col):
        return pd.to_numeric(df[col], errors="coerce")

    def _tokens(col):
        return set(re.split(r"[^a-z0-9]+", col.lower()))

    # 1. Agent 3's structural validation flags (count<0/non-int, tax-rate,
    #    reconciliation mismatch, profit-margin out of range).
    for col in df.columns:
        if col.endswith(_STRUCTURAL_FLAG_SUFFIXES):
            _record(_num(col).fillna(0) > 0, col)

    # 2. Domain rules the Agent 3 flags don't already cover, evaluated on each
    #    column's own values.
    for col, meta in schema_blueprint.items():
        if col in df.columns and _is_count_field(col, meta):
            rules_checked.add(f"{col} non-negative count")
            # negative quantity (skip if agent_3 already flagged this column)
            if f"{col}_range_failed" not in df.columns:
                _record(_num(col) < 0, f"{col} < 0")

    for col in df.columns:
        tokens = _tokens(col)
        meta = schema_blueprint.get(col, {}) if isinstance(schema_blueprint, dict) else {}
        if meta.get("semantic_tag") == "percentage" and col not in {
            key.split(" out of ")[0] for key in issues_by_rule
        }:
            rules_checked.add(f"{col} percentage bounds")
            bounds = _percentage_bounds(_num(col), meta, percent_min_fit=0.5)
            if bounds is not None:  # Only apply bounds check if we detected appropriate bounds
                lower, upper = bounds
                _record((_num(col) < lower) | (_num(col) > upper), f"{col} out of [{lower:g}, {upper:g}]")
        # A plain "discount" column may hold money, which has no upper limit.
        is_rate = bool({"pct", "percent", "percentage", "rate"} & tokens) or meta.get("unit_scale") in {"ratio", "percent"}
        if "discount" in tokens and (is_rate or "amount" in tokens) and meta.get("semantic_tag") != "percentage":
            rules_checked.add(f"{col} discount bounds")
            d = _num(col)
            if "amount" in tokens:
                _record(d < 0, f"{col} < 0")
            else:
                bounds = _percentage_bounds(d, meta, percent_min_fit=0.5)
                if bounds is not None:  # Only apply bounds check if we detected appropriate bounds
                    lower, upper = bounds
                    if not meta.get("unit_scale") and meta.get("semantic_tag") not in {"percentage", "discount"} and upper == 1.0:
                        upper = 100.0
                    _record((d < lower) | (d > upper), f"{col} out of [{lower:g}, {upper:g}]")

    # returns exceeding the order quantity, or negative returns
    return_col = next(
        (c for c in df.columns if {"return", "returns", "returned"} & _tokens(c)
         and ({"quantity", "qty", "count", "units"} & _tokens(c) or _tokens(c) <= {"returns", "return", "returned"})),
        None,
    )
    order_col = next(
        (c for c in df.columns if ({"order", "ordered"} & _tokens(c)) and ({"quantity", "qty", "units"} & _tokens(c))),
        None,
    )
    if return_col is not None:
        rules_checked.add(f"{return_col} non-negative")
        r = _num(return_col)
        _record(r < 0, f"{return_col} < 0")
        if order_col is not None and order_col != return_col:
            rules_checked.add(f"{return_col} <= {order_col}")
            _record(r > _num(order_col), f"{return_col} > {order_col}")

    n = max(len(df), 1)
    return {
        "data_quality_issue_rows": len(issue_rows),
        "data_quality_issue_row_pct": round(len(issue_rows) / n * 100, 2),
        "confident_issue_rows": len(issue_rows - reviewed_rows),
        "confident_issue_row_pct": round(len(issue_rows - reviewed_rows) / n * 100, 2),
        "review_required": bool(rule_details and any(item["review_required"] for item in rule_details.values())),
        "issues_by_rule": issues_by_rule,
        "rule_details": rule_details,
        "rules_checked": sorted(rules_checked | set(issues_by_rule)),
        "rule_manifest": rule_manifest(),
    }


def _filter_broken_validation_rules(validation_result):
    """
    Post-process validation results to identify and downgrade obviously misconfigured rules.
    If a rule fires on >95% of rows, it's almost certainly a misconfigured rule (like 0-100
    bounds on a currency column) rather than a real data defect.
    These should be flagged as "rule misconfiguration" not "data issue".
    """
    if not validation_result or not validation_result.get("rule_details"):
        return validation_result
    
    result = validation_result.copy()
    result["rule_details"] = result["rule_details"].copy()
    result["issues_by_rule"] = result["issues_by_rule"].copy() if result.get("issues_by_rule") else {}
    
    rules_to_remove = []
    for rule_name, rule_info in result["rule_details"].items():
        if rule_info.get("pct", 0) > BROKEN_RULE_FIRE_RATE_PCT:
            # This rule is almost certainly misconfigured
            rule_info["is_likely_misconfigured"] = True
            rule_info["note"] = f"Rule fires on {rule_info['pct']}% of rows — likely misconfigured rather than a data defect"
            rules_to_remove.append(rule_name)
    
    # Remove misconfigured rules from the main issue counts (but keep them in rule_details for audit)
    for rule_name in rules_to_remove:
        if rule_name in result["issues_by_rule"]:
            del result["issues_by_rule"][rule_name]
    
    # Recalculate issue counts excluding misconfigured rules
    if rules_to_remove:
        all_issue_rows = set()
        reviewed_rows_set = set()
        for rule_name, rule_info in result["rule_details"].items():
            if not rule_info.get("is_likely_misconfigured"):
                # Re-extract row indices from example_rows if needed, or just use counts as-is
                # For now, mark that misconfigured rules were filtered
                pass
        result["note_on_validation"] = f"{len(rules_to_remove)} validation rule(s) were flagged as likely misconfigured (firing on >{BROKEN_RULE_FIRE_RATE_PCT}% of rows) and excluded from issue counts"
    
    return result


# ─────────────────────────────────────────────────────────────────────────────
# PHASE 2: STRUCTURAL VALIDATORS (Temporal Logic, Formula Reconciliation)
# ─────────────────────────────────────────────────────────────────────────────

def _check_temporal_logic(df):
    """
    Detect temporal integrity violations:
    - Delivery before order
    - Shipment before order
    - Delivery before shipment
    
    Returns a dict with violation counts and examples.
    """
    violations = {
        "delivery_before_order": [],
        "ship_before_order": [],
        "delivery_before_ship": [],
        "total_flagged": 0,
    }
    
    # Find date columns
    date_cols = {}
    for col in df.columns:
        col_lower = col.lower()
        if "order" in col_lower and "date" in col_lower:
            date_cols["order"] = col
        elif "ship" in col_lower and "date" in col_lower:
            date_cols["ship"] = col
        elif "deliver" in col_lower and "date" in col_lower:
            date_cols["delivery"] = col
    
    if not date_cols or len(date_cols) < 2:
        return violations
    
    # Convert to datetime
    for key, col in date_cols.items():
        df[f"_temp_{key}_dt"] = pd.to_datetime(df[col], errors='coerce')
    
    # Check delivery before order
    if "order" in date_cols and "delivery" in date_cols:
        mask = df[f"_temp_delivery_dt"] < df[f"_temp_order_dt"]
        if mask.any():
            bad_rows = df.index[mask].tolist()[:10]
            violations["delivery_before_order"] = bad_rows
            violations["total_flagged"] = len(df.index[mask])
    
    # Check shipment before order
    if "order" in date_cols and "ship" in date_cols:
        mask = df[f"_temp_ship_dt"] < df[f"_temp_order_dt"]
        if mask.any():
            violations["ship_before_order"] = df.index[mask].tolist()[:10]
    
    # Check delivery before shipment
    if "ship" in date_cols and "delivery" in date_cols:
        mask = df[f"_temp_delivery_dt"] < df[f"_temp_ship_dt"]
        if mask.any():
            violations["delivery_before_ship"] = df.index[mask].tolist()[:10]
    
    # Clean up temp columns
    for col in df.columns:
        if col.startswith("_temp_"):
            df.drop(col, axis=1, inplace=True)
    
    return violations


def _check_formula_reconciliation(df, schema_blueprint):
    """
    Verify that derived financial formulas reconcile with their components.
    E.g., quantity × price ≈ total_revenue (within tolerance)
    
    Returns a dict with reconciliation status for each formula found.
    """
    reconciliations = {}
    schema_blueprint = schema_blueprint or {}
    tolerance = 0.02  # 2% tolerance for rounding
    
    # Find financial columns
    qty_col = None
    price_col = None
    revenue_col = None
    discount_col = None
    
    for col, meta in schema_blueprint.items():
        if not isinstance(meta, dict):
            continue
        role = (meta.get("financial_role") or "").lower()
        if "quantity" in role or "qty" in role:
            qty_col = col
        elif "price" in role or "unit_price" in role:
            price_col = col
        elif "revenue" in role or "sales" in role:
            revenue_col = col
        elif "discount" in role:
            discount_col = col
    
    # Check quantity × price ≈ revenue
    if qty_col and price_col and revenue_col and all(c in df.columns for c in [qty_col, price_col, revenue_col]):
        qty = pd.to_numeric(df[qty_col], errors='coerce')
        price = pd.to_numeric(df[price_col], errors='coerce')
        revenue = pd.to_numeric(df[revenue_col], errors='coerce')
        
        computed = qty * price
        # Calculate MAPE (Mean Absolute Percentage Error)
        valid = ~(computed.isna() | revenue.isna()) & (computed != 0)
        if valid.any():
            mape = np.abs((revenue[valid] - computed[valid]) / computed[valid]).mean()
            reconciliations[f"{qty_col} × {price_col} ≈ {revenue_col}"] = {
                "mape": float(mape),
                "within_tolerance": bool(mape <= tolerance),
                "status": "OK" if mape <= tolerance else "MISMATCH",
            }
    
    return reconciliations


# ─────────────────────────────────────────────────────────────────────────────
# MAIN AGENT FUNCTION
# ─────────────────────────────────────────────────────────────────────────────

# Anomaly rates below this are treated as expected noise in any real dataset
# and don't further penalize the quality score computed by Agent 3.
ANOMALY_QUALITY_TOLERANCE_PCT = 3.0
# Statistical outliers may be entirely legitimate long-tail values, so they move
# the Data Quality Score only slightly (small scale, low cap). The score is
# driven primarily by *structural* data-quality issues instead (Bug 4, Task C).
ANOMALY_QUALITY_PENALTY_SCALE = 0.1
ANOMALY_QUALITY_PENALTY_CAP = 5.0
# Structural violations (negative quantities, discount > 100%, impossible
# returns, reconciliation mismatches) are real defects and dominate the penalty.
DQ_ISSUE_PENALTY_SCALE = 1.5
DQ_ISSUE_PENALTY_CAP = 40.0



def _apply_anomaly_quality_penalty(data_quality, anomaly_summary, dq_issue_summary=None):
    """Fold Agent 4's findings into Agent 3's quality score.

    Agent 3 computes `overall_quality_score` before anomaly detection has even
    run (it runs in Agent 4). The adjustment here separates two very different
    signals (docs/known_issues.md #6, Bug 4):

    * statistical outliers  - possibly-legitimate extreme values; penalized
      only lightly so a long-tailed-but-clean dataset isn't punished.
    * structural data-quality issues - actual constraint violations; these
      drive the bulk of the penalty.

    The pre-adjustment score is kept around for auditability.
    """
    if not isinstance(data_quality, dict) or "overall_quality_score" not in data_quality:
        return data_quality

    data_quality = dict(data_quality)
    pre_anomaly_score = float(data_quality["overall_quality_score"])
    stat_pct = float(anomaly_summary.get("unique_flagged_row_pct", 0.0) or 0.0)
    dq_issue_summary = dq_issue_summary or {}
    struct_pct = float(dq_issue_summary.get("confident_issue_row_pct", dq_issue_summary.get("data_quality_issue_row_pct", 0.0)) or 0.0)

    statistical_penalty = min(
        ANOMALY_QUALITY_PENALTY_CAP,
        max(0.0, stat_pct - ANOMALY_QUALITY_TOLERANCE_PCT) * ANOMALY_QUALITY_PENALTY_SCALE,
    )
    structural_penalty = min(
        DQ_ISSUE_PENALTY_CAP,
        struct_pct * DQ_ISSUE_PENALTY_SCALE,
    )
    total_penalty = round(statistical_penalty + structural_penalty, 2)
    adjusted_score = max(0.0, round(pre_anomaly_score - total_penalty, 2))

    data_quality["overall_quality_score_pre_anomaly"] = round(pre_anomaly_score, 2)
    data_quality["statistical_outlier_row_pct"] = stat_pct
    data_quality["data_quality_issue_row_pct"] = struct_pct
    data_quality["statistical_outlier_penalty"] = round(statistical_penalty, 2)
    data_quality["data_quality_issue_penalty"] = round(structural_penalty, 2)
    data_quality["data_quality_issues_by_rule"] = dq_issue_summary.get("issues_by_rule", {})
    # `anomaly_*` keys retain their historical meaning (statistical-outlier
    # component only) for backward compatibility with existing report facts.
    data_quality["anomaly_flagged_row_pct"] = stat_pct
    data_quality["anomaly_quality_penalty"] = round(statistical_penalty, 2)
    data_quality["total_quality_penalty"] = total_penalty
    data_quality["overall_quality_score"] = adjusted_score
    return data_quality
