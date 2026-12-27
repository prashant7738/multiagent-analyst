import re
import os
import uuid
from pathlib import Path

import numpy as np
import pandas as pd

from agents.agent_1 import GraphState
from main import update_reliability
from agents.column_names import is_sale_number_name, name_tokens
from agents.dates import read_dates
from agents.money import MISSING_TEXT, parse_money
from agents.rule_definitions import rule_manifest


NULL_STRINGS = {
    "nan", "none", "null", "n/a", "na", "-", "", "unknown",
    "not available", "not applicable", "nil", "#n/a", "nan ",
}

PREPROCESSING_PROFILES = {
    "strict": {
        "currency_max_abs_value": 1_100_000_000,
        "max_reasonable_tax_rate": 0.30,
        "reconciliation_rel_tol": 0.01,
        "reconciliation_abs_tol": 0.50,
        "quality_weights": {
            "remaining_null_pct": 0.55,
            "validation_fail_pct": 0.35,
            "duplicate_rate_pct": 0.10,
        },
    },
    "balanced": {
        "currency_max_abs_value": 1_000_000_000,
        "max_reasonable_tax_rate": 0.40,
        "reconciliation_rel_tol": 0.02,
        "reconciliation_abs_tol": 1.0,
        "quality_weights": {
            "remaining_null_pct": 0.50,
            "validation_fail_pct": 0.40,
            "duplicate_rate_pct": 0.10,
        },
    },
    "lenient": {
        "currency_max_abs_value": 10_000_000_000,
        "max_reasonable_tax_rate": 0.60,
        "reconciliation_rel_tol": 0.05,
        "reconciliation_abs_tol": 2.0,
        "quality_weights": {
            "remaining_null_pct": 0.40,
            "validation_fail_pct": 0.30,
            "duplicate_rate_pct": 0.30,
        },
    },
}

DEFAULT_PROFILE = "balanced"
CLEANED_DIR = os.path.join("outputs", "cleaned")


def _verbose_logging_enabled():
    val = os.getenv("PIPELINE_VERBOSE", "0").strip().lower()
    return val in {"1", "true", "yes", "on"}


class ColumnLedger:
    """Tracks per-column transformation details for the final report."""
    def __init__(self):
        self.columns = {}  # col_name -> {action, before_nulls_pct, after_nulls_pct, parse_fail_pct, range_fail_pct, notes}
        self.validation_failures = {}  # check_name -> {count, rows_affected_pct, note}
        self.rows_removed = 0
    
    def record_column_action(self, col_name, action, before_nulls_pct, after_nulls_pct, notes=""):
        if col_name not in self.columns:
            self.columns[col_name] = {}
        self.columns[col_name].update({
            "action": action,
            "before_nulls_pct": round(before_nulls_pct, 2),
            "after_nulls_pct": round(after_nulls_pct, 2),
            "parse_fail_pct": 0.0,
            "range_fail_pct": 0.0,
            "notes": notes
        })
    
    def record_parse_failure(self, col_name, pct, count):
        if col_name not in self.columns:
            self.columns[col_name] = {}
        self.columns[col_name]["parse_fail_pct"] = round(pct, 2)
        self.columns[col_name]["parse_fail_count"] = count
    
    def record_range_failure(self, col_name, pct, count):
        if col_name not in self.columns:
            self.columns[col_name] = {}
        self.columns[col_name]["range_fail_pct"] = round(pct, 2)
        self.columns[col_name]["range_fail_count"] = count
    
    def record_validation_failure(self, check_name, count, total_rows):
        pct = (count / max(total_rows, 1)) * 100
        self.validation_failures[check_name] = {"count": count, "pct": round(pct, 2)}


def _duplicate_key_samples(df, limit=5):
    """Return representative duplicated-row signatures for diagnostics."""
    if df.empty:
        return []

    duplicated_mask = df.duplicated(keep=False)
    if not duplicated_mask.any():
        return []

    dup_df = df.loc[duplicated_mask].copy()
    # Create a stable row signature without depending on column-specific keys.
    row_sig = dup_df.astype("string").fillna("<NA>").agg("|".join, axis=1)
    counts = row_sig.value_counts()
    return [
        {"count": int(v), "signature": str(k)[:180]}
        for k, v in counts.head(limit).items()
    ]


def dedup_exact_rows(df, expected_duplicate_count=None):
    """Deduplicate exact rows and optionally assert consistency with an expected count."""
    actual_duplicate_count = int(df.duplicated(keep="first").sum())
    samples = _duplicate_key_samples(df)

    if expected_duplicate_count is not None and actual_duplicate_count != int(expected_duplicate_count):
        raise ValueError(
            "Dedup consistency mismatch: "
            f"expected={expected_duplicate_count}, actual={actual_duplicate_count}, "
            f"duplicate_key_samples={samples}"
        )

    deduped = df.drop_duplicates(keep="first").reset_index(drop=True)
    return deduped, actual_duplicate_count, samples


def _sale_number_column(df):
    """A receipt/order-style column that is unique once exact copies are ignored, if any."""
    distinct = df.drop_duplicates()
    for col in df.columns:
        if is_sale_number_name(col) and distinct[col].notna().all() and distinct[col].is_unique:
            return col
    return None


def remove_proven_duplicates(df):
    """Drop repeated rows only when a sale number proves they are the same sale.

    Two identical coffees sold on one day look exactly like a duplicated row,
    so without that proof the rows are kept and reported instead.
    Returns (df, removed_count, kept_count, sale_number_column).
    """
    duplicate_count = int(df.duplicated().sum())
    if not duplicate_count:
        return df, 0, 0, None
    key = _sale_number_column(df)
    if key is None:
        return df, 0, duplicate_count, None
    deduped, removed_count, _ = dedup_exact_rows(df)
    return deduped, removed_count, 0, key


def _detect_dataset_domain(schema_blueprint):
    finance_name_hits = 0
    finance_tag_hits = 0

    finance_keywords = {
        "amount", "revenue", "cost", "tax", "price", "discount", "sales", "profit", "margin", "invoice"
    }

    for col, meta in schema_blueprint.items():
        col_lower = col.lower()
        if any(kw in col_lower for kw in finance_keywords):
            finance_name_hits += 1
        if meta.get("semantic_tag") in ("currency", "percentage"):
            finance_tag_hits += 1

    if finance_name_hits >= 3 or finance_tag_hits >= 2:
        return "finance_sales"
    return "generic"


def _build_preprocessing_config(state_config, requested_profile, schema_blueprint):
    domain = _detect_dataset_domain(schema_blueprint)

    if requested_profile in PREPROCESSING_PROFILES:
        selected_profile = requested_profile
    elif domain == "finance_sales":
        selected_profile = "strict"
    else:
        selected_profile = DEFAULT_PROFILE

    base_profile = PREPROCESSING_PROFILES[selected_profile]
    cfg = {
        "currency_max_abs_value": base_profile["currency_max_abs_value"],
        "max_reasonable_tax_rate": base_profile["max_reasonable_tax_rate"],
        "reconciliation_rel_tol": base_profile["reconciliation_rel_tol"],
        "reconciliation_abs_tol": base_profile["reconciliation_abs_tol"],
        "quality_weights": base_profile["quality_weights"].copy(),
    }
    if not isinstance(state_config, dict):
        return cfg, selected_profile, domain

    for key in [
        "currency_max_abs_value",
        "max_reasonable_tax_rate",
        "reconciliation_rel_tol",
        "reconciliation_abs_tol",
    ]:
        if key in state_config:
            cfg[key] = state_config[key]

    quality_weights = state_config.get("quality_weights")
    if isinstance(quality_weights, dict):
        cfg["quality_weights"].update(quality_weights)

    return cfg, selected_profile, domain


def _normalize_missing_text(series):
    """Normalize common textual null markers while preserving true missing values."""
    trimmed = series.astype("string").str.strip()
    normalized = trimmed.str.casefold()
    return trimmed.mask(normalized.isin(NULL_STRINGS), pd.NA)


def _canonicalize_text_values(series):
    """Canonicalize categorical-like text so case/separator variants collapse to one value."""
    canonical = series.astype("string")
    canonical = canonical.str.replace(r"[_\-]+", " ", regex=True)
    canonical = canonical.str.replace(r"\s+", " ", regex=True).str.strip()
    canonical = _normalize_missing_text(canonical)
    spellings = canonical.value_counts()
    most_used = {}
    for spelling in spellings.index:
        label = spelling.title() if spelling.islower() else spelling
        most_used.setdefault(spelling.casefold(), label)
    return canonical.str.casefold().map(most_used).astype("string")


