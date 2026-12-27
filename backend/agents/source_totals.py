"""Checks the final numbers against the uploaded file.

The file is read again as plain text and added up with its own arithmetic,
deliberately not reusing agents.money: a mistake there must not be able to
approve itself.
"""

import math
import re

import numpy as np
import pandas as pd

from agents.agent_1 import _load_dataframe
from agents.column_names import is_code_name, is_money_name
from agents.money import MISSING_TEXT
from agents.table_reader import read_csv_as_text

_NOT_CSV = re.compile(r"\.(xlsx|xlsm|xls|jsonl?|ndjson|parquet|pq)$", re.IGNORECASE)
_AMOUNT = re.compile(r"(?P<before>[^\d.,]*)(?P<digits>[\d.,]*\d[\d.,' ]*?)(?P<after>[^\d.,']*)")
_DIGIT_RUN = re.compile(r"\d[\d.,' ]*")
_WORD_FACTORS = {
    "": 1, "k": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9,
    "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "crore": 1e7, "crores": 1e7,
}
_CURRENCY_AFTER = re.compile(r"(rs|npr|inr|usd|eur|gbp|aud|cad|chf|sek|nok|dkk|pln|czk|aed|kr|zł)\.?", re.IGNORECASE)
_SCORE_CAP = {"mismatch": 49.0, "explained": 99.0, "not_checked": 99.0}


def _uses_decimal_comma(texts: list[str]) -> bool:
    votes = 0
    for text in texts:
        digits = _DIGIT_RUN.search(text)
        text = digits.group() if digits else ""
        marks = re.sub(r"[^.,]", "", text)
        if not marks:
            continue
        last = marks[-1]
        after_last = re.match(r"\d*", text[text.rfind(last) + 1:]).group()
        before = text[: text.rfind(last)]
        if len(set(marks)) == 2:
            decimal = last
        elif len(marks) > 1:
            decimal = "," if last == "." else "."
        elif len(after_last) != 3 or before in {"", "0"}:
            decimal = last
        else:
            continue
        votes += 1 if decimal == "," else -1
    return votes > 0


def _read_amount(text: str, decimal_comma: bool, two_sided: bool) -> float | None:
    text = text.replace("\u2212", "-").replace("\u00a0", " ").strip()
    if re.fullmatch(r"[+-]?\d+(\.\d+)?[eE][+-]?\d+", text):
        return float(text)
    text = re.sub(r"/-$", "", text)
    text = re.sub(r"(?<![^\W\d_])([^\W\d_]{1,4})\.(?=\s*[-\d])", r"\1 ", text)
    match = _AMOUNT.fullmatch(text)
    if not match:
        return None
    before, digits, after = (match[name].strip() for name in ("before", "digits", "after"))
    negative = before.count("-") + after.count("-") + (before.startswith("(") and after.endswith(")"))
    if negative > 1:
        return None

    word = _CURRENCY_AFTER.sub("", re.sub(r"[^\w.]|_", "", after)).strip(".").lower()
    if word in {"dr", "cr"}:
        if not two_sided:
            return None if word == "cr" else _digits_to_number(digits, decimal_comma)
        negative += word == "dr"
        word = ""
    if word not in _WORD_FACTORS or len(re.sub(r"[\W_]", "", before)) > 4:
        return None
    number = _digits_to_number(digits, decimal_comma)
    return None if number is None else number * _WORD_FACTORS[word] * (-1 if negative % 2 else 1)


def _digits_to_number(digits: str, decimal_comma: bool) -> float | None:
    digits = re.sub(r"(?<=\d)[ '](?=\d{3})", "", digits)
    marks = re.sub(r"\d", "", digits)
    # A value that proves its own style wins over the rest of the column.
    if len(set(marks)) == 2:
        decimal_comma = marks[-1] == ","
    elif len(marks) == 1 and not re.fullmatch(r"[1-9]\d{0,2}[.,]\d{3}", digits):
        decimal_comma = marks == ","
    elif len(marks) > 1:
        decimal_comma = marks[0] == "."
    if decimal_comma:
        digits = digits.translate(str.maketrans(",.", ".,"))
    if not re.fullmatch(r"(\d*|\d{1,3}(,\d{2,3})*,\d{3})(\.\d*)?", digits):
        return None
    return float(digits.replace(",", ""))


