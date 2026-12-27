"""Finds which columns hold amounts, categories, dates and other named fields."""
import re

import pandas as pd

# ── filter out internal validation columns ──
_VALIDATION_SUFFIXES = ("_parse_failed", "_range_failed")
_BACKUP_SUFFIXES = ("_raw", "_scaled", "_was_clipped")



def _numeric_cols(df, schema_blueprint):
    """Return numeric columns, excluding validation suffixes and identifiers/datetimes."""
    cols = []
    for col in df.columns:
        if col.endswith(_VALIDATION_SUFFIXES):
            continue
        if col.endswith(_BACKUP_SUFFIXES):
            continue
        meta = schema_blueprint.get(col, {})
        if meta.get("analysis_allowed") is False:
            continue
        if meta.get("is_identifier"):
            continue
        if meta.get("semantic_tag") in ("datetime", "identifier"):
            continue
        if pd.api.types.is_bool_dtype(df[col]):
            continue
        if pd.api.types.is_numeric_dtype(df[col]):
            cols.append(col)
    return cols

# Date-derived column suffixes that are mechanically correlated and add noise to
# correlation heatmaps and regression trend outputs.
_DATE_DERIVED_SUFFIXES = (
    "_year", "_month", "_quarter", "_day",
    "_day_of_week", "_is_weekend", "_week_of_year",
)

def _is_date_derived(col: str) -> bool:
    return any(col.endswith(s) for s in _DATE_DERIVED_SUFFIXES)


def _has_meaningful_variation(values, min_cv: float = 0.03) -> bool:
    """Guard against drawing a time-series chart for data that is essentially flat.
    A flat line/bar chart with no real movement isn't a meaningful insight - it's
    just noise. Uses coefficient of variation (std / mean) as a cheap, scale-free
    signal-strength check."""
    s = pd.Series(values).dropna()
    if len(s) < 2:
        return False
    mean = s.mean()
    if mean == 0:
        return bool(s.std() > 0)
    return bool((s.std() / abs(mean)) >= min_cv)


def _categorical_cols(df, schema_blueprint):
    """Return categorical columns, excluding validation suffixes and identifiers/datetimes."""
    cols = []
    for col in df.columns:
        if col.endswith(_VALIDATION_SUFFIXES):
            continue
        meta = schema_blueprint.get(col, {})
        if meta.get("analysis_allowed") is False:
            continue
        if meta.get("is_identifier"):
            continue
        if meta.get("semantic_tag") in ("datetime", "identifier"):
            continue
        # pandas 3.x reports text-column dtype as literally "str" (not "object"/
        # "string") via str(dtype) - without checking for it here, every
        # "geographic"-tagged column (e.g. Region) on pandas 3.x silently fell out
        # of both the dtype check AND the semantic_tag check below (which only
        # matched "categorical_label"), excluding it from every ranking/insight
        # function downstream (docs/known_issues.md #3).
        is_string_col = (
            df[col].dtype == object
            or str(df[col].dtype) in ("string", "str")
            or (hasattr(df[col].dtype, "name") and df[col].dtype.name in ("string", "str"))
        )
        if is_string_col or meta.get("semantic_tag") in ("categorical_label", "geographic"):
            cols.append(col)
    return cols


def _find_col(df, keywords, schema_blueprint):
    """Find a column containing any keyword; restrict to valid numeric columns."""
    numeric_cols = _numeric_cols(df, schema_blueprint)
    for col in numeric_cols:
        for kw in keywords:
            if re.search(rf'\b{re.escape(kw)}\b', col.lower()):
                return col
    return None

