"""Read an audit folder: three CSV files, the diesel index, contracts and settings.

A row that cannot be read stops the run with its file and line number; the audit does not
guess at a value.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from freight_audit.contract import Contract, load_contracts
from freight_audit.dates import ParseError, parse_date, parse_optional_date
from freight_audit.model import (
    ACCESSORIAL_COLUMNS,
    FREIGHT_CLASSES,
    INDEX_COLUMNS,
    INVOICE_COLUMNS,
    MODES,
    SHIPMENT_COLUMNS,
    Accessorial,
    Invoice,
    Shipment,
)
from freight_audit.money import MoneyError, parse_cents, parse_decimal
from freight_audit.settings import Settings, load_settings

FILES = ("invoices.csv", "accessorials.csv", "shipments.csv", "diesel_index.csv")
_ZIP3 = re.compile(r"\d{3}")
_CODE = re.compile(r"[A-Z0-9]{2,8}")


class InputError(ValueError):
    """An input row or file that cannot be read."""


@dataclass(frozen=True)
class Dataset:
    invoices: tuple[Invoice, ...]
    shipments: dict[str, Shipment]
    index: dict[date, Decimal]
    contracts: dict[str, Contract]
    settings: Settings


def _check_header(name: str, header: list[str] | None, want: tuple[str, ...]) -> None:
    if header is None:
        raise InputError(f"{name}: empty file")
    missing = [c for c in want if c not in header]
    if missing:
        raise InputError(f"{name}: missing column {missing[0]!r}")


def _rows(name: str, rows: Iterable[dict[str, str]]) -> Iterable[tuple[int, dict[str, str]]]:
    for i, r in enumerate(rows, start=2):
        if None in r:
            raise InputError(f"{name}:{i}: more fields than columns")
        yield i, {k: (v or "") for k, v in r.items()}


def _field(name: str, line: int, col: str, fn, raw: str):  # type: ignore[no-untyped-def]
    try:
        return fn(raw)
    except (ParseError, MoneyError, ValueError) as e:
        raise InputError(f"{name}:{line}: {col}: {e}") from e


def _whole(text: str, low: int = 1) -> int:
    s = text.strip()
    if not s.isdigit() or int(s) < low:
        raise ValueError(f"not a whole number >= {low}: {text!r}")
    return int(s)


def _zip3(text: str) -> str:
    if not _ZIP3.fullmatch(text):
        raise ValueError(f"not a 3-digit zip prefix: {text!r}")
    return text


def _cls(text: str) -> str:
    if text and text not in FREIGHT_CLASSES:
        raise ValueError(f"not a freight class: {text!r}")
    return text


def _text(text: str) -> str:
    s = text.strip()
    if not s:
        raise ValueError("blank")
    return s


def parse_invoices(rows: Iterable[dict[str, str]], contracts: dict[str, Contract],
                   name: str = "invoices.csv") -> list[Invoice]:
    out: list[Invoice] = []
    seen: dict[str, int] = {}
    for i, r in _rows(name, rows):
        def f(col: str, fn=_text, i: int = i, r: dict[str, str] = r):  # type: ignore[no-untyped-def]
            return _field(name, i, col, fn, r.get(col, ""))
        iid = f("invoice_id")
        if iid in seen:
            raise InputError(f"{name}:{i}: invoice_id {iid} repeats line {seen[iid]}")
        seen[iid] = i
        carrier = f("carrier")
        if carrier not in contracts:
            raise InputError(f"{name}:{i}: no contract for carrier {carrier!r}")
        mode = f("mode")
        if mode not in MODES:
            raise InputError(f"{name}:{i}: mode must be one of {', '.join(MODES)}")
        cls = f("freight_class", _cls)
        if mode == "LTL" and not cls:
            raise InputError(f"{name}:{i}: freight_class is required for LTL")
        paid_date = f("paid_date", parse_optional_date)
        paid_raw = r.get("paid_amount", "").strip()
        if (paid_date is None) != (not paid_raw):
            raise InputError(f"{name}:{i}: paid_date and paid_amount go together")
        out.append(Invoice(
            invoice_id=iid, carrier=carrier, pro_number=f("pro_number"), bol=f("bol"),
            ship_date=f("ship_date", parse_date), invoice_date=f("invoice_date", parse_date),
            origin=f("origin_zip3", _zip3), dest=f("dest_zip3", _zip3), mode=mode,
            weight_lb=f("weight_lb", _whole), freight_class=cls,
            linehaul=f("linehaul", parse_cents), fuel=f("fuel", parse_cents),
            total=f("total", parse_cents), paid_date=paid_date,
            paid_amount=f("paid_amount", parse_cents) if paid_raw else None, line=i))
    return out


def parse_accessorials(rows: Iterable[dict[str, str]], invoice_ids: set[str],
                       name: str = "accessorials.csv") -> list[Accessorial]:
    out = []
    for i, r in _rows(name, rows):
        iid = _field(name, i, "invoice_id", _text, r.get("invoice_id", ""))
        if iid not in invoice_ids:
            raise InputError(f"{name}:{i}: invoice_id {iid} is not in invoices.csv")
        code = _field(name, i, "code", _text, r.get("code", ""))
        if not _CODE.fullmatch(code):
            raise InputError(f"{name}:{i}: code must be 2 to 8 capitals or digits: {code!r}")
        out.append(Accessorial(iid, code, _field(name, i, "amount", parse_cents,
                                                 r.get("amount", "")), i))
    return out


def _codes(text: str) -> frozenset[str]:
    parts = [p.strip() for p in text.split(";") if p.strip()]
    for p in parts:
        if not _CODE.fullmatch(p):
            raise ValueError(f"not an accessorial code: {p!r}")
    return frozenset(parts)


def parse_shipments(rows: Iterable[dict[str, str]],
                    name: str = "shipments.csv") -> dict[str, Shipment]:
    out: dict[str, Shipment] = {}
    for i, r in _rows(name, rows):
        def f(col: str, fn=_text, i: int = i, r: dict[str, str] = r):  # type: ignore[no-untyped-def]
            return _field(name, i, col, fn, r.get(col, ""))
        pro = f("pro_number")
        if pro in out:
            raise InputError(f"{name}:{i}: pro_number {pro} repeats line {out[pro].line}")
        out[pro] = Shipment(pro, f("bol"), f("weight_lb", _whole), f("pieces", _whole),
                            f("freight_class", _cls), f("delivery_date", parse_optional_date),
                            f("accessorials", _codes), i)
    return out


def parse_index(rows: Iterable[dict[str, str]], name: str = "diesel_index.csv"
                ) -> dict[date, Decimal]:
    out: dict[date, Decimal] = {}
    for i, r in _rows(name, rows):
        d = _field(name, i, "week_start", parse_date, r.get("week_start", ""))
        if d.weekday() != 0:
            raise InputError(f"{name}:{i}: week_start {d} is not a Monday")
        if d in out:
            raise InputError(f"{name}:{i}: week {d} repeats")
        out[d] = _field(name, i, "usd_per_gal", parse_decimal, r.get("usd_per_gal", ""))
    return out


def _read(path: Path, want: tuple[str, ...]) -> list[dict[str, str]]:
    if not path.is_file():
        raise InputError(f"missing {path.name}")
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rd = csv.DictReader(fh)
        _check_header(path.name, rd.fieldnames, want)
        return list(rd)


def attach(invoices: list[Invoice], accessorials: list[Accessorial]) -> tuple[Invoice, ...]:
    by: dict[str, list[Accessorial]] = {}
    for a in accessorials:
        by.setdefault(a.invoice_id, []).append(a)
    return tuple(replace(v, accessorials=tuple(by.get(v.invoice_id, ()))) for v in invoices)


def load_folder(folder: str | Path, settings: Settings | None = None) -> Dataset:
    d = Path(folder)
    if not d.is_dir():
        raise InputError(f"not a folder: {d.name}")
    contracts = load_contracts(d / "contracts")
    if settings is None:
        s = d / "audit.toml"
        settings = load_settings(s if s.is_file() else None)
    invoices = parse_invoices(_read(d / "invoices.csv", INVOICE_COLUMNS), contracts)
    acc = parse_accessorials(_read(d / "accessorials.csv", ACCESSORIAL_COLUMNS),
                             {v.invoice_id for v in invoices})
    return Dataset(attach(invoices, acc), parse_shipments(_read(d / "shipments.csv",
                                                                SHIPMENT_COLUMNS)),
                   parse_index(_read(d / "diesel_index.csv", INDEX_COLUMNS)), contracts,
                   settings)
