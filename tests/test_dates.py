"""Dates are strict ISO, and the index week is the Monday on or before the ship date."""

from datetime import date

import pytest

from freight_audit.dates import ParseError, month_key, parse_date, parse_optional_date, week_start


@pytest.mark.parametrize("text,day", [
    ("2026-01-05", date(2026, 1, 5)), (" 2026-12-31 ", date(2026, 12, 31)),
    ("2024-02-29", date(2024, 2, 29)),
])
def test_parse_date_valid(text, day):
    assert parse_date(text) == day


@pytest.mark.parametrize("text", [
    "", "2026-1-5", "01/05/2026", "2026-02-30", "2025-02-29", "2026-13-01", "20260105",
    "2026-01-05T00:00", "yesterday",
])
def test_parse_date_rejects(text):
    with pytest.raises(ParseError):
        parse_date(text)


def test_optional_date_blank_is_none():
    assert parse_optional_date("  ") is None
    assert parse_optional_date("2026-03-01") == date(2026, 3, 1)


@pytest.mark.parametrize("offset", range(7))
def test_week_start_is_the_monday_on_or_before(offset):
    d = date(2026, 4, 6 + offset)
    assert week_start(d) == date(2026, 4, 6)


def test_week_start_crosses_a_year():
    assert week_start(date(2026, 1, 1)) == date(2025, 12, 29)


@pytest.mark.parametrize("day,key", [
    (date(2026, 1, 31), "2026-01"), (date(2026, 12, 1), "2026-12"), (date(999, 5, 5), "0999-05"),
])
def test_month_key(day, key):
    assert month_key(day) == key
