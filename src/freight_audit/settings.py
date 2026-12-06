"""Audit settings: tolerances, the duplicate window and the as-of date."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from freight_audit.money import MoneyError, parse_cents, parse_decimal

SETTINGS_TOML = """\
# freight-audit settings. Every number here is an example: set them to your own audit policy.

# Dates after this day are in the future (FA015). Leave it out to skip that rule.
as_of = 2026-08-15

# Money differences at or below this amount are not findings (rounding on carrier systems).
tolerance = "0.50"

# Billed weight may exceed the shipment weight by this percent before FA007 fires.
weight_tolerance_pct = "2"

# Same BOL, carrier and total billed again within this many days is a duplicate (FA001).
# The same pro number billed twice is a duplicate at any distance.
duplicate_window_days = 60
"""


class SettingsError(ValueError):
    """A settings file that cannot be used as written."""


@dataclass(frozen=True)
class Settings:
    as_of: date | None = None
    tolerance: int = 50
    weight_tolerance_pct: Decimal = Decimal(2)
    duplicate_window_days: int = 60


def parse_settings(data: dict[str, Any], src: str = "settings") -> Settings:
    known = {"as_of", "tolerance", "weight_tolerance_pct", "duplicate_window_days"}
    extra = sorted(set(data) - known)
    if extra:
        raise SettingsError(f"{src}: unknown setting {extra[0]!r}")
    out = Settings()
    as_of = data.get("as_of", out.as_of)
    if as_of is not None and (not isinstance(as_of, date) or hasattr(as_of, "hour")):
        raise SettingsError(f"{src}: as_of must be a TOML date such as 2026-08-15")
    tol = data.get("tolerance", "0.50")
    wt = data.get("weight_tolerance_pct", "2")
    if not isinstance(tol, str) or not isinstance(wt, str):
        raise SettingsError(f"{src}: tolerance and weight_tolerance_pct are quoted decimals")
    try:
        tol_c = parse_cents(tol)
        wt_d = parse_decimal(wt)
    except MoneyError as e:
        raise SettingsError(f"{src}: {e}") from e
    if tol_c < 0:
        raise SettingsError(f"{src}: tolerance must not be negative")
    win = data.get("duplicate_window_days", out.duplicate_window_days)
    if not isinstance(win, int) or isinstance(win, bool) or win < 0:
        raise SettingsError(f"{src}: duplicate_window_days must be a whole number >= 0")
    return Settings(as_of, tol_c, wt_d, win)


def load_settings(path: str | Path | None) -> Settings:
    if path is None:
        return Settings()
    p = Path(path)
    try:
        return parse_settings(tomllib.loads(p.read_text(encoding="utf-8")), p.name)
    except tomllib.TOMLDecodeError as e:
        raise SettingsError(f"{p.name}: not valid TOML: {e}") from e
