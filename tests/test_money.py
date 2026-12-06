"""Money is exact: integer cents in, integer cents out, one rounding rule."""

from decimal import Decimal

import pytest

from freight_audit.money import (
    MoneyError,
    dollars_to_cents,
    fmt,
    money,
    parse_cents,
    parse_decimal,
    pct,
    pct_of,
    round_cents,
)


@pytest.mark.parametrize("text,cents", [
    ("0", 0), ("1", 100), ("1.5", 150), ("1.50", 150), ("0.01", 1), ("-0.01", -1),
    ("123.45", 12345), (" 7.10 ", 710), ("-45.00", -4500), ("999999999.99", 99999999999),
    ("10.1", 1010), ("0.10", 10), ("00.07", 7), ("-0", 0),
])
def test_parse_cents_valid(text, cents):
    assert parse_cents(text) == cents


@pytest.mark.parametrize("text", [
    "", " ", "1.234", "$1.00", "1,000.00", "1e3", "abc", "1.", ".5", "+1.00", "1 000",
    "NaN", "inf", "--1", "1.0.0",
])
def test_parse_cents_rejects(text):
    with pytest.raises(MoneyError):
        parse_cents(text)


def test_parse_cents_never_goes_through_float():
    assert parse_cents("0.29") == 29 and parse_cents("1.15") == 115 and parse_cents("4.35") == 435


@pytest.mark.parametrize("text,value", [
    ("45.10", Decimal("45.10")), ("72", Decimal(72)), ("0.000001", Decimal("0.000001")),
    ("3.912", Decimal("3.912")), ("0", Decimal(0)),
])
def test_parse_decimal_valid(text, value):
    assert parse_decimal(text) == value


@pytest.mark.parametrize("text", ["-1", "", "1.1234567", "1e2", "x", "1,5", " "])
def test_parse_decimal_rejects(text):
    with pytest.raises(MoneyError):
        parse_decimal(text)


@pytest.mark.parametrize("value,cents", [
    ("0.5", 1), ("1.5", 2), ("2.5", 3), ("-0.5", -1), ("-2.5", -3), ("0.4999", 0),
    ("10.5000", 11), ("99.49", 99), ("0", 0), ("-0.49", 0),
])
def test_round_cents_is_half_up(value, cents):
    assert round_cents(Decimal(value)) == cents


@pytest.mark.parametrize("dollars,cents", [
    ("12.345", 1235), ("12.344", 1234), ("0.005", 1), ("100", 10000),
])
def test_dollars_to_cents(dollars, cents):
    assert dollars_to_cents(Decimal(dollars)) == cents


@pytest.mark.parametrize("amount,rate,cents", [
    (10000, "20", 2000), (21600, "20.0", 4320), (333, "10", 33), (335, "10", 34),
    (0, "50", 0), (100, "0", 0), (12345, "1", 123), (12350, "1", 124),
])
def test_pct_of(amount, rate, cents):
    assert pct_of(amount, Decimal(rate)) == cents


@pytest.mark.parametrize("cents,text", [
    (0, "0.00"), (1, "0.01"), (-5, "-0.05"), (12345, "123.45"), (-12345, "-123.45"),
    (100, "1.00"), (123456789, "1234567.89"),
])
def test_fmt(cents, text):
    assert fmt(cents) == text


@pytest.mark.parametrize("cents,text", [
    (0, "$0.00"), (123456789, "$1,234,567.89"), (-150, "-$1.50"), (99, "$0.99"),
])
def test_money(cents, text):
    assert money(cents) == text


@pytest.mark.parametrize("part,whole,places,value", [
    (1, 3, 1, 33.3), (2, 3, 1, 66.7), (1, 8, 2, 12.5), (0, 5, 1, 0.0), (5, 0, 1, 0.0),
    (1, 200, 1, 0.5), (1, 2000, 2, 0.05),
])
def test_pct(part, whole, places, value):
    assert pct(part, whole, places) == value


def test_fmt_round_trips_parse():
    for c in (0, 1, -1, 99, 100, 12345, -98765, 10**9):
        assert parse_cents(fmt(c)) == c