def _find_revenue_col(df, schema_blueprint):
    """Locate the primary revenue/sales metric column.

    Preference order:
    1. A column Agent 2 explicitly tagged financial_role="revenue" - this
       avoids conflating a customer/personal attribute (like "Income") with
       company revenue, which naive keyword matching cannot distinguish.
    2. A derived total-spend proxy (sum of per-category spend columns, e.g.
       MntWines/MntFruits) computed by Agent 3 when the dataset has no real
       revenue column at all.
    3. Whole-word keyword match on common revenue/sales column names.
       "income" is intentionally NOT included here - see agent_2.py's
       financial_role tagging for why customer income != company revenue.
    Candidates with no real variation (e.g. a constant placeholder column)
    are skipped in favor of the next tier - a flat "revenue" column is not
    a usable business metric even if the name/tag matches.
    """
    numeric_cols = _numeric_cols(df, schema_blueprint)

    sales_column = (schema_blueprint.get("__metadata__") or {}).get("sales_amount_column")
    if sales_column in numeric_cols and _has_meaningful_variation(df[sales_column]):
        return sales_column

    for col in numeric_cols:
        if (
            schema_blueprint.get(col, {}).get("financial_role") == "revenue"
            and _has_meaningful_variation(df[col])
        ):
            return col

    if "derived_total_spend" in numeric_cols and _has_meaningful_variation(df["derived_total_spend"]):
        return "derived_total_spend"

    keywords = ["total_sales", "revenue", "net_sales", "total_amount", "sales"]
    keyword_col = _find_col(df, keywords, schema_blueprint)
    if keyword_col and _has_meaningful_variation(df[keyword_col]):
        return keyword_col
    return None


def _revenue_label(rev_col):
    """Human-friendly label for whatever metric _find_revenue_col resolved to.

    Chart titles/axes must describe what the column actually is (e.g.
    "Total Spend" or "Income") rather than always saying "Revenue" - that
    mismatch is what caused honest column titles to sit under dishonest
    "Revenue ..." captions/narrative.
    """
    if not rev_col:
        return rev_col
    label = rev_col[len("derived_"):] if rev_col.startswith("derived_") else rev_col
    return label.replace("_", " ").strip().title()


def _slug(label):
    """Filesystem/caption-safe slug so saved chart filenames match their titles."""
    slug = re.sub(r"[^a-z0-9]+", "_", str(label).lower()).strip("_")
    return slug or "value"


def _datetime_cols(df, schema_blueprint):
    cols = []
    for col, meta in schema_blueprint.items():
        if col not in df.columns:
            continue
        if meta.get("semantic_tag") == "datetime" or meta.get("intended_type") == "datetime":
            cols.append(col)
    return cols


# Generic name-based column finders (not hardcoded exact column names) so
# these analyses work on any dataset shaped like this one, not just the
# specific fixture that motivated them. Word-boundary matching alone
# (`_find_col`'s `\b{kw}\b` regex) doesn't work for underscore-joined column
# names like "Discount_Percentage" - regex `\b` treats "_" as a word
# character, so there's no boundary between "discount" and "_". These finders
# tokenize on any non-alphanumeric separator instead.

def _tokenize_col_name(col):
    return re.findall(r"[a-z0-9]+", col.lower())


def _find_numeric_col_by_phrases(df, schema_blueprint, phrases):
    """First phrase (list of tokens) with a numeric column containing all its
    tokens wins; phrases are tried in priority order."""
    numeric_cols = _numeric_cols(df, schema_blueprint)
    for phrase in phrases:
        phrase_tokens = phrase.split()
        for col in numeric_cols:
            tokens = _tokenize_col_name(col)
            if all(t in tokens for t in phrase_tokens):
                return col
    return None


def _find_categorical_col_by_phrases(df, schema_blueprint, phrases):
    """Exact (case-insensitive) column name match first - disambiguates e.g.
    "Region" from "Customer_Region" - then a whole-token phrase match."""
    cat_cols = _categorical_cols(df, schema_blueprint)
    exact = {c.lower(): c for c in cat_cols}
    for phrase in phrases:
        if phrase.lower() in exact:
            return exact[phrase.lower()]
    for phrase in phrases:
        phrase_tokens = phrase.split()
        for col in cat_cols:
            tokens = _tokenize_col_name(col)
            if all(t in tokens for t in phrase_tokens):
                return col
    return None


def _find_boolean_col_by_phrases(df, phrases):
    for phrase in phrases:
        phrase_tokens = phrase.split()
        for col in df.columns:
            if not pd.api.types.is_bool_dtype(df[col]):
                continue
            tokens = _tokenize_col_name(col)
            if all(t in tokens for t in phrase_tokens):
                return col
    return None
