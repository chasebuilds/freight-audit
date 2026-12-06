"""Small builders shared by the tests: one tiny contract per mode and invoice factories."""

from __future__ import annotations

import copy
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from freight_audit.audit import Audit, audit
from freight_audit.contract import Contract, parse_contract
from freight_audit.loader import Dataset
from freight_audit.model import Accessorial, Invoice, Shipment
from freight_audit.settings import Settings

D = date(2026, 1, 1)

LTL: dict[str, Any] = {
    "carrier": "Test LTL", "mode": "LTL", "effective": D,
    "terms": {"net_days": 30, "early_pay_pct": "2", "early_pay_days": 10,
              "invoice_window_days": 90},
    "ltl": {"discount_pct": "70", "minimum": "100.00", "breaks": [0, 500, 1000],
            "lanes": [{"origin": "100", "dest": "200",
                       "rates": {"70": ["100.00", "80.00", "60.00"],
                                 "85": ["120.00", "96.00", "72.00"]}}]},
    "fuel": [{"effective": D, "basis": "percent",
              "steps": [{"at_least": "3.000", "surcharge": "20.0"},
                        {"at_least": "4.000", "surcharge": "25.0"}]}],
    "accessorials": {"LFTD": {"description": "Liftgate", "price": "50.00",
                              "requires_request": True},
                     "DETN": {"description": "Detention", "price": "60.00",
                              "requires_request": False}},
}
FTL: dict[str, Any] = {
    "carrier": "Test FTL", "mode": "FTL", "effective": D,
    "terms": {"net_days": 30, "invoice_window_days": 60},
    "ftl": {"minimum": "900.00",
            "lanes": [{"origin": "100", "dest": "200", "miles": 500, "per_mile": "2.50"},
                      {"origin": "100", "dest": "300", "miles": 400, "flat": "1500.00"},
                      {"origin": "100", "dest": "400", "miles": 100, "per_mile": "2.00"}]},
    "fuel": [{"effective": D, "basis": "per_mile",
              "steps": [{"at_least": "3.000", "surcharge": "0.40"}]}],
}
PARCEL: dict[str, Any] = {
    "carrier": "Test Parcel", "mode": "parcel", "effective": D,
    "terms": {"net_days": 21, "invoice_window_days": 90},
    "parcel": {"discount_pct": "20", "minimum": "9.00",
               "zones": {"2": {"per_piece": "8.00", "per_lb": "0.50"}},
               "lanes": [{"origin": "100", "dest": "200", "zone": "2"}]},
    "fuel": [{"effective": D, "basis": "percent",
              "steps": [{"at_least": "3.000", "surcharge": "10.0"}]}],
}


def data(base: dict[str, Any], **over: Any) -> dict[str, Any]:
    d = copy.deepcopy(base)
    d.update(over)
    return d


def contract(base: dict[str, Any] = LTL, **over: Any) -> Contract:
    return parse_contract(data(base, **over), "test.toml")


CONTRACTS = {c.carrier: c for c in (contract(LTL), contract(FTL), contract(PARCEL))}


def index(price: str = "3.500") -> dict[date, Decimal]:
    d, out = date(2025, 12, 29), {}
    while d < date(2027, 1, 4):
        out[d] = Decimal(price)
        d += timedelta(days=7)
    return out


INDEX = index()


def inv(iid: str = "I1", carrier: str = "Test LTL", pro: str = "P1", bol: str = "B1",
        ship: date = date(2026, 3, 2), invoiced: date | None = None, mode: str = "LTL",
        weight: int = 1200, cls: str = "70", linehaul: int = 21600, fuel: int = 4320,
        total: int | None = None, acc: tuple[tuple[str, int], ...] = (),
        paid: date | None = None, paid_amount: int | None = None, origin: str = "100",
        dest: str = "200", line: int = 2) -> Invoice:
    accs = tuple(Accessorial(iid, c, a, i + 2) for i, (c, a) in enumerate(acc))
    s = linehaul + fuel + sum(a for _, a in acc)
    return Invoice(iid, carrier, pro, bol, ship, invoiced or ship + timedelta(days=4), origin,
                   dest, mode, weight, cls, linehaul, fuel, s if total is None else total,
                   paid, paid_amount, line, accs)


def ftl(iid: str = "F1", pro: str = "F1", dest: str = "200", **kw: Any) -> Invoice:
    kw.setdefault("linehaul", 125000)
    kw.setdefault("fuel", 20000)
    return inv(iid, "Test FTL", pro, kw.pop("bol", "BF" + iid), mode="FTL", cls="",
               weight=kw.pop("weight", 30000), dest=dest, **kw)


def parcel(iid: str = "Q1", pro: str = "Q1", **kw: Any) -> Invoice:
    kw.setdefault("linehaul", 1680)
    kw.setdefault("fuel", 168)
    return inv(iid, "Test Parcel", pro, kw.pop("bol", "BQ" + iid), mode="parcel", cls="",
               weight=kw.pop("weight", 10), **kw)


def ship(pro: str = "P1", bol: str = "B1", weight: int = 1200, pieces: int = 2,
         cls: str = "70", requested: tuple[str, ...] = ()) -> Shipment:
    return Shipment(pro, bol, weight, pieces, cls, None, frozenset(requested), 2)


SETTINGS = Settings()


def run(invoices: list[Invoice], shipments: list[Shipment] | None = None,
        settings: Settings = SETTINGS, contracts: dict[str, Contract] | None = None,
        idx: dict[date, Decimal] | None = None) -> Audit:
    if shipments is None:
        shipments = [ship(v.pro_number, v.bol, v.weight_lb, 2, v.freight_class)
                     for v in invoices]
    ds = Dataset(tuple(invoices), {s.pro_number: s for s in shipments},
                 INDEX if idx is None else idx,
                 contracts or CONTRACTS, settings)
    return audit(ds)


def rules_of(a: Audit) -> list[str]:
    return [f.rule for f in a.findings]


def one(v: Invoice, s: Shipment | None = None, **kw: Any) -> list[str]:
    return rules_of(run([v], None if s is None else [s], **kw))


def with_settings(**kw: Any) -> Settings:
    return replace(SETTINGS, **kw)
