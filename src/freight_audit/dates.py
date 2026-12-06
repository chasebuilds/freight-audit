"""Strict ISO dates and the calendar keys the audit groups by."""

from __future__ import annotations

import re
from datetime import date, timedelta

_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")


class ParseError(ValueError):
    """A date that is not YYYY-MM-DD or is not a real day."""


def parse_date(text: str) -> date:
    s = text.strip()
    if not _ISO.fullmatch(s):
        raise ParseError(f"not a YYYY-MM-DD date: {text!r}")
    try:
        return date.fromisoformat(s)
    except ValueError as e:
        raise ParseError(f"not a real day: {text!r}") from e


def parse_optional_date(text: str) -> date | None:
    return parse_date(text) if text.strip() else None


def week_start(d: date) -> date:
    """The Monday on or before d; the diesel index is keyed by it."""
    return d - timedelta(days=d.weekday())


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"