def read_amounts(cells: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Return (numbers, is_blank) for a column of cells as typed."""
    blank = cells.map(lambda c: pd.isna(c) or str(c).strip().lower() in MISSING_TEXT).astype(bool)
    typed = {str(c) for c in cells[~blank]}
    counts = cells[~blank].map(str).tolist()
    decimal_comma = _uses_decimal_comma(counts)
    two_sided = all(any(re.search(rf"[\d. ]{side}\.?$", t, re.IGNORECASE) for t in typed) for side in ("dr", "cr"))
    numbers = {t: _read_amount(t, decimal_comma, two_sided) for t in typed}

    def read(cell) -> float:
        if isinstance(cell, (int, float, np.number)) and not isinstance(cell, bool):
            return float(cell)
        value = numbers.get(str(cell))
        return np.nan if value is None else value

    return cells.where(~blank).map(read, na_action="ignore").astype("float64"), blank


def _load_source(state: dict) -> pd.DataFrame:
    path = str(state["csv_path"])
    if _NOT_CSV.search(path):
        return _load_dataframe(path, sheet_name=state.get("sheet_name"))
    return read_csv_as_text(path)


def _total(values: pd.Series) -> float:
    return round(math.fsum(values.dropna()), 6)


def _compare_column(name: str, source: pd.Series, final: pd.Series, removed: np.ndarray) -> dict:
    numbers, blank = read_amounts(source)
    kept, kept_blank = numbers[~removed].reset_index(drop=True), blank[~removed].reset_index(drop=True)
    final = final.reset_index(drop=True)
    is_number = pd.api.types.is_numeric_dtype(final)
    values = final.astype("float64") if is_number else pd.Series(np.nan, index=final.index)

    tolerance = 1e-9 * kept.abs().clip(lower=1)
    changed = int(((kept - values).abs() > tolerance).sum())
    lost = int((kept.notna() & values.isna()).sum())
    unreadable = int((kept.isna() & values.isna() & ~kept_blank).sum())
    unconfirmed = int((kept.isna() & values.notna()).sum())
    source_total, repeated, final_total = _total(numbers), _total(numbers[removed]), _total(values)
    # Amounts only the pipeline could read are listed separately, not as a gap.
    difference = round(final_total - _total(values[kept.isna()]) - (source_total - repeated), 6)

    if changed or lost:
        status = "mismatch"
    elif unreadable or unconfirmed or removed.any():
        status = "explained"
    else:
        status = "match"
    return {
        "column": name, "status": status, "source_total": source_total, "repeated_rows_total": repeated,
        "final_total": final_total, "difference": difference, "changed_cells": changed, "lost_cells": lost,
        "unreadable_cells": unreadable, "unconfirmed_cells": unconfirmed,
    }


def _is_percentage(cells: pd.Series, meta: dict) -> bool:
    return meta.get("semantic_tag") == "percentage" or bool(cells.astype(str).str.strip().str.endswith("%").any())


def compare_with_source(state: dict) -> dict:
    """Compare every number column in the final data with the uploaded file."""
    final = state.get("cleaned_df")
    try:
        source = _load_source(state)
    except Exception as error:  # any unreadable source means "not checked", never "fine"
        return {"status": "not_checked", "reason": f"could not re-read the file: {type(error).__name__}", "columns": []}
    if final is None:
        return {"status": "not_checked", "reason": "no final data", "columns": []}

    accounting = (state.get("column_ledger") or {}).get("row_accounting") or {}
    removed = np.zeros(len(source), dtype=bool)
    positions = [p for p in accounting.get("removed_source_rows", []) if 0 <= p < len(source)]
    removed[positions] = True
    result = {
        "source_rows": int(len(source)), "final_rows": int(len(final)), "repeated_rows": int(removed.sum()),
        "columns": [],
    }
    if len(source) - removed.sum() != len(final):
        return {**result, "status": "mismatch", "reason": "the number of rows does not match the file"}

    blueprint = state.get("schema_blueprint") or {}
    for name in source.columns:
        meta = blueprint.get(name) if isinstance(blueprint.get(name), dict) else {}
        if name not in final.columns or is_code_name(str(name)) or _is_percentage(source[name], meta):
            continue
        values = final[name]
        is_number = pd.api.types.is_numeric_dtype(values) and not pd.api.types.is_bool_dtype(values)
        if not is_number:
            numbers, blank = read_amounts(source[name])
            if not is_money_name(str(name)) or numbers.notna().sum() <= 0.5 * max((~blank).sum(), 1):
                continue
        result["columns"].append(_compare_column(str(name), source[name], values, removed))

    statuses = {item["status"] for item in result["columns"]}
    result["status"] = next((s for s in ("mismatch", "explained") if s in statuses), "match")
    if result["repeated_rows"] and result["status"] == "match":
        result["status"] = "explained"
    return result


def check_sales_total(state: dict) -> dict | None:
    """Add up the headline sales figure again from the uploaded file."""
    sales = (state.get("stats") or {}).get("sales")
    if not sales:
        return None
    try:
        source = _load_source(state)
        columns = pd.DataFrame({name: read_amounts(source[name])[0] for name in sales["source"]["columns"]})
        used = np.ones(len(source), dtype=bool)
        accounting = (state.get("column_ledger") or {}).get("row_accounting") or {}
        used[accounting.get("removed_source_rows", [])] = False
        if sales["source"]["once_per"]:
            used &= ~source[sales["source"]["once_per"]].duplicated().to_numpy()
    except Exception as error:  # an unreadable source means "not checked", never "fine"
        return {"status": "not_checked", "reason": type(error).__name__, "source_total": None, "final_total": sales["total"]}
    columns = columns[used]
    if sales["source"]["kind"] == "product":
        lines = [math.prod(row) for row in columns.itertuples(index=False) if not any(map(math.isnan, row))]
    else:
        lines = [value for value in columns.to_numpy().ravel() if not math.isnan(value)]
    total = round(math.fsum(lines), 2)
    same = math.isclose(total, sales["total"], rel_tol=1e-9, abs_tol=0.011)
    return {"status": "match" if same else "mismatch", "source_total": total, "final_total": sales["total"]}


def describe_sales_mismatch(result: dict) -> str:
    return (f"The report was stopped because Total sales came to {result['final_total']:,.2f}, "
            f"but the original file adds up to {result['source_total']:,.2f}.")


def describe_mismatch(result: dict) -> str:
    """One plain sentence for the person who uploaded the file."""
    wrong = [item for item in result["columns"] if item["status"] == "mismatch"]
    if not wrong:
        return f"The report was stopped because {result.get('reason', 'the totals differ')}."
    parts = [
        f"{item['column']} adds up to {item['source_total'] - item['repeated_rows_total']:,.2f} in the original file "
        f"but {item['final_total']:,.2f} after cleaning" for item in wrong[:3]
    ]
    return "The report was stopped because the numbers do not match: " + "; ".join(parts) + "."


def apply_totals_to_quality(data_quality: dict, result: dict) -> dict:
    """Cap the quality score whenever the totals are not a clean match."""
    score = (data_quality or {}).get("overall_quality_score")
    cap = _SCORE_CAP.get(result.get("status"))
    if cap is None or not isinstance(score, (int, float)):
        return data_quality
    return {**data_quality, "overall_quality_score": min(float(score), cap)}
