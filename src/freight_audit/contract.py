"""Carrier contracts from TOML: lane rates, minimums, discount, fuel tables, accessorials, terms.

Decimals are written as strings ("45.10") so nothing passes through a float.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from freight_audit.model import FREIGHT_CLASSES, MODES
from freight_audit.money import MoneyError, parse_cents, parse_decimal


class ContractError(ValueError):
    """A contract file that cannot be used as written."""


@dataclass(frozen=True)
class FuelTable:
    effective: date
    basis: str  # "percent" of linehaul, or "per_mile"
    steps: tuple[tuple[Decimal, Decimal], ...]  # (diesel at least, surcharge), ascending

    def value_for(self, price: Decimal) -> Decimal:
        """The surcharge of the highest step at or below the price; 0 below the first step."""
        out = Decimal(0)
        for at_least, value in self.steps:
            if price >= at_least:
                out = value
        return out


@dataclass(frozen=True)
class AccessorialTerm:
    code: str
    description: str
    price: int
    requires_request: bool


@dataclass(frozen=True)
class LtlLane:
    rates: dict[str, tuple[Decimal, ...]]  # class -> rate per cwt at each weight break


@dataclass(frozen=True)
class FtlLane:
    miles: int
    per_mile: Decimal | None
    flat: int | None


@dataclass(frozen=True)
class ZoneRate:
    per_piece: Decimal
    per_lb: Decimal


@dataclass(frozen=True)
class Contract:
    carrier: str
    mode: str
    effective: date
    source: str
    discount_pct: Decimal
    minimum: int
    net_days: int
    early_pay_pct: Decimal
    early_pay_days: int
    invoice_window_days: int
    fuel: tuple[FuelTable, ...]
    accessorials: dict[str, AccessorialTerm]
    breaks: tuple[int, ...] = ()
    ltl_lanes: dict[tuple[str, str], LtlLane] = field(default_factory=dict)
    ftl_lanes: dict[tuple[str, str], FtlLane] = field(default_factory=dict)
    parcel_zones: dict[tuple[str, str], str] = field(default_factory=dict)
    zone_rates: dict[str, ZoneRate] = field(default_factory=dict)

    def fuel_table(self, ship: date) -> FuelTable | None:
        """The table in effect on the ship date: the latest effective on or before it."""
        cur = None
        for t in self.fuel:
            if t.effective <= ship:
                cur = t
        return cur

    def has_lane(self, origin: str, dest: str) -> bool:
        key = (origin, dest)
        return key in self.ltl_lanes or key in self.ftl_lanes or key in self.parcel_zones


def _where(src: str, key: str) -> str:
    return f"{src}: {key}"


def _req(d: dict[str, Any], key: str, src: str, ctx: str = "") -> Any:
    if key not in d:
        raise ContractError(_where(src, f"missing {ctx}{key}"))
    return d[key]


def _dec(v: Any, src: str, key: str) -> Decimal:
    if isinstance(v, float):
        raise ContractError(_where(src, f"{key} must be a quoted decimal string, not a float"))
    if isinstance(v, int) and not isinstance(v, bool):
        v = str(v)
    if not isinstance(v, str):
        raise ContractError(_where(src, f"{key} must be a decimal string"))
    try:
        return parse_decimal(v)
    except MoneyError as e:
        raise ContractError(_where(src, f"{key}: {e}")) from e


def _cents(v: Any, src: str, key: str) -> int:
    if not isinstance(v, str):
        raise ContractError(_where(src, f"{key} must be a quoted amount such as \"95.00\""))
    try:
        c = parse_cents(v)
    except MoneyError as e:
        raise ContractError(_where(src, f"{key}: {e}")) from e
    if c < 0:
        raise ContractError(_where(src, f"{key} must not be negative"))
    return c


def _int(v: Any, src: str, key: str, low: int = 0) -> int:
    if not isinstance(v, int) or isinstance(v, bool) or v < low:
        raise ContractError(_where(src, f"{key} must be a whole number >= {low}"))
    return v


def _date(v: Any, src: str, key: str) -> date:
    if isinstance(v, date) and not hasattr(v, "hour"):
        return v
    raise ContractError(_where(src, f"{key} must be a TOML date such as 2026-01-01"))


def _zip3(v: Any, src: str, key: str) -> str:
    if not (isinstance(v, str) and len(v) == 3 and v.isdigit()):
        raise ContractError(_where(src, f"{key} must be a 3-digit zip prefix string"))
    return v


def _pct(v: Any, src: str, key: str) -> Decimal:
    d = _dec(v, src, key)
    if d >= 100:
        raise ContractError(_where(src, f"{key} must be below 100"))
    return d


def _fuel(raw: Any, src: str, mode: str) -> tuple[FuelTable, ...]:
    if not isinstance(raw, list) or not raw:
        raise ContractError(_where(src, "needs at least one [[fuel]] table"))
    tables = []
    want = "per_mile" if mode == "FTL" else "percent"
    for i, t in enumerate(raw):
        ctx = f"fuel[{i}]."
        basis = _req(t, "basis", src, ctx)
        if basis != want:
            raise ContractError(_where(src, f"{ctx}basis must be {want!r} for {mode}"))
        steps = []
        for j, s in enumerate(_req(t, "steps", src, ctx)):
            k = f"{ctx}steps[{j}]"
            if not isinstance(s, dict):
                raise ContractError(_where(src, f"{k} must be {{ at_least, surcharge }}"))
            steps.append((_dec(_req(s, "at_least", src, k + "."), src, k + ".at_least"),
                          _dec(_req(s, "surcharge", src, k + "."), src, k + ".surcharge")))
        if not steps:
            raise ContractError(_where(src, f"{ctx}steps is empty"))
        if [a for a, _ in steps] != sorted({a for a, _ in steps}):
            raise ContractError(_where(src, f"{ctx}steps must rise strictly by at_least"))
        tables.append(FuelTable(_date(_req(t, "effective", src, ctx), src, ctx + "effective"),
                                basis, tuple(steps)))
    tables.sort(key=lambda t: t.effective)
    if len({t.effective for t in tables}) != len(tables):
        raise ContractError(_where(src, "two fuel tables share an effective date"))
    return tuple(tables)


def _accessorials(raw: Any, src: str) -> dict[str, AccessorialTerm]:
    out = {}
    for code, a in (raw or {}).items():
        k = f"accessorials.{code}"
        if not isinstance(a, dict):
            raise ContractError(_where(src, f"{k} must be a table"))
        out[code] = AccessorialTerm(code, str(a.get("description", "")),
                                    _cents(_req(a, "price", src, k + "."), src, k + ".price"),
                                    bool(a.get("requires_request", True)))
    return out


def parse_contract(data: dict[str, Any], src: str) -> Contract:
    mode = _req(data, "mode", src)
    if mode not in MODES:
        raise ContractError(_where(src, f"mode must be one of {', '.join(MODES)}"))
    carrier = _req(data, "carrier", src)
    if not isinstance(carrier, str) or not carrier.strip():
        raise ContractError(_where(src, "carrier must be a name"))
    terms = _req(data, "terms", src)
    rates = _req(data, mode.lower(), src)
    common = {
        "carrier": carrier, "mode": mode, "source": src,
        "effective": _date(_req(data, "effective", src), src, "effective"),
        "discount_pct": _pct(rates.get("discount_pct", "0"), src, f"{mode.lower()}.discount_pct"),
        "minimum": _cents(_req(rates, "minimum", src, f"{mode.lower()}."), src,
                          f"{mode.lower()}.minimum"),
        "net_days": _int(_req(terms, "net_days", src, "terms."), src, "terms.net_days", 1),
        "early_pay_pct": _pct(terms.get("early_pay_pct", "0"), src, "terms.early_pay_pct"),
        "early_pay_days": _int(terms.get("early_pay_days", 0), src, "terms.early_pay_days"),
        "invoice_window_days": _int(_req(terms, "invoice_window_days", src, "terms."), src,
                                    "terms.invoice_window_days", 1),
        "fuel": _fuel(data.get("fuel"), src, mode),
        "accessorials": _accessorials(data.get("accessorials"), src),
    }
    lanes = _req(rates, "lanes", src, f"{mode.lower()}.")
    if not isinstance(lanes, list) or not lanes:
        raise ContractError(_where(src, f"{mode.lower()}.lanes needs at least one lane"))
    seen: set[tuple[str, str]] = set()
    keys = []
    for i, ln in enumerate(lanes):
        k = f"{mode.lower()}.lanes[{i}]"
        key = (_zip3(_req(ln, "origin", src, k + "."), src, k + ".origin"),
               _zip3(_req(ln, "dest", src, k + "."), src, k + ".dest"))
        if key in seen:
            raise ContractError(_where(src, f"{k} repeats lane {key[0]}-{key[1]}"))
        seen.add(key)
        keys.append((key, ln, k))
    if mode == "LTL":
        breaks = _req(rates, "breaks", src, "ltl.")
        if (not isinstance(breaks, list) or not breaks or breaks[0] != 0
                or any(not isinstance(b, int) or isinstance(b, bool) for b in breaks)
                or breaks != sorted(set(breaks))):
            raise ContractError(_where(src, "ltl.breaks must rise strictly from 0 in pounds"))
        ltl = {}
        for key, ln, k in keys:
            table = {}
            for cls, row in _req(ln, "rates", src, k + ".").items():
                if cls not in FREIGHT_CLASSES:
                    raise ContractError(_where(src, f"{k}.rates: {cls!r} is not a freight class"))
                if not isinstance(row, list) or len(row) != len(breaks):
                    raise ContractError(_where(src, f"{k}.rates.{cls} needs one rate per break"))
                table[cls] = tuple(_dec(r, src, f"{k}.rates.{cls}") for r in row)
            ltl[key] = LtlLane(table)
        return Contract(**common, breaks=tuple(breaks), ltl_lanes=ltl)
    if mode == "FTL":
        ftl = {}
        for key, ln, k in keys:
            pm = ln.get("per_mile")
            flat = ln.get("flat")
            if (pm is None) == (flat is None):
                raise ContractError(_where(src, f"{k} needs exactly one of per_mile or flat"))
            ftl[key] = FtlLane(_int(_req(ln, "miles", src, k + "."), src, k + ".miles", 1),
                               None if pm is None else _dec(pm, src, k + ".per_mile"),
                               None if flat is None else _cents(flat, src, k + ".flat"))
        return Contract(**common, ftl_lanes=ftl)
    zones = {key: str(_req(ln, "zone", src, k + ".")) for key, ln, k in keys}
    zr = {}
    for z, r in _req(rates, "zones", src, "parcel.").items():
        zr[str(z)] = ZoneRate(_dec(_req(r, "per_piece", src, f"parcel.zones.{z}."), src,
                                   f"parcel.zones.{z}.per_piece"),
                              _dec(_req(r, "per_lb", src, f"parcel.zones.{z}."), src,
                                   f"parcel.zones.{z}.per_lb"))
    for key, z in zones.items():
        if z not in zr:
            raise ContractError(_where(src, f"lane {key[0]}-{key[1]} uses zone {z} with no rate"))
    return Contract(**common, parcel_zones=zones, zone_rates=zr)


def load_contract(path: str | Path) -> Contract:
    p = Path(path)
    try:
        data = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ContractError(f"{p.name}: not valid TOML: {e}") from e
    return parse_contract(data, p.name)


def load_contracts(folder: str | Path) -> dict[str, Contract]:
    """Every *.toml in the folder, keyed by carrier name; one contract per carrier."""
    out: dict[str, Contract] = {}
    files = sorted(Path(folder).glob("*.toml"))
    if not files:
        raise ContractError(f"no contract files (*.toml) in {Path(folder).name}")
    for f in files:
        c = load_contract(f)
        if c.carrier in out:
            raise ContractError(f"{f.name}: second contract for {c.carrier!r} "
                                f"(first is {out[c.carrier].source})")
        out[c.carrier] = c
    return out
