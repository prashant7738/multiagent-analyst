"""Reads amounts written as text ("Rs. 1,500/-", "(1.250,00)") into numbers.

Two rules matter more than coverage:
  * a column that is already numeric is never touched, and
  * text that is not clearly an amount becomes NaN so it can be reported,
    never a guessed number.

"1.234" is ambiguous (1.234 or 1234). The rest of the column decides which
style it uses; with no evidence, "." is a decimal point and "," groups
thousands.
"""

import re
import unicodedata
from numbers import Number

import numpy as np
import pandas as pd

MISSING_TEXT = frozenset({
    "", "-", "--", "—", "nan", "none", "null", "n/a", "na", "nil", "#n/a", "<na>",
    "unknown", "not available", "not applicable",
})

_CURRENCY_WORDS = (
    "usd|eur|gbp|inr|npr|pkr|bdt|lkr|aud|cad|nzd|sgd|hkd|jpy|cny|rmb|chf|sek|nok|dkk|pln|czk|huf|"
    "aed|sar|qar|kwd|bhd|omr|ils|try|zar|ngn|kes|ghs|ugx|tzs|egp|mad|brl|mxn|ars|clp|cop|pen|"
    "idr|myr|thb|php|vnd|krw|twd|rub|uah|yen|won|rs|nrs|inrs|us|ca|au|r|रु|रू"
)
_CURRENCY_PREFIX = re.compile(rf"^(?:{_CURRENCY_WORDS})\.?(?=[\s\d.,+\-])", re.IGNORECASE)
_CURRENCY_SUFFIX = re.compile(rf"(?<=[\s\d.,\-])(?:{_CURRENCY_WORDS})\.?$", re.IGNORECASE)
_DR_CR_SUFFIX = re.compile(r"(?<=[\s\d.])(dr|cr)\.?$", re.IGNORECASE)
_MULTIPLIER_SUFFIX = re.compile(r"(?<=[\s\d])(k|m|mn|million|b|bn|billion|lakhs?|lacs?|crores?)$", re.IGNORECASE)
_MULTIPLIERS = {
    "k": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9,
    "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "crore": 1e7, "crores": 1e7,
}
_PLAIN = re.compile(r"\d+|\d*\.\d+|\d+\.")
_SPACE_GROUPED = re.compile(r"\d{1,3}(?:[ ']\d{3})+(?=[.,]|$)")


def _is_missing(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in MISSING_TEXT
    return bool(pd.api.types.is_scalar(value) and pd.isna(value))


def _is_number(value) -> bool:
    return isinstance(value, Number) and not isinstance(value, (bool, np.bool_)) and not pd.isna(value)


def _split_amount(value) -> tuple[str, float, str] | None:
    """Return (digits and separators, sign * multiplier, "dr"/"cr"/""), or None if unreadable."""
    text = unicodedata.normalize("NFKC", str(value)).replace("\u2212", "-").replace("\u2019", "'").strip()
    factor = 1.0
    signs = 0

    bracketed = re.fullmatch(r"\((.+)\)", text)
    if bracketed:
        text, factor, signs = bracketed.group(1).strip(), -1.0, 1

    text = re.sub(r"/-$", "", text).strip()

    dr_cr = ""
    match = _DR_CR_SUFFIX.search(text)
    if match:
        dr_cr, text = match.group(1).lower(), text[: match.start()].strip()

    def take_leading_sign(current: str) -> str:
        nonlocal factor, signs
        if current[:1] in {"+", "-"}:
            signs += 1
            if current[0] == "-":
                factor = -factor
            return current[1:].strip()
        return current

    text = take_leading_sign(text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Sc").strip()
    text = _CURRENCY_PREFIX.sub("", text).strip()
    text = _CURRENCY_SUFFIX.sub("", text).strip()
    text = take_leading_sign(text)
    if text.endswith("-"):
        signs += 1
        factor, text = -factor, text[:-1].strip()
    if signs > 1:
        return None

    match = _MULTIPLIER_SUFFIX.search(text)
    if match:
        factor *= _MULTIPLIERS[match.group(1).lower()]
        text = text[: match.start()].strip()

    grouped = _SPACE_GROUPED.match(text)
    if grouped:
        text = re.sub(r"[ ']", "", grouped.group()) + text[grouped.end():]

    if not re.fullmatch(r"[\d.,]+", text) or not re.search(r"\d", text):
        return None
    return text, factor, dr_cr


def _decimal_separator(number: str) -> str | None:
    """The decimal mark this value proves, "" if it proves nothing, None if malformed."""
    dots, commas = number.count("."), number.count(",")
    if not dots and not commas:
        return ""
    if dots and commas:
        decimal = "." if number.rfind(".") > number.rfind(",") else ","
        return decimal if number.count(decimal) == 1 else None

    separator = "." if dots else ","
    if number.count(separator) > 1:
        return "," if separator == "." else "."

    whole, tail = number.split(separator)
    could_be_thousands = len(tail) == 3 and 1 <= len(whole) <= 3 and not whole.startswith("0")
    return "" if could_be_thousands else separator


def _to_number(number: str, column_decimal: str) -> float | None:
    decimal = _decimal_separator(number)
    if decimal is None:
        return None
    decimal = decimal or column_decimal
    thousands = "," if decimal == "." else "."
    whole = number.split(decimal)[0]
    # Western groups are 3 digits, South Asian ones are 2 with a final 3.
    if thousands in whole and not re.fullmatch(r"\d{1,3}(?:.\d{2,3})*.\d{3}", whole):
        return None
    plain = number.replace(thousands, "").replace(decimal, ".")
    return float(plain) if _PLAIN.fullmatch(plain) else None


def parse_money(series: pd.Series) -> pd.Series:
    """Convert a column of amounts to float; unreadable text becomes NaN."""
    if pd.api.types.is_numeric_dtype(series):
        return series.astype("float64")

    already_numbers = series.map(_is_number).astype(bool)
    text = series.where(series.map(lambda v: isinstance(v, str)).astype(bool))

    parts = {value: _split_amount(value) for value in text.dropna().unique() if not _is_missing(value)}

    counts = text.value_counts()
    votes = {".": 0, ",": 0}
    for value, split in parts.items():
        decimal = _decimal_separator(split[0]) if split else None
        if decimal:
            votes[decimal] += int(counts[value])
    column_decimal = "," if votes[","] > votes["."] else "."

    column_has_dr = any(split and split[2] == "dr" for split in parts.values())
    column_has_cr = any(split and split[2] == "cr" for split in parts.values())

    numbers = {}
    for value, split in parts.items():
        if split is None:
            continue
        digits, factor, dr_cr = split
        # "1.2 Cr" is a credit in a ledger and 12 million in an Indian summary.
        if dr_cr == "cr" and not column_has_dr:
            continue
        number = _to_number(digits, column_decimal)
        if number is None:
            continue
        if dr_cr == "dr" and column_has_cr:
            factor = -factor
        numbers[value] = number * factor

    parsed = text.map(numbers).astype("float64")
    parsed[already_numbers] = series[already_numbers].astype("float64")
    return parsed


def numeric_text_pct(series: pd.Series) -> float:
    """Share of the non-blank text in a column that reads as an amount (0-100)."""
    present = series[~series.map(_is_missing).astype(bool)]
    if present.empty:
        return 0.0
    return float(parse_money(present).notna().mean() * 100)
