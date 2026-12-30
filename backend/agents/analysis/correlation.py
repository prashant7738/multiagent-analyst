"""Links between numeric columns, leaving out ones that only repeat a formula."""
import re

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

from agents.analysis.charts import COLORS, _save
from agents.analysis.columns import _is_date_derived, _numeric_cols, _slug

# A heatmap of near-zero correlations tells the reader nothing useful - skip
# drawing it rather than dumping a wall of gray/pale cells into the report.
CORRELATION_HEATMAP_MIN_R = 0.3


# ─────────────────────────────────────────────────────────────────────────────
# LEAKAGE / JUNK COLUMN DETECTION
# ─────────────────────────────────────────────────────────────────────────────

# Bare/short tokens ("id", "index") are matched whole-word only, against the
# column name split on non-alphanumeric boundaries and camelCase transitions -
# a naive substring check on these would false-positive on names like "Valid"
# or "Guide" (see agent_3._find_col for the same lesson learned on keyword
# matching elsewhere in this codebase). Multi-character/underscore-anchored
# patterns (e.g. "_score", "predicted_") are distinctive enough to stay as
# plain substring checks.
_LEAKAGE_WHOLE_WORD_PATTERNS = frozenset({"id", "index"})
_LEAKAGE_CAMEL_SPLIT = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_LEAKAGE_TOKEN_SPLIT = re.compile(r"[^a-z0-9]+")


def _leakage_name_tokens(col: str) -> list[str]:
    normalized = _LEAKAGE_CAMEL_SPLIT.sub("_", col).lower()
    return [t for t in _LEAKAGE_TOKEN_SPLIT.split(normalized) if t]


def flag_leakage_columns(df, corr_matrix, name_patterns=None):
    """Flag columns likely to be IDs, model outputs, or leakage artifacts.

    Runs on the correlation matrix as a safety net *in addition to* Agent 2's
    semantic tagging (`is_identifier`/`semantic_tag`) - it exists specifically
    to catch columns the schema blueprint mistagged or never saw (e.g. an
    external model's output score/probability columns baked into the raw
    file, like the well-known "Naive_Bayes_Classifier_..." leakage columns in
    some public churn datasets). Flagged columns are excluded from headline
    "Top Correlations" findings and reported to Insight Generation separately
    instead of being narrated as business signal.
    """
    name_patterns = name_patterns or [
        "classifier", "naive_bayes", "_score", "_proba", "predicted_",
        "id", "clientnum", "customerid", "index", "_uuid",
    ]
    flagged = set()

    # 1. Name-based heuristic (whole-word for ambiguous short tokens).
    for col in df.columns:
        low = col.lower()
        tokens = None
        for pattern in name_patterns:
            if pattern in _LEAKAGE_WHOLE_WORD_PATTERNS:
                if tokens is None:
                    tokens = _leakage_name_tokens(col)
                if pattern in tokens:
                    flagged.add(col)
                    break
            elif pattern in low:
                flagged.add(col)
                break

    # 2. Near-perfect correlation with exactly one other column, near-zero
    #    with everything else = likely two halves of the same external
    #    computation (e.g. complementary probabilities).
    for col in corr_matrix.columns:
        row = corr_matrix[col].drop(col)
        near_one = (row.abs() > 0.98).sum()
        near_zero = (row.abs() < 0.1).sum()
        if near_one == 1 and near_zero >= len(row) - 2:
            flagged.add(col)

    # 3. Pure identifiers: unique count == row count, non-target.
    for col in df.columns:
        if len(df) > 0 and df[col].nunique() == len(df) and str(df[col].dtype) in ("int64", "object", "str", "string"):
            flagged.add(col)

    return flagged


# ─────────────────────────────────────────────────────────────────────────────
# CORRELATION MATRIX
# ─────────────────────────────────────────────────────────────────────────────

