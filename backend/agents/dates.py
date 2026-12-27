"""Reads a date column using one day/month order for the whole column."""

import re

import pandas as pd

from agents.money import MISSING_TEXT

_TWO_NUMBERS_THEN_YEAR = re.compile(r"^\s*(\d{1,2})([/.\-])(\d{1,2})\2(\d{4}|\d{2})(?!\d)")


def _gaps(numbers: pd.DataFrame, day: str, month: str) -> float:
    """Typical distance in days between neighbouring dates under one reading."""
    dates = pd.to_datetime({"year": numbers["year"], "month": numbers[month], "day": numbers[day]}, errors="coerce")
    distances = dates.drop_duplicates().sort_values().diff().dt.days
    return float(distances.median()) if distances.notna().any() else float("inf")


def _choose_order(numbers: pd.DataFrame) -> tuple[bool, bool]:
    """(day_first, sure) for a column of number/number/year dates."""
    day_first_votes = int((numbers["first"] > 12).sum())
    month_first_votes = int((numbers["second"] > 12).sum())
    if day_first_votes or month_first_votes:
        return day_first_votes >= month_first_votes, not (day_first_votes and month_first_votes)

    if (numbers["mark"] == ".").all():
        return True, True

    # No date settles it. A list dated the 1st of each month is a monthly
    # report; otherwise sales on neighbouring days are the likelier reading.
    first_fixed, second_fixed = (numbers["first"] == 1).all(), (numbers["second"] == 1).all()
    if first_fixed != second_fixed:
        return bool(first_fixed), False
    return _gaps(numbers, "first", "second") <= _gaps(numbers, "second", "first"), False


def read_dates(series: pd.Series) -> tuple[pd.Series, dict]:
    """Return (dates, reading); reading says which order was used and how sure we are."""
    reading = {"order": None, "sure": True, "example": None, "unreadable": 0}
    if pd.api.types.is_datetime64_any_dtype(series):
        return series, reading

    is_text = series.map(lambda value: isinstance(value, str))
    texts = pd.Series(series[is_text].unique(), dtype=object)
    parts = texts.str.extract(_TWO_NUMBERS_THEN_YEAR).set_axis(["first", "mark", "second", "year"], axis=1)
    numbered = parts["first"].notna()
    lookup = dict(zip(texts[~numbered], pd.to_datetime(texts[~numbered], format="mixed", errors="coerce")))

    if numbered.any():
        numbers = parts[numbered].astype({"first": int, "second": int, "year": int})
        numbers.loc[numbers["year"] < 100, "year"] += 2000
        day_first, sure = _choose_order(numbers)
        dates = pd.to_datetime(texts[numbered], format="mixed", dayfirst=day_first, errors="coerce")
        lookup.update(zip(texts[numbered], dates))
        either_way = texts[numbered][(numbers["first"] <= 12) & (numbers["second"] <= 12)
                                     & (numbers["first"] != numbers["second"])]
        example = either_way.iloc[0] if len(either_way) else None
        reading.update(order="day first" if day_first else "month first", sure=sure or example is None)
        if example is not None and pd.notna(lookup[example]):
            reading["example"] = (example, f"{lookup[example].day} {lookup[example]:%B %Y}")

    parsed = pd.to_datetime(series.where(~is_text), format="mixed", errors="coerce")
    parsed = parsed.where(~is_text, series.map(lambda value: lookup.get(value) if isinstance(value, str) else None))
    parsed = pd.to_datetime(parsed, errors="coerce")
    blank = series.isna() | series.map(lambda v: isinstance(v, str) and v.strip().lower() in MISSING_TEXT)
    reading["unreadable"] = int((parsed.isna() & ~blank).sum())
    return parsed, reading


def date_notes(schema_blueprint: dict) -> list[str]:
    """Plain sentences about dates we had to guess or could not read."""
    notes = []
    for column, meta in schema_blueprint.items():
        reading = meta.get("date_reading") if isinstance(meta, dict) else None
        if not reading:
            continue
        if not reading["sure"] and reading["example"]:
            text, meaning = reading["example"]
            notes.append(f"{column}: your file does not show whether the day or the month comes first. "
                         f"{text} was read as {meaning}. If that is wrong, the daily figures are wrong too.")
        if reading["unreadable"]:
            notes.append(f"{column}: {reading['unreadable']:,} {'date' if reading['unreadable'] == 1 else 'dates'} could not be read, "
                         "so those lines are missing from figures by day.")
    return notes
