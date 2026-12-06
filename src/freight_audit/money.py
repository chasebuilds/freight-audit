"""Money as integer cents, rates as Decimal, one rounding rule (half up) everywhere."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

_MONEY = re.compile(r"-?\d{1,9}(\.\d{1,2})?")
_DECIMAL = re.compile(r"\d{1,9}(\.\d{1,6})?")
HUNDRED = Decimal(100)


class MoneyError(ValueError):
    """A money or rate value that cannot be read exactly."""


def parse_cents(text: str) -> int:
    """'1234.5' -> 123450. Up to two decimals, optional minus, no symbols or separators."""
    s = text.strip()
    if not _MONEY.fullmatch(s):
        raise MoneyError(f"not a money amount: {text!r}")
    return int(Decimal(s) * HUNDRED)


def parse_decimal(text: str) -> Decimal:
    """A non-negative decimal rate such as '45.10' or '72'."""
    s = text.strip()
    if not _DECIMAL.fullmatch(s):
        raise MoneyError(f"not a decimal: {text!r}")
    return Decimal(s)


def round_cents(cents: Decimal) -> int:
    """Round an exact Decimal amount of cents to a whole cent, half up (away from zero)."""
    return int(cents.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def dollars_to_cents(dollars: Decimal) -> int:
    return round_cents(dollars * HUNDRED)


def pct_of(cents: int, pct: Decimal) -> int:
    """pct percent of an amount, rounded to the cent."""
    return round_cents(Decimal(cents) * pct / HUNDRED)


def fmt(cents: int) -> str:
    """12345 -> '123.45', -5 -> '-0.05'. Plain, for CSV and JSON."""
    sign = "-" if cents < 0 else ""
    c = abs(cents)
    return f"{sign}{c // 100}.{c % 100:02d}"


def money(cents: int) -> str:
    """12345678 -> '$123,456.78'. For people."""
    sign = "-" if cents < 0 else ""
    c = abs(cents)
    return f"{sign}${c // 100:,}.{c % 100:02d}"


def pct(part: int, whole: int, places: int = 1) -> float:
    """part / whole as a percent, rounded half up; 0.0 when whole is 0."""
    if whole == 0:
        return 0.0
    q = (Decimal(part) * HUNDRED / Decimal(whole)).quantize(Decimal(1).scaleb(-places),
                                                             rounding=ROUND_HALF_UP)
    return float(q)