def _get_derivation_map(schema_blueprint):
    """Agent 3's known revenue/discount/cost/profit formula relationships
    (e.g. derived_profit = revenue - cost), recorded in
    schema_blueprint['__metadata__']['derived_metric_sources'] at derivation
    time. Used to exclude tautological pairs from "Top Correlations" by
    explicit formula knowledge rather than a correlation-value cutoff
    (docs/known_issues.md #5).
    """
    metadata = schema_blueprint.get("__metadata__")
    if not isinstance(metadata, dict):
        return {}
    derivation_map = metadata.get("derived_metric_sources")
    return derivation_map if isinstance(derivation_map, dict) else {}


def _get_raw_formula_relationships(schema_blueprint):
    metadata = schema_blueprint.get("__metadata__")
    if not isinstance(metadata, dict):
        return []
    relationships = metadata.get("raw_formula_relationships")
    return relationships if isinstance(relationships, list) else []


def _is_formulaic_pair(c1, c2, derivation_map, raw_formula_relationships=None):
    """True if c1/c2 are directly related by a known formula (one is derived
    from the other), not just incidentally correlated."""
    if c2 in derivation_map.get(c1, []) or c1 in derivation_map.get(c2, []):
        return True
    for relationship in raw_formula_relationships or []:
        members = {relationship.get("result"), *(relationship.get("sources") or [])}
        if c1 in members and c2 in members and c1 != c2:
            return True
    return False


def _is_exact_derived_pair(c1, c2, corr_df, derivation_map):
    """Catch exact identities where the derived formula is indirect.

    For example, revenue_per_unit = total_revenue / units and total_revenue =
    unit_price * units, so revenue_per_unit is exactly unit_price even though
    Unit Price is not listed as a direct source in the derivation map.
    """
    if not (c1.startswith("derived_") or c2.startswith("derived_")):
        return False
    if not derivation_map.get(c1) and not derivation_map.get(c2):
        return False
    left = pd.to_numeric(corr_df[c1], errors="coerce")
    right = pd.to_numeric(corr_df[c2], errors="coerce")
    return bool(len(left) >= 3 and np.isclose(left, right, rtol=1e-9, atol=1e-9).all())


