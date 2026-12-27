"""Money text must be read exactly as the shop wrote it, or reported as unreadable."""

import math

import pandas as pd
import pytest

from agents.money import numeric_text_pct, parse_money


def _parse(*values):
    return parse_money(pd.Series(list(values), dtype="object")).tolist()


def test_numeric_columns_pass_through_unchanged():
    values = [1.234, -0.125, 2.5, 1000.001]
    assert parse_money(pd.Series(values)).tolist() == values


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1,234.56", 1234.56),
        ("1.234,56", 1234.56),
        ("12,50", 12.5),
        ("0.125", 0.125),
        ("0,125", 0.125),
        ("1234.567", 1234.567),
        ("1,234,567", 1234567.0),
        ("1.234.567", 1234567.0),
        ("₹1,00,000", 100000.0),
        ("1 234,50", 1234.5),
        ("1\u00a0234.50", 1234.5),
        ("1'234.50", 1234.5),
        ("(500.00)", -500.0),
        ("($1,250.00)", -1250.0),
        ("500-", -500.0),
        ("-$45.10", -45.1),
        ("$-45.10", -45.1),
        ("\u221245", -45.0),
        ("NPR 500", 500.0),
        ("CHF 12.50", 12.5),
        ("12.50 EUR", 12.5),
        ("Rs. 1,500", 1500.0),
        ("Rs.500/-", 500.0),
        ("रू 250", 250.0),
        ("1.2M", 1_200_000.0),
        ("15k", 15_000.0),
        ("2.5 lakh", 250_000.0),
    ],
)
def test_reads_common_ways_of_writing_an_amount(text, expected):
    assert _parse(text) == [pytest.approx(expected)]


@pytest.mark.parametrize("text", ["abc", "12-05-2024", "10%", "INV-500", "1,23,4.5.6", "+977 9841234567", "--5"])
def test_text_that_is_not_an_amount_is_unreadable_not_guessed(text):
    assert math.isnan(_parse(text)[0])


def test_ambiguous_dot_is_decimal_when_the_column_uses_decimal_dots():
    assert _parse("1.234", "2.5", "10.75") == [1.234, 2.5, 10.75]


def test_ambiguous_dot_is_thousands_when_the_column_uses_decimal_commas():
    assert _parse("1.234", "2,50", "10,75") == [1234.0, 2.5, 10.75]


def test_ambiguous_comma_is_decimal_when_the_column_uses_decimal_commas():
    assert _parse("1,234", "2,5", "10,75") == [1.234, 2.5, 10.75]


def test_ambiguous_values_alone_use_dot_decimal_and_comma_thousands():
    assert _parse("1.234") == [1.234]
    assert _parse("1,234") == [1234.0]


def test_dr_and_cr_set_the_sign_only_when_a_column_uses_both():
    assert _parse("500 CR", "200 Dr") == [500.0, -200.0]
    assert _parse("200 Dr", "300 Dr") == [200.0, 300.0]


def test_missing_values_stay_missing():
    assert all(math.isnan(v) for v in _parse(None, "", "-", "N/A"))


def test_numeric_text_pct_ignores_blanks_and_placeholders():
    assert numeric_text_pct(pd.Series(["1,234.50", "NPR 500", None, "-", "(20)"])) == 100.0
    assert numeric_text_pct(pd.Series(["2024-01-05", "Tea", "5"])) == pytest.approx(100 / 3)


def test_cr_without_any_dr_is_unreadable_because_it_can_mean_crore():
    assert math.isnan(_parse("1.2 Cr")[0])


def test_real_numbers_inside_a_text_column_are_kept_exactly():
    assert _parse(1.234, "2,50", 0.00001, 7) == [1.234, 2.5, 0.00001, 7.0]


def test_nested_values_and_booleans_are_unreadable():
    assert all(math.isnan(v) for v in _parse({"a": 1}, [1], True))