def _normalize_category_label(value):
    if pd.isna(value):
        return pd.NA
    normalized = str(value)
    normalized = re.sub(r"[_\-]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    if not normalized:
        return pd.NA
    return normalized.casefold()


# Fuzzy category-spelling merge (docs/known_issues.md #2): case/separator folding
# alone merges "COMPLETE"/"Complete" but leaves "Complete"/"Completed" as separate
# categories. FUZZY_MATCH_MIN_LENGTH guards against short codes/antonyms that are
# trivially within FUZZY_MATCH_MAX_DISTANCE of each other (e.g. "North"/"South" is
# edit-distance 2, "Cc"/"Dc" is edit-distance 1) being spuriously merged just
# because they clear the distance bar - verified against a real dataset's category
# values (see repo memory) that this length gate keeps every legitimate merge
# ("Complete"/"Completed", "Cancelled"/"Canceled", "Bank Transfer"/"Banktransfer",
# "Credit Card"/"Creditcard", "Debit Card"/"Debitcard", "Pay Pal"/"Paypal") while
# excluding every observed false-positive risk ("Card"/"Cash", "Cc"/"Dc",
# "North"/"South", "East"/"West", single-letter region codes). A same-column,
# same-length-class pair passing both of those bars can still be two genuinely
# different real-world names (confirmed on real data: "Houston"/"Boston" is
# edit-distance 2 and both are 6+ chars) - real spelling variants/typos of the
# same word essentially never change the leading character, so also requiring
# a matching first character (case-insensitive) catches this without rejecting
# any of the legitimate merges above (all of which already share their first
# letter).
FUZZY_MATCH_MAX_DISTANCE = 2
FUZZY_MATCH_MIN_LENGTH = 6
FUZZY_REVIEW_ROW_PCT = 5.0
FUZZY_RARE_VALUE_PCT = 1.0
LOW_CARDINALITY_MAX = 3
# Pairwise edit-distance matching is useful for ordinary categorical columns,
# but becomes quadratic and not meaningful for product-like high-cardinality fields.
FUZZY_MAX_CATEGORY_LABELS = 500

GEOGRAPHIC_COLUMN_TOKENS = {"country", "countries", "nation", "state", "province"}


def _levenshtein_distance(a, b):
    if a == b:
        return 0
    len_a, len_b = len(a), len(b)
    if len_a == 0:
        return len_b
    if len_b == 0:
        return len_a

    previous_row = list(range(len_b + 1))
    for i, char_a in enumerate(a, 1):
        current_row = [i] + [0] * len_b
        for j, char_b in enumerate(b, 1):
            cost = 0 if char_a == char_b else 1
            current_row[j] = min(
                previous_row[j] + 1,      # deletion
                current_row[j - 1] + 1,   # insertion
                previous_row[j - 1] + cost,  # substitution
            )
        previous_row = current_row
    return previous_row[len_b]


def _build_canonical_category_map(value_counts):
    """Cluster near-duplicate category labels into a canonical form.

    `value_counts` is a pandas Series (label -> row count) of already
    exact/case-folded distinct labels for one column. The mapping is built
    entirely from these observed labels - no hardcoded variant list. Each
    cluster's canonical label is its most frequent member (ties broken by
    first-seen order in `value_counts`, which pandas already sorts by
    frequency descending).

    Returns:
        mapping: {raw_label -> canonical_label} for every label (identity for
            labels that didn't merge with anything).
        merges: list of {raw, canonical, row_count, edit_distance} for labels
            that DID get merged into a different canonical label.
        flagged: list of {label, row_count, near_candidate, edit_distance} for
            singleton labels that have a same-column near neighbor excluded
            only by FUZZY_MATCH_MIN_LENGTH - left unmapped, surfaced for
            manual review rather than guessed at.
    """
    labels = list(value_counts.index)
    total_count = int(value_counts.sum())
    low_cardinality = len(labels) <= LOW_CARDINALITY_MAX
    canonical_for = {}
    clusters = []

    def _fuzzy_eligible(a, b):
        if low_cardinality:
            return False
        if min(len(a), len(b)) < FUZZY_MATCH_MIN_LENGTH:
            return False
        if a[0].lower() != b[0].lower():
            return False
        if re.findall(r"\d+", a) != re.findall(r"\d+", b):  # "Tea 250g" is not a typo of "Tea 500g"
            return False
        distance = _levenshtein_distance(a, b)
        if distance > FUZZY_MATCH_MAX_DISTANCE:
            return False
        source_count = int(value_counts[b])
        canonical_count = int(value_counts[a])
        source_pct = source_count / max(total_count, 1) * 100
        canonical_pct = canonical_count / max(total_count, 1) * 100
        return source_pct <= FUZZY_RARE_VALUE_PCT and canonical_pct > source_pct and source_pct <= FUZZY_REVIEW_ROW_PCT

    for label in labels:
        if label in canonical_for:
            continue
        members = [label]
        canonical_for[label] = label
        for other in labels:
            if other in canonical_for:
                continue
            if _fuzzy_eligible(label, other):
                canonical_for[other] = label
                members.append(other)
        clusters.append((label, members))

    mapping = {}
    merges = []
    for canonical, members in clusters:
        for member in members:
            mapping[member] = canonical
            if member != canonical:
                merges.append({
                    "raw": member,
                    "canonical": canonical,
                    "row_count": int(value_counts[member]),
                    "edit_distance": _levenshtein_distance(member, canonical),
                })

    flagged = []
    for canonical, members in clusters:
        if len(members) != 1:
            continue
        label = members[0]
        best = None
        for other in labels:
            if other == label:
                continue
            if label[0].lower() != other[0].lower():
                continue
            distance = _levenshtein_distance(label, other)
            if distance <= FUZZY_MATCH_MAX_DISTANCE and min(len(label), len(other)) < FUZZY_MATCH_MIN_LENGTH:
                if best is None or distance < best[1]:
                    best = (other, distance)
        if best:
            flagged.append({
                "label": label,
                "row_count": int(value_counts[label]),
                "near_candidate": best[0],
                "edit_distance": best[1],
            })

    return mapping, merges, flagged


def _fuzzy_canonicalize_categories(df, schema_blueprint):
    """Merge near-duplicate category spellings that survive the exact
    case/separator fold in `_standardize_text_columns` (e.g. "Complete" vs
    "Completed", "Cancelled" vs "Canceled"). Applies to the same columns
    `_standardize_text_columns` canonicalizes (categorical_label/geographic
    semantic tags, or one_hot/ordinal encoded columns) - the canonical
    mapping is built fresh from each column's own distinct values.
    """
    notes = []
    normalization_applied = {}
    df = df.copy()

    for col, meta in schema_blueprint.items():
        if col not in df.columns:
            continue
        if meta.get("is_identifier"):
            continue

        encoding_strategy = meta.get("encoding_strategy") if isinstance(meta.get("encoding_strategy"), dict) else {}
        semantic_tag = meta.get("semantic_tag")
        should_canonicalize = semantic_tag in {"categorical_label", "geographic"} or encoding_strategy.get("method") in {"one_hot", "ordinal"}
        if not should_canonicalize:
            continue

        column_tokens = set(re.split(r"[^a-z0-9]+", col.casefold()))
        if semantic_tag == "geographic" or column_tokens & GEOGRAPHIC_COLUMN_TOKENS:
            notes.append(f"{col}: fuzzy category normalization disabled for closed geographic vocabulary; left as-is")
            continue

        series = df[col].dropna()
        if series.empty:
            continue

        value_counts = series.astype("string").value_counts()
        if len(value_counts) < 2:
            continue
        if len(value_counts) > FUZZY_MAX_CATEGORY_LABELS:
            notes.append(
                f"{col}: fuzzy category normalization skipped (high cardinality: "
                f"{len(value_counts)} distinct labels)"
            )
            continue

        mapping, merges, flagged = _build_canonical_category_map(value_counts)

        if merges:
            df[col] = df[col].map(lambda v: mapping.get(v, v) if pd.notna(v) else v)
            normalization_applied[col] = merges
            for merge in merges:
                notes.append(
                    f"{col}: fuzzy-canonicalized '{merge['raw']}' -> '{merge['canonical']}' "
                    f"({merge['row_count']} rows, edit_distance={merge['edit_distance']})"
                )

        for flag in flagged:
            notes.append(
                f"{col}: '{flag['label']}' ({flag['row_count']} rows) not confidently mapped - "
                f"nearest candidate '{flag['near_candidate']}' (edit_distance={flag['edit_distance']}) "
                f"is below the {FUZZY_MATCH_MIN_LENGTH}-char minimum length safeguard; left as-is, "
                f"flagged for manual review"
            )

    return df, notes, normalization_applied


def _is_categorical_for_encoding(meta):
    if not isinstance(meta, dict):
        return False
    if meta.get("is_identifier"):
        return False
    semantic_tag = meta.get("semantic_tag")
    intended_type = meta.get("intended_type")
    # Defense-in-depth: never one-hot/ordinal encode an actual datetime column,
    # even if semantic_tag was mistagged as categorical_label/geographic upstream
    # (e.g. a bad LLM call or a date string that dodges the parseability check).
    if intended_type == "datetime":
        return False
    if semantic_tag in {"categorical_label", "geographic"}:
        return True
    if intended_type in {"string", "category"}:
        strategy = meta.get("encoding_strategy")
        if isinstance(strategy, dict) and strategy.get("method") in {"one_hot", "ordinal"}:
            return True
        return semantic_tag not in {"text", "datetime"}
    return False


def _log_null_diff(before_df, after_df, step_name):
    """Return per-column null-count deltas for debugging and regression detection."""
    notes = []
    shared_cols = [c for c in before_df.columns if c in after_df.columns]
    for col in shared_cols:
        before_nulls = int(before_df[col].isna().sum())
        after_nulls = int(after_df[col].isna().sum())
        if before_nulls != after_nulls:
            delta = after_nulls - before_nulls
            direction = "increased" if delta > 0 else "decreased"
            notes.append(
                f"{step_name} null diff [{col}]: {before_nulls} -> {after_nulls} "
                f"({direction} by {abs(delta)})"
            )
    return notes


def _is_count_field(col, meta):
    if meta.get("semantic_tag") == "count":
        return True
    return bool(re.search(r"\b(count|counts|qty|quantity|quantities|units|num|number)\b", col.lower()))


def _blank_missing_text(series):
    """Blank out placeholders such as "N/A" so they are not reported as unreadable."""
    if pd.api.types.is_numeric_dtype(series):
        return series
    is_placeholder = series.map(lambda v: isinstance(v, str) and v.strip().lower() in MISSING_TEXT).astype(bool)
    return series.mask(is_placeholder)


def _parse_number_column(series):
    """Read numbers from text, treating "12%" as 12."""
    if not pd.api.types.is_numeric_dtype(series):
        series = series.map(lambda v: re.sub(r"\s*%\s*$", "", v) if isinstance(v, str) else v)
    return parse_money(series)


def _coerce_types(df, schema_blueprint):
    notes = []
    df = df.copy()
    for col, meta in schema_blueprint.items():
        if col not in df.columns:
            continue

        intended = meta.get("intended_type", "string")
        try:
            if intended in ("float", "int"):
                before_nulls = _blank_missing_text(df[col]).isna().sum()
                df[col] = _parse_number_column(df[col])
                new_nulls = int(df[col].isna().sum() - before_nulls)
                if new_nulls > 0:
                    notes.append(f"{col}: {new_nulls} values could not be cast to {intended} -> NaN")
                if intended == "int" and df[col].notna().all() and (df[col] % 1 == 0).all():
                    df[col] = df[col].astype(int)
            elif intended == "datetime":
                df[col], meta["date_reading"] = read_dates(df[col])
                notes.append(f"{col}: read as dates {meta['date_reading']}")
            elif intended == "boolean":
                df[col] = df[col].map(
                    lambda x: True if str(x).strip().lower() in ("true", "1", "yes")
                    else False if str(x).strip().lower() in ("false", "0", "no")
                    else np.nan
                )
                notes.append(f"{col}: coerced to boolean")
            elif intended in ("category", "string"):
                df[col] = _normalize_missing_text(df[col])
        except Exception as e:
            notes.append(f"{col}: coercion failed - {e}")

    return df, notes


def _clean_currency_values(df, schema_blueprint, config, ledger=None):
    notes = []

    for col, meta in schema_blueprint.items():
        if col not in df.columns:
            continue
        if meta.get("semantic_tag") != "currency":
            continue
        if meta.get("intended_type") not in ("float", "int"):
            notes.append(
                f"{col}: currency tag detected but intended_type={meta.get('intended_type')} -> skipped numeric currency parsing"
            )
            continue

        original_series = df[col]
        original_nulls = int(original_series.isna().sum())
        before_null_pct = (original_nulls / max(len(df), 1)) * 100

        parsed = parse_money(original_series)
        original_series = _blank_missing_text(original_series)
        parse_failed_mask = original_series.notna() & parsed.isna()
        parse_failed_col = f"{col}_parse_failed"

        df[col] = parsed
        df[parse_failed_col] = parse_failed_mask.astype(int)

        new_nulls = int(parsed.isna().sum())
        after_null_pct = (new_nulls / max(len(df), 1)) * 100
        failed_count = int(parse_failed_mask.sum())
        failed_pct = (failed_count / max(len(df), 1)) * 100
        
        notes.append(
            f"{col}: currency cleaned, {new_nulls} unparseable values -> NaN, "
            f"{failed_count} failures flagged in [{parse_failed_col}]"
        )
        
        if ledger:
            ledger.record_column_action(col, "currency_clean", before_null_pct, after_null_pct, "multi-currency formats")
            if failed_count > 0:
                ledger.record_parse_failure(col, failed_pct, failed_count)

        if parsed.notna().sum() == 0:
            notes.append(f"{col}: no readable amounts in this column - review")
            continue

        max_abs = float(parsed.abs().max())
        if max_abs > config["currency_max_abs_value"]:
            notes.append(f"{col}: contains unusually large amounts (up to {max_abs:,.2f}) - review")

    return df, notes


def _standardize_text_columns(df, schema_blueprint):
    notes = []
    for col, meta in schema_blueprint.items():
        if col not in df.columns:
            continue
        if meta.get("intended_type") not in ("string", "category"):
            continue
        if meta.get("is_identifier"):
            continue

        encoding_strategy = meta.get("encoding_strategy") if isinstance(meta.get("encoding_strategy"), dict) else {}
        semantic_tag = meta.get("semantic_tag")
        should_canonicalize = semantic_tag in {"categorical_label", "geographic"} or encoding_strategy.get("method") in {"one_hot", "ordinal"}

        # Canonicalize only columns Agent 2 marked as categorical-ish; free text stays conservative.
        if should_canonicalize:
            df[col] = _canonicalize_text_values(df[col])
            notes.append(
                f"{col}: text standardized (null normalization + separator cleanup + case canonicalization)"
            )
        else:
            text_series = _normalize_missing_text(df[col])
            if meta.get("text_case_strategy") == "title":
                df[col] = text_series.str.title()
                notes.append(f"{col}: text standardized (strip + title-case + null normalization)")
                continue

            df[col] = text_series
            notes.append(f"{col}: text standardized (strip + null normalization)")

    return df, notes


ONE_HOT_LOW_CARDINALITY = 10  # <= this: standard full one-hot encoding
ONE_HOT_TOP_N = 8             # for cardinality > ONE_HOT_LOW_CARDINALITY: top-N categories + a single "Other" bucket


def _encode_categorical_columns(df, schema_blueprint):
    notes = []
    encoded_schema_entries = {}
    df = df.copy()

    for col, meta in schema_blueprint.items():
        if col not in df.columns:
            continue
        if not _is_categorical_for_encoding(meta):
            continue

        strategy = meta.get("encoding_strategy") if isinstance(meta.get("encoding_strategy"), dict) else {"method": "none"}
        method = str(strategy.get("method", "none")).lower()
        if method == "none":
            continue

        if not meta.get("analysis_allowed", True):
            notes.append(f"{col}: encoding skipped (analysis_allowed=false)")
            continue

        if method == "ordinal":
            order = strategy.get("order")
            if not isinstance(order, list) or not order:
                notes.append(f"{col}: ordinal encoding skipped (missing order list)")
                continue

            order_map = {
                normalized_level: index
                for index, level in enumerate(order)
                for normalized_level in [_normalize_category_label(level)]
                if pd.notna(normalized_level)
            }
            encoded_col = f"{col}__ordinal"
            df[encoded_col] = df[col].map(lambda value: order_map.get(_normalize_category_label(value), pd.NA)).astype("Int64")
            encoded_schema_entries[encoded_col] = {
                "intended_type": "int",
                "semantic_tag": "encoded_category",
                "is_identifier": False,
                "scaling_allowed": False,
                "imputation_strategy": "none",
                "encoding_strategy": {"method": "none", "reason": f"derived ordinal encoding from {col}"},
                "analysis_allowed": False,
                "notes": f"ordinal encoding derived from {col}",
                "source_column": col,
            }
            notes.append(f"{col}: ordinal encoded into [{encoded_col}]")
            continue

        if method == "one_hot":
            cardinality = int(df[col].nunique(dropna=True))
            near_unique = len(df) > 0 and (cardinality / len(df)) > 0.5
            if near_unique and cardinality > ONE_HOT_LOW_CARDINALITY:
                # Safety net: a column this close to unique-per-row (e.g. a
                # mistagged date/ID that slipped past upstream checks) makes
                # one-hot/top-N+Other encoding meaningless — the "Other" bucket
                # would swallow almost every row. Skip encoding entirely instead
                # of exploding the column count.
                notes.append(
                    f"{col}: one-hot encoding skipped (cardinality={cardinality} is "
                    f"{cardinality / len(df) * 100:.1f}% of rows — looks like an "
                    f"identifier/date, not a nominal category)"
                )
                continue
            if cardinality <= ONE_HOT_LOW_CARDINALITY:
                # Low cardinality → standard full one-hot encoding
                encoded = pd.get_dummies(df[col].astype("string"), prefix=col, prefix_sep="__", dummy_na=False)
                encoded = encoded.astype(int)
                df = pd.concat([df, encoded], axis=1)
                for encoded_col in encoded.columns:
                    encoded_schema_entries[encoded_col] = {
                        "intended_type": "int",
                        "semantic_tag": "encoded_category",
                        "is_identifier": False,
                        "scaling_allowed": False,
                        "imputation_strategy": "none",
                        "encoding_strategy": {"method": "none", "reason": f"derived one-hot encoding from {col}"},
                        "analysis_allowed": False,
                        "notes": f"one-hot encoded from {col}",
                        "source_column": col,
                    }
                notes.append(
                    f"{col}: one-hot encoded into {len(encoded.columns)} columns "
                    f"(cardinality={cardinality} <= {ONE_HOT_LOW_CARDINALITY} threshold)"
                )
            else:
                # High cardinality → top-N + single "Other" bucket
                top_cats = (
                    df[col].astype("string")
                    .value_counts(dropna=True)
                    .nlargest(ONE_HOT_TOP_N)
                    .index.tolist()
                )
                bucketed = df[col].astype("string").apply(
                    lambda v: v if (pd.notna(v) and v != "<NA>" and v in top_cats) else "Other"
                )
                encoded = pd.get_dummies(bucketed, prefix=col, prefix_sep="__", dummy_na=False)
                encoded = encoded.astype(int)
                df = pd.concat([df, encoded], axis=1)
                for encoded_col in encoded.columns:
                    encoded_schema_entries[encoded_col] = {
                        "intended_type": "int",
                        "semantic_tag": "encoded_category",
                        "is_identifier": False,
                        "scaling_allowed": False,
                        "imputation_strategy": "none",
                        "encoding_strategy": {"method": "none", "reason": f"derived top-{ONE_HOT_TOP_N}+Other encoding from {col}"},
                        "analysis_allowed": False,
                        "notes": f"top-{ONE_HOT_TOP_N}+Other encoded from {col} (cardinality={cardinality})",
                        "source_column": col,
                    }
                notes.append(
                    f"{col}: top-{ONE_HOT_TOP_N}+Other one-hot encoded into {len(encoded.columns)} columns "
                    f"(cardinality={cardinality} > {ONE_HOT_LOW_CARDINALITY} threshold; "
                    f"top categories: {top_cats[:3]}...)"
                )
            continue

        notes.append(f"{col}: encoding skipped (unsupported strategy={method})")

    if encoded_schema_entries:
        schema_blueprint.update(encoded_schema_entries)

    return df, notes


def _impute(df, schema_blueprint):
    """Label blank categories "Unknown"; leave every other blank blank.

    A shop's report must add up to its own records, so missing quantities,
    amounts and dates are reported, never estimated, and no row is dropped.
    """
    notes = []
    df = df.copy()
    for col, meta in schema_blueprint.items():
        if col not in df.columns:
            continue
        missing_count = int(df[col].isna().sum())
        if missing_count == 0:
            continue

        policy = meta.get("null_policy") if isinstance(meta.get("null_policy"), dict) else {}
        is_label = meta.get("semantic_tag") == "categorical_label" and not pd.api.types.is_numeric_dtype(df[col])
        if policy.get("action") == "impute_unknown_label" and is_label:
            df[col] = df[col].fillna("Unknown")
            notes.append(f"{col}: {missing_count} blank labels set to 'Unknown'")
        else:
            notes.append(f"{col}: {missing_count} blanks left blank and flagged")
    return df, notes


def _extract_date_features(df, schema_blueprint):
    notes = []
    for col, meta in schema_blueprint.items():
        if col not in df.columns:
            continue
        if meta.get("semantic_tag") != "datetime":
            continue

        try:
            dt = read_dates(df[col])[0]
            df[f"{col}_year"] = dt.dt.year
            df[f"{col}_month"] = dt.dt.month
            df[f"{col}_quarter"] = dt.dt.quarter
            df[f"{col}_day"] = dt.dt.day
            df[f"{col}_day_of_week"] = dt.dt.dayofweek
            df[f"{col}_is_weekend"] = (dt.dt.dayofweek >= 5).astype(int)
            df[f"{col}_week_of_year"] = dt.dt.isocalendar().week.astype("Int64")
            notes.append(f"{col}: extracted year, month, quarter, day, day_of_week, is_weekend, week_of_year")
        except Exception as e:
            notes.append(f"{col}: date feature extraction failed - {e}")

    return df, notes


def _find_col(df, keywords):
    """Whole-word keyword matching; prevents accidental substring matches."""
    for col in df.columns:
        col_lower = col.lower()
        for kw in keywords:
            if re.search(rf"\b{re.escape(kw)}\b", col_lower):
                return col
    return None


def _find_financial_role_col(df, schema_blueprint, role, require_variation=False):
    """Find a numeric column whose Agent 2 financial_role tag matches `role`.

    Preferred over name-keyword guessing because it uses Agent 2's explicit
    classification (see agent_2._derive_financial_role) instead of treating
    e.g. "income" as a synonym for "revenue". When `require_variation` is
    set, constant/near-constant columns are skipped - a flat "revenue"
    column (a known quirk in some public datasets, e.g. a placeholder
    column) is not a usable business metric even if the tag matches.
    """
    schema_blueprint = schema_blueprint or {}
    candidates = []
    for col in df.columns:
        meta = schema_blueprint.get(col, {})
        if not (isinstance(meta, dict) and meta.get("financial_role") == role and _is_numeric_col(df, col)):
            continue
        if require_variation:
            values = pd.to_numeric(df[col], errors="coerce").dropna()
            if len(values) < 2 or values.nunique() <= 1:
                continue
        candidates.append(col)

    if not candidates:
        return None

    per_unit_tokens = {"unit", "per", "avg", "average", "each"}
    aggregate_candidates = [
        col for col in candidates
        if not (set(re.split(r"[^a-z0-9]+", str(col).lower())) & per_unit_tokens)
    ]
    return (aggregate_candidates or candidates)[0]


def _is_numeric_col(df, col):
    """Returns True only if 80%+ of column values are numeric."""
    if col is None or col not in df.columns:
        return False
    numeric_check = pd.to_numeric(df[col], errors="coerce")
    return numeric_check.notna().sum() / max(len(df), 1) >= 0.8


def _discount_basis(revenue, discount, units, price):
    """"gross" if revenue is before the discount, "net" if after, None if the file does not settle it."""
    listed = units * price
    known = revenue.notna() & listed.notna() & discount.notna() & (discount != 0)
    if not known.any():
        return None
    tolerance = np.maximum(0.02, listed.abs() * 0.001)
    # Some exports write discounts as negative amounts.
    for basis, expected in (("gross", listed), ("net", listed - discount.abs())):
        if ((revenue - expected).abs() <= tolerance)[known].mean() >= 0.9:
            return basis
    return None


def _derive_business_metrics(df, schema_blueprint=None):
    notes = []
    schema_blueprint = schema_blueprint or {}
    # Records which source column(s) each derived_* metric is a direct formula
    # of (e.g. derived_profit = rev_col - cost_col), so Agent 4 can exclude
    # these known-formulaic pairs from "Top Correlations" instead of relying
    # on a correlation-value cutoff (docs/known_issues.md #5).
    derivation_map = {}

    # Prefer Agent 2's explicit financial_role tag over name-keyword guessing
    # so a customer/personal attribute like "Income" is never conflated with
    # company revenue. "income" is intentionally NOT a revenue keyword below.
    # require_variation=True skips a constant "revenue" column (e.g. a
    # placeholder field) in favor of the spend-proxy fallback below.
    rev_col = (
        _find_financial_role_col(df, schema_blueprint, "revenue", require_variation=True)
        or _find_col(df, ["revenue", "total_sales", "net_sales", "total_amount"])
    )
    cost_col = (
        _find_financial_role_col(df, schema_blueprint, "cost")
        or _find_col(df, ["cost_price", "cost", "expense", "cogs", "expenditure"])
    )
    unit_col = _find_col(df, ["units_sold", "units", "quantity", "qty", "volume"])
    price_col = (
        _find_financial_role_col(df, schema_blueprint, "price")
        or _find_col(df, ["unit_price", "price", "rate", "mrp", "selling_price"])
    )
    discount_col = (
        _find_financial_role_col(df, schema_blueprint, "discount")
        or _find_col(df, ["discount_amount", "discount", "rebate", "deduction"])
    )
    budget_col = (
        _find_financial_role_col(df, schema_blueprint, "budget")
        or _find_col(df, ["budget", "target", "planned", "projected"])
    )
    tax_col = (
        _find_financial_role_col(df, schema_blueprint, "tax")
        or _find_col(df, ["tax_amount", "tax", "vat", "gst", "duty"])
    )
    ship_col = _find_col(df, ["shipping", "freight", "delivery_cost", "logistics"])

    date_columns = {
        re.sub(r"[^a-z0-9]+", "_", str(col).lower()).strip("_"): col
        for col in df.columns
    }
    order_date_col = date_columns.get("order_date")
    ship_date_col = date_columns.get("ship_date")

    rev_col = rev_col if _is_numeric_col(df, rev_col) else None
    cost_col = cost_col if _is_numeric_col(df, cost_col) else None
    unit_col = unit_col if _is_numeric_col(df, unit_col) else None
    price_col = price_col if _is_numeric_col(df, price_col) else None
    discount_col = discount_col if _is_numeric_col(df, discount_col) else None
    budget_col = budget_col if _is_numeric_col(df, budget_col) else None
    tax_col = tax_col if _is_numeric_col(df, tax_col) else None
    ship_col = ship_col if _is_numeric_col(df, ship_col) else None

    for col in [rev_col, cost_col, unit_col, price_col, discount_col, budget_col, tax_col, ship_col]:
        if col and col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    if rev_col and cost_col:
        df["derived_profit"] = df[rev_col] - df[cost_col]
        df["derived_profit_margin_pct"] = (df["derived_profit"] / df[rev_col].replace(0, np.nan)) * 100
        notes.append(f"Derived: profit and profit_margin_pct from [{rev_col}] - [{cost_col}]")
        derivation_map["derived_profit"] = [rev_col, cost_col]
        derivation_map["derived_profit_margin_pct"] = ["derived_profit", rev_col]

    if rev_col and unit_col:
        df["derived_revenue_per_unit"] = df[rev_col] / df[unit_col].replace(0, np.nan)
        notes.append(f"Derived: revenue_per_unit from [{rev_col}] / [{unit_col}]")
        derivation_map["derived_revenue_per_unit"] = [rev_col, unit_col]

    if order_date_col and ship_date_col:
        order_dates = read_dates(df[order_date_col])[0]
        ship_dates = read_dates(df[ship_date_col])[0]
        df["derived_days_to_ship"] = (ship_dates - order_dates).dt.total_seconds() / 86400
        notes.append(f"Derived: days_to_ship from [{order_date_col}] - [{ship_date_col}]")
        derivation_map["derived_days_to_ship"] = [order_date_col, ship_date_col]

    if not rev_col and price_col and unit_col:
        df["derived_total_revenue"] = df[price_col] * df[unit_col]
        notes.append(f"Derived: total_revenue from [{price_col}] * [{unit_col}]")
        derivation_map["derived_total_revenue"] = [price_col, unit_col]

    basis = (
        _discount_basis(df[rev_col], df[discount_col], df[unit_col], df[price_col])
        if rev_col and discount_col and unit_col and price_col else None
    )
    if basis:
        discount = df[discount_col].abs()
        before_discount = df[rev_col] if basis == "gross" else df[rev_col] + discount
        df["derived_discount_pct"] = (discount / before_discount.replace(0, np.nan)) * 100
        derivation_map["derived_discount_pct"] = [discount_col, rev_col]
        notes.append(f"Derived: discount_pct from [{discount_col}] and [{rev_col}], which is {basis} of discount")
        if basis == "gross":
            df["derived_revenue_after_discount"] = df[rev_col] - discount
            derivation_map["derived_revenue_after_discount"] = [rev_col, discount_col]
        elif "derived_revenue_per_unit" in df:
            derivation_map["derived_revenue_per_unit"] = [rev_col, unit_col, price_col, discount_col]
    elif rev_col and discount_col:
        notes.append(f"Discount left as it is: the file does not show whether [{rev_col}] is before or after [{discount_col}]")

    if rev_col and budget_col:
        df["derived_budget_variance"] = df[rev_col] - df[budget_col]
        df["derived_budget_variance_pct"] = (df["derived_budget_variance"] / df[budget_col].replace(0, np.nan)) * 100
        notes.append(f"Derived: budget_variance and variance_pct from [{rev_col}] and [{budget_col}]")
        derivation_map["derived_budget_variance"] = [rev_col, budget_col]
        derivation_map["derived_budget_variance_pct"] = ["derived_budget_variance", budget_col]

    if cost_col and tax_col and ship_col:
        df["derived_total_cost"] = df[cost_col] + df[tax_col] + df[ship_col]
        notes.append(f"Derived: total_cost from [{cost_col}] + [{tax_col}] + [{ship_col}]")
        derivation_map["derived_total_cost"] = [cost_col, tax_col, ship_col]
    elif cost_col and tax_col:
        df["derived_total_cost_with_tax"] = df[cost_col] + df[tax_col]
        notes.append(f"Derived: total_cost_with_tax from [{cost_col}] + [{tax_col}]")
        derivation_map["derived_total_cost_with_tax"] = [cost_col, tax_col]

    # No explicit company revenue column exists (e.g. a customer/marketing
    # dataset with only per-category spend columns, like MntWines/MntFruits).
    # Rather than silently reusing a customer attribute (like Income) as if
    # it were revenue, derive an honest proxy from actual spend columns.
    if not rev_col:
        spend_cols = [
            col for col, meta in schema_blueprint.items()
            if isinstance(meta, dict)
            and meta.get("financial_role") == "spend"
            and _is_numeric_col(df, col)
        ]
        if len(spend_cols) >= 2:
            for col in spend_cols:
                df[col] = pd.to_numeric(df[col], errors="coerce")
            df["derived_total_spend"] = df[spend_cols].sum(axis=1, skipna=True)
            notes.append(
                f"Derived: total_spend = sum({', '.join(spend_cols)}) "
                "(no company revenue column found; using per-category spend as an "
                "honest proxy rather than treating a customer attribute like income as revenue)"
            )
            derivation_map["derived_total_spend"] = list(spend_cols)

    if not notes:
        notes.append("Derived metrics: no matching column pairs found")

    return df, notes, derivation_map


def _tag_derived_metrics_in_schema(schema_blueprint, derivation_map):
    """
    Update schema_blueprint with semantic tags for derived metrics based on their source columns.
    This prevents validation rules from incorrectly applying generic bounds to financial columns.
    E.g., if derived_revenue_after_discount comes from a revenue column, tag it as 'currency'.
    """
    schema_blueprint = schema_blueprint or {}
    derivation_map = derivation_map or {}
    
    for derived_col, source_cols in derivation_map.items():
        if not isinstance(source_cols, list):
            source_cols = [source_cols]
        
        # Determine the semantic tag for this derived metric based on its source columns
        source_tags = set()
        for src_col in source_cols:
            if src_col in schema_blueprint and isinstance(schema_blueprint[src_col], dict):
                src_tag = schema_blueprint[src_col].get("semantic_tag")
                if src_tag:
                    source_tags.add(src_tag)
        
        # Assign semantic tag to derived column
        if "currency" in source_tags:
            # Financial derivation (revenue, cost, profit, discount amount, etc.)
            if derived_col not in schema_blueprint:
                schema_blueprint[derived_col] = {}
            elif not isinstance(schema_blueprint[derived_col], dict):
                schema_blueprint[derived_col] = {}
            schema_blueprint[derived_col]["semantic_tag"] = "currency"
            schema_blueprint[derived_col]["derived_from"] = source_cols
        
        elif "percentage" in source_tags or "discount" in source_tags:
            # Percentage derivation (discount_pct, margin_pct, etc.)
            if derived_col not in schema_blueprint:
                schema_blueprint[derived_col] = {}
            elif not isinstance(schema_blueprint[derived_col], dict):
                schema_blueprint[derived_col] = {}
            schema_blueprint[derived_col]["semantic_tag"] = "percentage"
            schema_blueprint[derived_col]["derived_from"] = source_cols


# ─────────────────────────────────────────────────────────────────────────────
# 3d — DERIVED METRIC / GROUND-TRUTH RECONCILIATION
# ─────────────────────────────────────────────────────────────────────────────
# A derived_* column is a formula over other columns; if the source data
# ALREADY has a column representing the same concept, the two must actually
# agree. This is a dataset-agnostic check driven entirely by `derivation_map`
# (already built above) and column-name-token overlap - never hardcoded to a
# specific column pair - so it fires for any dataset/derivation.
RECONCILIATION_MIN_CORR = 0.99
RECONCILIATION_MAX_MAPE_PCT = 1.0
RECONCILIATION_MIN_PAIRS = 5
_RECONCILIATION_STOPWORDS = {"derived", "pct", "percent", "percentage", "per", "with", "to", "of", "the", "a", "amount"}
_RECONCILIATION_EXCLUDE_SUFFIXES = (
    "_raw", "_scaled", "_was_clipped",
    "_range_failed", "_rate_failed", "_reconciliation_failed", "_parse_failed",
)


def _concept_tokens(col_name):
    tokens = set(re.split(r"[^a-z0-9]+", str(col_name).lower())) - _RECONCILIATION_STOPWORDS
    return {t for t in tokens if t}


def _find_reconciliation_match(df, derived_col, source_cols, concept_cache):
    """Find an existing non-derived column whose name fully covers the derived
    column's concept tokens (e.g. concept {"profit","margin"} matches a column
    named "Profit_Margin") - conservative full-coverage matching to avoid
    false positives against unrelated but partially-overlapping names."""
    concept = _concept_tokens(derived_col)
    if not concept:
        return None
    excluded = set(source_cols or []) | {derived_col}
    for col in df.columns:
        if col in excluded or col.startswith("derived_") or col.endswith(_RECONCILIATION_EXCLUDE_SUFFIXES):
            continue
        if not _is_numeric_col(df, col):
            continue
        candidate_tokens = concept_cache.setdefault(col, _concept_tokens(col))
        alias_match = (
            derived_col == "derived_revenue_per_unit"
            and "price" in candidate_tokens
            and any(
                token in {"unit", "units"}
                for source in (source_cols or [])
                for token in _concept_tokens(source)
            )
        )
        if (concept and concept <= candidate_tokens) or alias_match:
            return col
    return None


def _find_redundant_derived_metrics(df, derivation_map):
    """Return derived columns that agree with an existing raw equivalent."""
    redundant = {}
    concept_cache = {}
    for derived_col, source_cols in (derivation_map or {}).items():
        if derived_col not in df.columns:
            continue
        match_col = _find_reconciliation_match(df, derived_col, source_cols, concept_cache)
        if not match_col:
            continue
        derived_vals = pd.to_numeric(df[derived_col], errors="coerce")
        match_vals = pd.to_numeric(df[match_col], errors="coerce")
        valid = derived_vals.notna() & match_vals.notna()
        if int(valid.sum()) < RECONCILIATION_MIN_PAIRS:
            continue
        d_v, m_v = derived_vals[valid], match_vals[valid]
        corr = float(d_v.corr(m_v)) if d_v.std() > 0 and m_v.std() > 0 else None
        nonzero = valid & (match_vals.abs() > 1e-9)
        mape = None
        if int(nonzero.sum()) >= RECONCILIATION_MIN_PAIRS:
            mape = float(
                (derived_vals[nonzero] - match_vals[nonzero]).abs().div(match_vals[nonzero].abs()).mean() * 100
            )
        if corr is not None and corr >= RECONCILIATION_MIN_CORR and (
            mape is None or mape <= RECONCILIATION_MAX_MAPE_PCT
        ):
            redundant[derived_col] = match_col
    return redundant


def _detect_raw_formula_relationships(df, schema_blueprint):
    """Find validated raw revenue/cost/profit identities for analysis metadata."""
    numeric = [col for col in df.columns if not str(col).startswith("derived_") and _is_numeric_col(df, col)]
    role_columns = {}
    for role in ("revenue", "cost", "profit"):
        role_columns[role] = [
            col for col in numeric
            if isinstance(schema_blueprint.get(col), dict)
            and schema_blueprint[col].get("financial_role") == role
        ]
    role_columns["profit"].extend(
        col for col in numeric
        if "profit" in _concept_tokens(col) and col not in role_columns["profit"]
    )
    relationships = []
    for profit in role_columns["profit"]:
        profit_values = pd.to_numeric(df[profit], errors="coerce")
        for revenue in role_columns["revenue"]:
            revenue_values = pd.to_numeric(df[revenue], errors="coerce")
            for cost in role_columns["cost"]:
                if len({profit, revenue, cost}) < 3:
                    continue
                cost_values = pd.to_numeric(df[cost], errors="coerce")
                valid = profit_values.notna() & revenue_values.notna() & cost_values.notna()
                if int(valid.sum()) < RECONCILIATION_MIN_PAIRS:
                    continue
                expected = revenue_values[valid] - cost_values[valid]
                if np.isclose(profit_values[valid], expected, rtol=1e-6, atol=1e-6).all():
                    relationships.append({"result": profit, "sources": [revenue, cost], "operation": "subtract"})
    return relationships


def _reconcile_derived_metrics(df, derivation_map):
    """For every derived_* metric, check whether the raw data already contains
    an equivalent ground-truth column (matched by name-token overlap, not a
    hardcoded pair) and, if so, verify the derived formula actually agrees
    with it (Pearson r and mean absolute % difference). A silent divergence
    here means the derivation formula or its source-column resolution is
    wrong for THIS dataset, not merely "two unrelated numbers"."""
    notes = []
    divergences = []
    concept_cache = {}
    for derived_col, source_cols in (derivation_map or {}).items():
        if derived_col not in df.columns:
            continue
        match_col = _find_reconciliation_match(df, derived_col, source_cols, concept_cache)
        if not match_col:
            continue
        if derived_col == "derived_revenue_per_unit" and len(source_cols) > 2:
            continue  # after a discount, the price paid is meant to differ from the listed price

        derived_vals = pd.to_numeric(df[derived_col], errors="coerce")
        match_vals = pd.to_numeric(df[match_col], errors="coerce")
        valid = derived_vals.notna() & match_vals.notna()
        if int(valid.sum()) < RECONCILIATION_MIN_PAIRS:
            continue

        d_v, m_v = derived_vals[valid], match_vals[valid]
        corr = float(d_v.corr(m_v)) if d_v.std() > 0 and m_v.std() > 0 else None

        nonzero = valid & (match_vals.abs() > 1e-9)
        mape = None
        if int(nonzero.sum()) >= RECONCILIATION_MIN_PAIRS:
            mape = float(
                (derived_vals[nonzero] - match_vals[nonzero]).abs().div(match_vals[nonzero].abs()).mean() * 100
            )

        diverged = (corr is not None and corr < RECONCILIATION_MIN_CORR) or (
            mape is not None and mape > RECONCILIATION_MAX_MAPE_PCT
        )
        record = {
            "derived_column": derived_col,
            "matched_source_column": match_col,
            "correlation": None if corr is None else round(corr, 4),
            "mape_pct": None if mape is None else round(mape, 2),
            "n": int(valid.sum()),
            "diverged": diverged,
        }
        if diverged:
            msg = (
                f"DERIVED METRIC DIVERGENCE: [{derived_col}] disagrees with existing column "
                f"[{match_col}] (r={record['correlation']}, MAPE={record['mape_pct']}% on n={record['n']} rows) - "
                "the derivation formula or its source-column resolution is likely wrong for this dataset."
            )
            notes.append(msg)
            divergences.append(record)
        else:
            notes.append(
                f"Reconciliation OK: [{derived_col}] agrees with existing column [{match_col}] "
                f"(r={record['correlation']}, MAPE={record['mape_pct']}%)"
            )
    return notes, divergences


def _validate_count_ranges(df, schema_blueprint, ledger=None):
    notes = []
    checks = 0
    failed_rows = 0

    for col, meta in schema_blueprint.items():
        if col not in df.columns or not _is_count_field(col, meta):
            continue

        numeric = pd.to_numeric(df[col], errors="coerce")
        valid = numeric.notna()
        negative_mask = valid & (numeric < 0)
        non_int_mask = valid & (np.floor(numeric) != numeric)
        if name_tokens(col) & {"qty", "quantity", "quantities", "units"}:
            # Shops record returns as negative quantities and sell by weight (1.5 kg).
            violation_mask = pd.Series(False, index=df.index)
            if negative_mask.any():
                notes.append(f"{col}: {int(negative_mask.sum())} negative quantities treated as returns")
        else:
            violation_mask = negative_mask | non_int_mask
        flag_col = f"{col}_range_failed"
        df[flag_col] = violation_mask.astype(int)

        checks += int(valid.sum())
        col_failed = int(violation_mask.sum())
        failed_rows += col_failed
        notes.append(f"{col}: count-range validation -> {col_failed} rows flagged in [{flag_col}]")
        
        if ledger and col_failed > 0:
            pct = (col_failed / max(len(df), 1)) * 100
            ledger.record_range_failure(col, pct, col_failed)
            ledger.record_validation_failure(f"{col}_range_failed", col_failed, len(df))

    return df, notes, {"checks": checks, "failed_rows": failed_rows}


def _validate_financial_constraints(df, config, ledger=None):
    notes = []
    checks = 0
    failed_rows = 0

    amount_col = _find_col(df, ["amount", "revenue", "sales", "subtotal"])
    tax_col = _find_col(df, ["tax_amount", "tax", "vat", "gst"])
    discount_col = _find_col(df, ["discount_amount", "discount", "rebate", "deduction"])
    total_col = _find_col(df, ["total_amount", "grand_total", "invoice_total"])
    margin_col = _find_col(df, ["profit_margin", "derived_profit_margin_pct"])

    if amount_col and tax_col:
        amount = pd.to_numeric(df[amount_col], errors="coerce")
        tax = pd.to_numeric(df[tax_col], errors="coerce")
        valid = amount.notna() & tax.notna() & (amount != 0)
        fail_mask = valid & (tax > amount.abs() * config["max_reasonable_tax_rate"])
        flag_col = f"{tax_col}_rate_failed"
        df[flag_col] = fail_mask.astype(int)
        checks += int(valid.sum())
        col_failed = int(fail_mask.sum())
        failed_rows += col_failed
        notes.append(f"Tax-rate validation [{tax_col}] vs [{amount_col}]: {col_failed} rows flagged")
        if ledger and col_failed > 0:
            pct = (col_failed / max(len(df), 1)) * 100
            ledger.record_range_failure(tax_col, pct, col_failed)
            ledger.record_validation_failure(f"{tax_col}_rate_failed", col_failed, len(df))

    if amount_col and total_col:
        amount = pd.to_numeric(df[amount_col], errors="coerce")
        total = pd.to_numeric(df[total_col], errors="coerce")
        tax_series = pd.to_numeric(df[tax_col], errors="coerce") if tax_col else 0.0
        discount_series = pd.to_numeric(df[discount_col], errors="coerce") if discount_col else 0.0
        expected = amount + tax_series - discount_series
        tol = np.maximum(config["reconciliation_abs_tol"], expected.abs() * config["reconciliation_rel_tol"])
        valid = expected.notna() & total.notna()
        fail_mask = valid & ((total - expected).abs() > tol)
        flag_col = f"{total_col}_reconciliation_failed"
        df[flag_col] = fail_mask.astype(int)
        checks += int(valid.sum())
        col_failed = int(fail_mask.sum())
        failed_rows += col_failed
        notes.append(f"Total reconciliation [{total_col}]: {col_failed} rows flagged")
        if ledger and col_failed > 0:
            pct = (col_failed / max(len(df), 1)) * 100
            ledger.record_validation_failure(f"{total_col}_reconciliation_failed", col_failed, len(df))

    if margin_col:
        margin = pd.to_numeric(df[margin_col], errors="coerce")
        valid = margin.notna()
        if margin_col.endswith("_pct"):
            fail_mask = valid & ((margin < -100) | (margin > 100))
        else:
            fail_mask = valid & ((margin < -1) | (margin > 1))
        flag_col = f"{margin_col}_range_failed"
        df[flag_col] = fail_mask.astype(int)
        checks += int(valid.sum())
        col_failed = int(fail_mask.sum())
        failed_rows += col_failed
        notes.append(f"Profit-margin range validation [{margin_col}]: {col_failed} rows flagged")
        if ledger and col_failed > 0:
            pct = (col_failed / max(len(df), 1)) * 100
            ledger.record_validation_failure(f"{margin_col}_range_failed", col_failed, len(df))

    return df, notes, {"checks": checks, "failed_rows": failed_rows}


def _compute_enhanced_quality_score(df_raw, df_clean, validation_summary, config, data_quality_context=None):
    raw_total_cells = df_raw.shape[0] * df_raw.shape[1]
    clean_total_cells = df_clean.shape[0] * df_clean.shape[1]

    raw_completeness = 1 - (df_raw.isna().sum().sum() / max(raw_total_cells, 1))
    raw_missing_pct = round((1 - raw_completeness) * 100, 2)
    remaining_null_pct = round((df_clean.isna().sum().sum() / max(clean_total_cells, 1)) * 100, 2)
    missing_penalty_pct = max(raw_missing_pct, remaining_null_pct)
    imputation_burden_pct = max(0.0, raw_missing_pct - remaining_null_pct)
    duplicate_rate_pct = round((df_raw.duplicated().sum() / max(len(df_raw), 1)) * 100, 2)

    # Repeated rows that were kept may be real sales, so only removed ones count against the file.
    removed_duplicate_pct = min(duplicate_rate_pct, (1 - len(df_clean) / max(len(df_raw), 1)) * 100)

    total_checks = max(validation_summary.get("checks", 0), 1)
    validation_fail_pct = round((validation_summary.get("failed_rows", 0) / total_checks) * 100, 2)

    weights = config.get("quality_weights", PREPROCESSING_PROFILES[DEFAULT_PROFILE]["quality_weights"])
    component_scores = {
        "completeness": round(max(0.0, 100.0 - missing_penalty_pct), 2),
        "consistency": round(max(0.0, 100.0 - validation_fail_pct), 2),
        "deduplication": round(max(0.0, 100.0 - removed_duplicate_pct), 2),
        "structure": round((len(df_clean) / max(len(df_raw), 1)) * 100, 2),
    }

    score = (
        (weights.get("remaining_null_pct", 0.50) * component_scores["completeness"])
        + (weights.get("validation_fail_pct", 0.40) * component_scores["consistency"])
        + (weights.get("duplicate_rate_pct", 0.10) * component_scores["deduplication"])
    )

    risk_assessment = "low"
    preprocessing_recommendation = "balanced"
    if isinstance(data_quality_context, dict):
        risk_assessment = str(data_quality_context.get("risk_assessment", "low"))
        preprocessing_recommendation = str(data_quality_context.get("preprocessing_recommendation", "balanced"))

    if risk_assessment == "critical":
        score -= 5.0
    elif risk_assessment == "high":
        score -= 2.5

    null_pct_by_column = {
        col: round((df_clean[col].isna().sum() / max(len(df_clean), 1)) * 100, 2)
        for col in df_clean.columns
    }

    return {
        "overall_quality_score": max(0.0, min(100.0, round(score, 2))),
        "raw_completeness_pct": round(raw_completeness * 100, 2),
        "raw_missing_pct": raw_missing_pct,
        "remaining_null_pct": remaining_null_pct,
        "missing_penalty_pct": missing_penalty_pct,
        "imputation_burden_pct": imputation_burden_pct,
        "duplicate_rate_pct": duplicate_rate_pct,
        "validation_fail_pct": validation_fail_pct,
        "component_scores": component_scores,
        "risk_assessment": risk_assessment,
        "preprocessing_recommendation": preprocessing_recommendation,
        "null_pct_by_column": null_pct_by_column,
        "rows_before": int(df_raw.shape[0]),
        "rows_after": int(df_clean.shape[0]),
        "rows_removed": int(df_raw.shape[0] - df_clean.shape[0]),
        "columns_before": int(df_raw.shape[1]),
        "columns_after": int(df_clean.shape[1]),
    }


def _compute_quality_score(df_raw, df_clean, validation_summary, config):
    """Backward-compatible wrapper for the enhanced quality score."""
    return _compute_enhanced_quality_score(df_raw, df_clean, validation_summary, config)


def _export_cleaned_dataset(df, run_id=None):
    """Save the user's own columns, cleaned, to a folder for this run. Returns (path, error)."""
    try:
        output = Path(CLEANED_DIR) / str(run_id or uuid.uuid4().hex[:12]) / "cleaned_data.csv"
        output.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(output, index=False)
        return str(output), None
    except Exception as e:
        return "", f"Failed to export cleaned dataset CSV: {e}"


def _early_exit_with_error(state, errors, preprocessing_log, message):
    errors.append(message)
    return {
        **state,
        "cleaned_df": None,
        "cleaned_csv_path": "",
        "preprocessing_log": preprocessing_log,
        "errors": errors,
    }


def agent3_preprocessor(state: GraphState) -> GraphState:
    errors = state.get("errors", [])
    schema_blueprint = state.get("schema_blueprint", {})
    df = state.get("_df_cache")

    if df is None:
        errors.append("Agent3: No DataFrame in state. Agent 1 or 2 failed.")
        return {**state, "errors": errors}

    if not schema_blueprint:
        errors.append("Agent3: schema_blueprint is empty. Agent 2 failed.")
        return {**state, "errors": errors}

    preprocessing_config, selected_profile, dataset_domain = _build_preprocessing_config(
        state.get("preprocessing_config"),
        state.get("preprocessing_profile"),
        schema_blueprint,
    )

    data_quality_context = {}
    if isinstance(schema_blueprint.get("__metadata__"), dict):
        data_quality_context = schema_blueprint["__metadata__"].get("data_quality_assessment", {}) or {}

    df_raw, df = df, df.copy()
    preprocessing_log = []
    validation_summary = {"checks": 0, "failed_rows": 0}
    ledger = ColumnLedger()
    verbose = _verbose_logging_enabled()

    print(
        f"[Agent 3] Preprocessing: profile={selected_profile} domain={dataset_domain} "
        f"input={df.shape[0]}x{df.shape[1]}"
    )

    input_rows = int(df.shape[0])

    # Step 0: remove repeated rows, but only where a sale number proves the repeat.
    source_rows = np.arange(input_rows)
    repeated = df.duplicated().to_numpy()
    duplicate_samples = _duplicate_key_samples(df)
    df, actual_duplicates, possible_duplicates, sale_number_col = remove_proven_duplicates(df)
    if actual_duplicates:
        source_rows = source_rows[~repeated]
        preprocessing_log.append(
            f"Duplicate removal: {actual_duplicates} repeated row(s) removed because [{sale_number_col}] "
            f"identifies each sale, rows_after={len(df)}"
        )
    elif possible_duplicates:
        preprocessing_log.append(
            f"Duplicate review: {possible_duplicates} identical row(s) kept - they may be separate sales"
        )
    preprocessing_log.append(
        f"Rule definitions: version={rule_manifest()['version']} hash={rule_manifest()['hash']}"
    )
    if duplicate_samples:
        preprocessing_log.append(f"Duplicate row samples: {duplicate_samples}")

    row_accounting = {
        "input_rows": input_rows,
        "exact_duplicates_removed": actual_duplicates,
        "possible_duplicates_kept": possible_duplicates,
        "rows_after_dedup": int(len(df)),
        "rows_dropped_by_canonical_dedup": 0,
        "rows_dropped_by_imputation": 0,
    }

    # Step 1: currency cleanup + strict assertions.
    before_step = df.copy()
    df, notes = _clean_currency_values(df, schema_blueprint, preprocessing_config, ledger)
    preprocessing_log.extend(notes)
    preprocessing_log.extend(_log_null_diff(before_step, df, "Step 1"))
    if verbose:
        print(f"[Agent 3] Step 1 - Currency cleaning done ({len(notes)} columns)")

    before_step = df.copy()
    df, notes = _coerce_types(df, schema_blueprint)
    preprocessing_log.extend(notes)
    preprocessing_log.extend(_log_null_diff(before_step, df, "Step 2"))
    if verbose:
        print(f"[Agent 3] Step 2 - Type coercion done ({len(notes)} actions)")

    before_step = df.copy()
    df, notes = _standardize_text_columns(df, schema_blueprint)
    preprocessing_log.extend(notes)
    preprocessing_log.extend(_log_null_diff(before_step, df, "Step 3"))
    if verbose:
        print(f"[Agent 3] Step 3 - Text standardization done ({len(notes)} columns)")

    before_step = df.copy()
    df, notes, category_normalization = _fuzzy_canonicalize_categories(df, schema_blueprint)
    preprocessing_log.extend(notes)
    preprocessing_log.extend(_log_null_diff(before_step, df, "Step 3a"))
    if verbose:
        print(f"[Agent 3] Step 3a - Fuzzy category canonicalization done ({len(category_normalization)} columns affected)")

    before_step = df.copy()
    repeated = df.duplicated().to_numpy()
    df, canonical_duplicates, possible_duplicates, _ = remove_proven_duplicates(df)
    if canonical_duplicates:
        source_rows = source_rows[~repeated]
    row_accounting["removed_source_rows"] = sorted(set(range(input_rows)) - set(source_rows.tolist()))
    row_accounting["rows_dropped_by_canonical_dedup"] = canonical_duplicates
    row_accounting["possible_duplicates_kept"] = possible_duplicates
    preprocessing_log.append(
        f"Duplicate removal (post-canonicalization): removed={canonical_duplicates}, rows_after={len(df)}"
    )
    preprocessing_log.extend(_log_null_diff(before_step, df, "Step 3b"))
    if verbose:
        print(f"[Agent 3] Step 3b - Canonical dedup done ({canonical_duplicates} rows removed)")

    before_step = df.copy()
    df, notes, derivation_map = _derive_business_metrics(df, schema_blueprint)
    # Tag derived metrics in schema_blueprint to prevent validation rule misconfigurations
    _tag_derived_metrics_in_schema(schema_blueprint, derivation_map)
    preprocessing_log.extend(notes)
    preprocessing_log.extend(_log_null_diff(before_step, df, "Step 3c"))
    if verbose:
        print(f"[Agent 3] Step 3c - Business metrics derived ({len(notes)} metrics)")

    recon_notes, derived_divergences = _reconcile_derived_metrics(df, derivation_map)
    preprocessing_log.extend(recon_notes)
    redundant_derived = _find_redundant_derived_metrics(df, derivation_map)
    for derived_col, canonical_col in redundant_derived.items():
        df.drop(columns=[derived_col], inplace=True)
        derivation_map = {
            derived: [canonical_col if source == derived_col else source for source in sources]
            for derived, sources in derivation_map.items()
            if derived != derived_col
        }
        preprocessing_log.append(
            f"Redundant derived metric removed: [{derived_col}] matches canonical raw column [{canonical_col}]"
        )
    if derived_divergences:
        for divergence in derived_divergences:
            errors.append(
                f"Agent3: DERIVED METRIC DIVERGENCE - [{divergence['derived_column']}] vs "
                f"[{divergence['matched_source_column']}] (r={divergence['correlation']}, "
                f"MAPE={divergence['mape_pct']}%) - review the derivation formula/source columns."
            )
        if verbose:
            print(f"[Agent 3] Step 3d - Reconciliation flagged {len(derived_divergences)} divergence(s)")
    elif verbose:
        print(f"[Agent 3] Step 3d - Reconciliation checked ({len(recon_notes)} note(s), 0 divergences)")

    df, count_validation_notes, count_validation = _validate_count_ranges(df, schema_blueprint, ledger)
    preprocessing_log.extend(count_validation_notes)
    validation_summary["checks"] += count_validation["checks"]
    validation_summary["failed_rows"] += count_validation["failed_rows"]

    df, financial_validation_notes, financial_validation = _validate_financial_constraints(df, preprocessing_config, ledger)
    preprocessing_log.extend(financial_validation_notes)
    validation_summary["checks"] += financial_validation["checks"]
    validation_summary["failed_rows"] += financial_validation["failed_rows"]

    before_step = df.copy()
    df, notes = _impute(df, schema_blueprint)
    preprocessing_log.extend(notes)
    preprocessing_log.extend(_log_null_diff(before_step, df, "Step 4"))
    if verbose:
        print(f"[Agent 3] Step 4 - Imputation done ({len(notes)} actions)")

    before_step = df.copy()
    df, notes = _encode_categorical_columns(df, schema_blueprint)
    preprocessing_log.extend(notes)
    preprocessing_log.extend(_log_null_diff(before_step, df, "Step 5"))
    if verbose:
        print(f"[Agent 3] Step 5 - Encoding done ({len(notes)} columns)")

    before_step = df.copy()
    df, notes = _extract_date_features(df, schema_blueprint)
    preprocessing_log.extend(notes)
    preprocessing_log.extend(_log_null_diff(before_step, df, "Step 8"))
    if verbose:
        print(f"[Agent 3] Step 8 - Date features extracted ({len(notes)} datetime columns)")

    raw_formula_relationships = _detect_raw_formula_relationships(df, schema_blueprint)
    if derivation_map or raw_formula_relationships or redundant_derived:
        metadata = schema_blueprint.setdefault("__metadata__", {})
        if isinstance(metadata, dict):
            if derivation_map:
                metadata["derived_metric_sources"] = derivation_map
            if redundant_derived:
                metadata["canonical_derived_metrics"] = redundant_derived
            if raw_formula_relationships:
                metadata["raw_formula_relationships"] = raw_formula_relationships

    data_quality = _compute_enhanced_quality_score(
        df_raw,
        df,
        validation_summary,
        preprocessing_config,
        data_quality_context,
    )
    data_quality["rule_manifest"] = rule_manifest()
    data_quality["derived_metric_reconciliation"] = derived_divergences

    preprocessing_log.append(
        f"Data quality score: {data_quality['overall_quality_score']}/100 "
        f"(raw_missing={data_quality['raw_missing_pct']}%, "
        f"remaining_nulls={data_quality['remaining_null_pct']}%, "
        f"imputation_burden={data_quality['imputation_burden_pct']}%, "
        f"validation_fail={data_quality['validation_fail_pct']}%, "
        f"duplicates={data_quality['duplicate_rate_pct']}%)"
    )
    if verbose:
        print(f"[Agent 3] Step 10 - Quality score: {data_quality['overall_quality_score']}/100")

    final_missing = int(df.isna().sum().sum())
    preprocessing_log.append(
        f"Final shape: {df.shape[0]} rows x {df.shape[1]} cols | Remaining NaNs: {final_missing}"
    )
    print(
        f"[Agent 3] Completed: rows={df_raw.shape[0]}->{df.shape[0]} "
        f"cols={df_raw.shape[1]}->{df.shape[1]} "
        f"quality={data_quality['overall_quality_score']}/100 "
        f"raw_missing={data_quality['raw_missing_pct']}% "
        f"remaining_nulls={data_quality['remaining_null_pct']}%"
    )
    print(
        f"[Agent 3] Cleaning summary: deduped={actual_duplicates}, "
        f"added_cols={df.shape[1] - df_raw.shape[1]}, "
        f"removed_rows={data_quality['rows_removed']}"
    )
    cleaned_csv_path, export_error = _export_cleaned_dataset(df[df_raw.columns], state.get("run_id"))
    if export_error:
        errors.append(f"Agent3: {export_error}")
        preprocessing_log.append(f"CSV export failed: {export_error}")
    else:
        preprocessing_log.append(f"Cleaned CSV exported to {cleaned_csv_path}")
        if verbose:
            print(f"[Agent 3] Cleaned CSV exported -> {cleaned_csv_path}")

    # Ensure ledger has one entry for each original column.
    for col in df_raw.columns:
        before_null_pct = round((df_raw[col].isna().sum() / max(len(df_raw), 1)) * 100, 2)
        after_null_pct = round((df[col].isna().sum() / max(len(df), 1)) * 100, 2) if col in df.columns else 100.0

        entry = ledger.columns.get(col, {})
        if "action" not in entry:
            if schema_blueprint.get(col, {}).get("semantic_tag") == "datetime":
                action = "date_parse"
            elif schema_blueprint.get(col, {}).get("intended_type") in ("string", "category"):
                action = "text_standardize"
            else:
                action = "coerce"

            notes = entry.get("notes", "")
            ledger.record_column_action(col, action, before_null_pct, after_null_pct, notes)
        else:
            entry["before_nulls_pct"] = before_null_pct
            entry["after_nulls_pct"] = after_null_pct

        if "parse_fail_pct" not in ledger.columns[col]:
            ledger.columns[col]["parse_fail_pct"] = 0.0
        if "range_fail_pct" not in ledger.columns[col]:
            ledger.columns[col]["range_fail_pct"] = 0.0

    row_accounting["final_rows"] = int(len(df))

    confidence = round(
        min(1.0, max(0.0, 0.5 * (data_quality.get("overall_quality_score", 0.0) / 100.0) + 0.5 * (len(df) / max(input_rows, 1)))),
        3,
    )
    state_with_reliability = update_reliability(
        state,
        "agent3",
        confidence,
        evidence=[
            f"quality_score={data_quality.get('overall_quality_score', 0.0)}",
            f"rows_after={len(df)}",
            f"rows_before={input_rows}",
        ],
        decision_readiness="ready" if confidence >= 0.8 else "needs_review",
    )

    return {
        **state_with_reliability,
        "cleaned_df": df,
        "cleaned_csv_path": cleaned_csv_path,
        "scaling_params": {},
        "preprocessing_log": preprocessing_log,
        "preprocessing_config": preprocessing_config,
        "preprocessing_profile": selected_profile,
        "dataset_domain": dataset_domain,
        "data_quality": data_quality,
        "schema_blueprint": schema_blueprint,
        "category_normalization": category_normalization,
        "column_ledger": {
            "columns": ledger.columns,
            "validation_failures": ledger.validation_failures,
            "row_accounting": row_accounting,
        },
        "rule_manifest": rule_manifest(),
        "errors": errors,
    }