def _correlation(df, schema_blueprint):
    # Use every analysis-eligible numeric column (per Agent 2's schema tags),
    # not a fixed name whitelist - that way this works on any dataset, not just
    # ones shaped like a sales CSV. Date-derived columns are excluded because
    # they're mechanically correlated with each other and the base date column,
    # adding noise rather than insight.
    cols = [
        c for c in _numeric_cols(df, schema_blueprint)
        if not _is_date_derived(c)
    ]
    if len(cols) < 2:
        return {}, []

    corr_df = df[cols].dropna()
    if len(corr_df) < 3:
        return {}, []

    pearson  = corr_df.corr(method="pearson").round(4)
    spearman = corr_df.corr(method="spearman").round(4)

    flagged_columns = flag_leakage_columns(df, pearson)
    derivation_map = _get_derivation_map(schema_blueprint)
    raw_formula_relationships = _get_raw_formula_relationships(schema_blueprint)

    strong_pairs = []
    max_abs_r = 0.0
    excluded_pairs = []
    formulaic_pairs = []
    for i, c1 in enumerate(cols):
        for c2 in cols[i+1:]:
            r = pearson.loc[c1, c2]
            max_abs_r = max(max_abs_r, abs(float(r)))
            if abs(r) >= 0.5:
                pair = {
                    "col1": c1, "col2": c2,
                    "pearson_r": round(float(r), 4),
                    "direction": "positive" if r > 0 else "negative",
                    "strength":  "strong" if abs(r) >= 0.7 else "moderate",
                }
                if _is_formulaic_pair(c1, c2, derivation_map, raw_formula_relationships) or _is_exact_derived_pair(c1, c2, corr_df, derivation_map):
                    formulaic_pairs.append(pair)
                elif c1 in flagged_columns or c2 in flagged_columns:
                    excluded_pairs.append(pair)
                else:
                    strong_pairs.append(pair)

    result = {
        "pearson":         pearson.to_dict(),
        "spearman":        spearman.to_dict(),
        "strong_pairs":    strong_pairs,
        "max_abs_r":       round(max_abs_r, 4),
        "flagged_columns": sorted(flagged_columns & set(cols)),
        "excluded_pairs":  excluded_pairs,
        "formulaic_pairs": formulaic_pairs,
        "n":               len(corr_df),
        "near_perfect_correlations": [p for p in strong_pairs if abs(p["pearson_r"]) > 0.98],
    }
    
    # Flag near-perfect correlations as potential data quality issues
    # (likely indicates missing cost data, duplicated columns, or other artifacts)
    near_perfect = result.get("near_perfect_correlations", [])
    if near_perfect:
        print(f"[Agent 4] WARNING: {len(near_perfect)} near-perfect correlation(s) detected (r>0.98) — "
              f"these may indicate missing cost data or column artifacts rather than real business relationships")
    chart_candidates = []

    # A wall of near-zero correlation cells is noise, not insight - only draw
    # the heatmap when at least one pair shows a real relationship.
    if max_abs_r >= CORRELATION_HEATMAP_MIN_R:
        fig, ax = plt.subplots(figsize=(max(6, len(cols)), max(5, len(cols)-1)))
        im = ax.imshow(pearson.values, cmap=LinearSegmentedColormap.from_list("both_ways", ["#c2356b", "#f3f4f9", "#3a52c4"]), vmin=-1, vmax=1, aspect="auto")
        plt.colorbar(im, ax=ax, shrink=0.8)
        ax.set_xticks(range(len(cols)))
        ax.set_yticks(range(len(cols)))
        ax.set_xticklabels(cols, rotation=45, ha="right", fontsize=9)
        ax.set_yticklabels(cols, fontsize=9)
        for i in range(len(cols)):
            for j in range(len(cols)):
                ax.text(j, i, f"{pearson.values[i,j]:.2f}",
                        ha="center", va="center", fontsize=8,
                        color="black" if abs(pearson.values[i,j]) < 0.7 else "white")
        ax.set_title("Pearson Correlation Heatmap", fontsize=13, fontweight="bold", pad=12)
        fig.tight_layout()
        path = _save(fig, "correlation_heatmap")
        chart_candidates.append({
            "path": path, "family": "correlation_heatmap",
            "score": round(max_abs_r * 100, 1),
            "reason": f"max |pearson r|={max_abs_r:.2f}",
        })

    # Give the single strongest relationship an actual scatter plot instead of
    # making the reader infer it from one heatmap cell - this is also what
    # makes the chart set vary by dataset instead of always looking the same.
    if strong_pairs:
        top_pair = max(strong_pairs, key=lambda p: abs(p["pearson_r"]))
        c1, c2 = top_pair["col1"], top_pair["col2"]
        pair_df = df[[c1, c2]].dropna()
        if len(pair_df) >= 3:
            fig, ax = plt.subplots(figsize=(6.5, 5))
            ax.scatter(pair_df[c1], pair_df[c2], color=COLORS["primary"],
                       alpha=0.6, s=35, edgecolor="white")
            slope, intercept = np.polyfit(pair_df[c1].to_numpy(dtype="float64"),
                                           pair_df[c2].to_numpy(dtype="float64"), 1)
            xs = np.linspace(pair_df[c1].min(), pair_df[c1].max(), 100)
            ax.plot(xs, slope * xs + intercept, color=COLORS["accent"],
                    linewidth=2, linestyle="--")
            ax.set_xlabel(c1, fontsize=10)
            ax.set_ylabel(c2, fontsize=10)
            ax.set_title(f"{c1} vs {c2} (r={top_pair['pearson_r']:.2f}, {top_pair['strength']})",
                         fontsize=12, fontweight="bold")
            fig.tight_layout()
            scatter_path = _save(fig, f"scatter_{_slug(c1)}_vs_{_slug(c2)}")
            chart_candidates.append({
                "path": scatter_path, "family": "correlation_scatter",
                "score": round(abs(top_pair["pearson_r"]) * 100, 1),
                "reason": f"strongest pair r={top_pair['pearson_r']:.2f}",
            })

    return result, chart_candidates
