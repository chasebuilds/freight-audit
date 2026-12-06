"""The audit engine: every invoice gets a re-rate and zero or more findings.

Linehaul variance is split along one chain, so each dollar lands on exactly one rule:

    billed linehaul
      -> contract rate at the billed weight and class          (FA002 rate over contract)
      -> contract rate at the audited weight, billed class     (FA007 billed weight)
      -> contract rate at the audited weight and shipment class (FA008 class mismatch)

Each step starts no higher than the billed linehaul and carries the fuel on its difference;
FA003 is the fuel billed over the contract surcharge on the billed linehaul, so the parts add
up to the whole and never to more than was billed.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from freight_audit.contract import Contract
from freight_audit.dates import week_start
from freight_audit.loader import Dataset
from freight_audit.model import Invoice, Shipment
from freight_audit.money import HUNDRED, fmt, pct_of
from freight_audit.rating import fuel_basis, fuel_charge, rate, superseded_match
from freight_audit.rules import RULES
from freight_audit.settings import Settings

RATED = "rated"
STATUSES = (RATED, "duplicate", "future-dated", "no shipment record", "mode not in contract",
            "lane not in contract", "class not in contract", "no diesel index for week",
            "no fuel table for date")


@dataclass(frozen=True)
class Finding:
    rule: str
    invoice_id: str
    carrier: str
    field: str
    billed: int | None
    expected: int | None
    overcharge: int
    fuel_on: int
    evidence: str

    @property
    def severity(self) -> str:
        return RULES[self.rule].severity

    @property
    def recoverable(self) -> int:
        return self.overcharge + self.fuel_on


@dataclass(frozen=True)
class Rerate:
    invoice: Invoice
    status: str
    expected_linehaul: int | None = None
    expected_fuel: int | None = None
    expected_accessorials: int | None = None
    basis: str = ""
    fuel_basis: str = ""
    findings: tuple[Finding, ...] = ()

    @property
    def expected_total(self) -> int | None:
        if self.status in ("duplicate", "no shipment record"):
            return 0
        if self.expected_linehaul is None or self.expected_fuel is None:
            return None
        return self.expected_linehaul + self.expected_fuel + (self.expected_accessorials or 0)

    @property
    def recoverable(self) -> int:
        return sum(f.recoverable for f in self.findings)

    @property
    def rules(self) -> tuple[str, ...]:
        return tuple(sorted({f.rule for f in self.findings}))


@dataclass(frozen=True)
class Audit:
    rerates: tuple[Rerate, ...]
    settings: Settings
    contracts: dict[str, Contract]
    shipments: dict[str, Shipment] = field(default_factory=dict)
    index: dict[date, Decimal] = field(default_factory=dict)

    @property
    def findings(self) -> list[Finding]:
        return [f for r in self.rerates for f in r.findings]


def _sorted(findings: list[Finding]) -> tuple[Finding, ...]:
    return tuple(sorted(findings, key=lambda f: (f.rule, f.field)))


class _Dupes:
    """Remembers what has been billed: (carrier, pro) forever, (carrier, BOL, total) by date."""

    def __init__(self, window: int) -> None:
        self.window = window
        self.pro: dict[tuple[str, str], Invoice] = {}
        self.bol: dict[tuple[str, str, int], Invoice] = {}

    def check(self, v: Invoice) -> Finding | None:
        first = self.pro.get((v.carrier, v.pro_number))
        hit = None
        if first is not None:
            hit = (f"same pro {v.pro_number} as {first.invoice_id} "
                   f"(invoice date {first.invoice_date})")
        else:
            prev = self.bol.get((v.carrier, v.bol, v.total))
            if prev is not None and 0 <= (v.invoice_date - prev.invoice_date).days <= self.window:
                days = (v.invoice_date - prev.invoice_date).days
                hit = (f"same BOL {v.bol} and total {fmt(v.total)} as {prev.invoice_id} "
                       f"(pro {prev.pro_number}), billed {days} days earlier under pro "
                       f"{v.pro_number}")
        self.pro.setdefault((v.carrier, v.pro_number), v)
        self.bol[(v.carrier, v.bol, v.total)] = v
        if hit is None:
            return None
        return Finding("FA001", v.invoice_id, v.carrier, "invoice", v.total, 0, v.total, 0, hit)


def _structure(v: Invoice, c: Contract, s: Settings) -> list[Finding]:
    out = []

    def add(rule: str, fld: str, billed: int | None, expected: int | None, over: int,
            ev: str) -> None:
        out.append(Finding(rule, v.invoice_id, v.carrier, fld, billed, expected, over, 0, ev))

    for name, amt in (("linehaul", v.linehaul), ("fuel", v.fuel), ("total", v.total)):
        if amt < 0:
            add("FA014", name, amt, None, 0, f"{name} is {fmt(amt)}; a credit belongs on a "
                "credit memo, not a charge line")
    for a in v.accessorials:
        if a.amount < 0:
            add("FA014", f"accessorial:{a.code}", a.amount, None, 0,
                f"accessorial {a.code} is {fmt(a.amount)}; a credit belongs on a credit memo, "
                "not a charge line")
    if v.line_sum != v.total:
        add("FA013", "total", v.total, v.line_sum, max(0, v.total - v.line_sum),
            f"lines sum to {fmt(v.line_sum)} (linehaul {fmt(v.linehaul)} + fuel {fmt(v.fuel)}"
            f" + accessorials {fmt(v.accessorial_total)}); total billed {fmt(v.total)}")
    if v.ship_date > v.invoice_date:
        add("FA010", "ship_date", None, None, 0,
            f"ship date {v.ship_date} is after invoice date {v.invoice_date}")
    days = (v.invoice_date - v.ship_date).days
    if days > c.invoice_window_days:
        add("FA011", "invoice_date", None, None, 0,
            f"invoiced {days} days after shipping; contract window {c.invoice_window_days} days")
    return out


def _early_pay(v: Invoice, c: Contract, s: Settings, disputed: int = 0) -> Finding | None:
    """The discount missed on the part of the invoice not already in dispute, so the money
    claimed under other rules is not counted again here."""
    if not c.early_pay_pct or v.paid_date is None or v.paid_amount is None:
        return None
    days = (v.paid_date - v.invoice_date).days
    if not 0 <= days <= c.early_pay_days:
        return None
    base = max(0, v.total - disputed)
    disc = pct_of(base, c.early_pay_pct)
    due = base - disc
    missed = v.paid_amount - disputed - due
    if missed <= s.tolerance:
        return None
    on = f" on the {fmt(base)} not in dispute" if disputed else ""
    return Finding("FA012", v.invoice_id, v.carrier, "paid_amount", v.paid_amount,
                   due + disputed, missed, 0,
                   f"paid {fmt(v.paid_amount)} on {v.paid_date}, {days} days after invoice; "
                   f"terms allow {c.early_pay_pct}% off within {c.early_pay_days} days "
                   f"({fmt(disc)}{on})")


def _accessorials(v: Invoice, c: Contract, sh: Shipment, s: Settings
                  ) -> tuple[list[Finding], int]:
    out, expected = [], 0
    for a in v.accessorials:
        if a.amount < 0:
            continue
        term = c.accessorials.get(a.code)
        fld = f"accessorial:{a.code}"
        if term is None:
            out.append(Finding("FA004", v.invoice_id, v.carrier, fld, a.amount, 0, a.amount, 0,
                               f"{a.code} billed {fmt(a.amount)}; code {a.code} is not in the "
                               f"contract ({c.source})"))
            continue
        if term.requires_request and a.code not in sh.requested:
            asked = ", ".join(sorted(sh.requested)) or "none"
            out.append(Finding("FA005", v.invoice_id, v.carrier, fld, a.amount, 0, a.amount, 0,
                               f"{a.code} ({term.description}) billed {fmt(a.amount)}; shipment "
                               f"BOL {sh.bol} requested {asked}"))
            continue
        expected += min(a.amount, term.price)
        if a.amount - term.price > s.tolerance:
            out.append(Finding("FA006", v.invoice_id, v.carrier, fld, a.amount, term.price,
                               a.amount - term.price, 0, f"{a.code} ({term.description}) billed "
                               f"{fmt(a.amount)}; contract price {fmt(term.price)}"))
    return out, expected


def _weight_ok(billed: int, actual: int, tol_pct: Decimal) -> bool:
    return Decimal(billed) * HUNDRED <= Decimal(actual) * (HUNDRED + tol_pct)


def rerate(v: Invoice, c: Contract, sh: Shipment, ds_index: dict[date, Decimal], s: Settings,
           pre: list[Finding]) -> Rerate:
    if v.mode != c.mode:
        return Rerate(v, "mode not in contract", findings=_sorted(pre))
    if not c.has_lane(v.origin, v.dest):
        return Rerate(v, "lane not in contract", findings=_sorted(pre))
    weight_ok = _weight_ok(v.weight_lb, sh.weight_lb, s.weight_tolerance_pct)
    audited_w = v.weight_lb if weight_ok else sh.weight_lb
    ship_cls = sh.freight_class or v.freight_class
    r0 = rate(c, v.origin, v.dest, v.weight_lb, v.freight_class, sh.pieces)
    r1 = rate(c, v.origin, v.dest, audited_w, v.freight_class, sh.pieces)
    r2 = rate(c, v.origin, v.dest, audited_w, ship_cls, sh.pieces)
    if r0 is None or r1 is None or r2 is None:
        return Rerate(v, "class not in contract", findings=_sorted(pre))
    price = ds_index.get(week_start(v.ship_date))
    if price is None:
        return Rerate(v, "no diesel index for week", findings=_sorted(pre))
    table = c.fuel_table(v.ship_date)
    if table is None:
        return Rerate(v, "no fuel table for date", findings=_sorted(pre))

    def fuel(lh: int) -> int:
        return fuel_charge(c, table, price, lh, v.origin, v.dest)

    out = list(pre)
    # The chain never claims more than was billed: each step starts from the lower of the
    # billed linehaul and the previous contract figure, so an invoice billed under the
    # contract at its own weight is only disputed down from what the carrier actually billed.
    cap = max(0, v.linehaul)

    def step(rule: str, fld: str, hi: int, lo: int, fires: bool, ev: str) -> None:
        nonlocal cap
        top = min(cap, hi)
        cap = min(top, lo)
        if not fires:
            return
        over = max(0, top - lo)
        fuel_on = max(0, fuel(top) - fuel(lo)) if over else 0
        out.append(Finding(rule, v.invoice_id, v.carrier, fld, hi, lo, over, fuel_on, ev))

    step("FA002", "linehaul", v.linehaul, r0.linehaul,
         v.linehaul - r0.linehaul > s.tolerance,
         f"billed linehaul {fmt(v.linehaul)}; contract {fmt(r0.linehaul)} for {r0.basis}")
    if c.mode != "FTL":
        step("FA007", "weight_lb", r0.linehaul, r1.linehaul, not weight_ok,
             f"billed {v.weight_lb:,} lb; shipment record {sh.weight_lb:,} lb (tolerance "
             f"{s.weight_tolerance_pct}%); re-rated {fmt(r0.linehaul)} -> {fmt(r1.linehaul)}")
    if c.mode == "LTL":
        step("FA008", "freight_class", r1.linehaul, r2.linehaul, ship_cls != v.freight_class,
             f"billed class {v.freight_class}; shipment record class {ship_cls}; re-rated "
             f"{fmt(r1.linehaul)} -> {fmt(r2.linehaul)}")
    fuel_at_billed = fuel(v.linehaul) if v.linehaul >= 0 else 0
    if v.fuel - fuel_at_billed > s.tolerance:
        ev = (f"billed fuel {fmt(v.fuel)}; contract {fmt(fuel_at_billed)}: "
              f"{fuel_basis(table, price)}")
        old = superseded_match(c, v.ship_date, price, v.linehaul, v.fuel, v.origin, v.dest)
        if old is not None:
            ev += f"; the billed amount matches the superseded table effective {old.effective}"
        out.append(Finding("FA003", v.invoice_id, v.carrier, "fuel", v.fuel, fuel_at_billed,
                           v.fuel - fuel_at_billed, 0, ev))
    acc, acc_expected = _accessorials(v, c, sh, s)
    out.extend(acc)
    return Rerate(v, RATED, r2.linehaul, fuel(r2.linehaul), acc_expected, r2.basis,
                  fuel_basis(table, price), _sorted(out))


def _in_full(pre: list[Finding], rule: str) -> list[Finding]:
    """When the whole invoice is recovered, a total-over-lines finding keeps its evidence but
    claims nothing more, so no dollar is counted twice."""
    return [replace(f, overcharge=0, evidence=f"{f.evidence}; recovered in full under {rule}")
            if f.rule == "FA013" and f.overcharge else f for f in pre]


def audit(ds: Dataset) -> Audit:
    s = ds.settings
    dupes = _Dupes(s.duplicate_window_days)
    out = []
    for v in sorted(ds.invoices, key=lambda x: (x.invoice_date, x.invoice_id)):
        c = ds.contracts[v.carrier]
        pre = _structure(v, c, s)
        dup = dupes.check(v)
        if dup is not None:
            out.append(Rerate(v, "duplicate", 0, 0, 0,
                              findings=_sorted([*_in_full(pre, "FA001"), dup])))
            continue
        if s.as_of is not None and (v.ship_date > s.as_of or v.invoice_date > s.as_of):
            which = "ship" if v.ship_date > s.as_of else "invoice"
            when = v.ship_date if which == "ship" else v.invoice_date
            pre.append(Finding("FA015", v.invoice_id, v.carrier, f"{which}_date", None, None, 0,
                               0, f"{which} date {when} is after the as-of date {s.as_of}"))
            out.append(Rerate(v, "future-dated", findings=_sorted(pre)))
            continue
        sh = ds.shipments.get(v.pro_number)
        if sh is None:
            pre.append(Finding("FA009", v.invoice_id, v.carrier, "pro_number", v.total, 0,
                               v.total, 0, f"pro {v.pro_number} (BOL {v.bol}) is not in the "
                               "shipment records; ask for the BOL and proof of delivery"))
            out.append(Rerate(v, "no shipment record", 0, 0, 0,
                              findings=_sorted(_in_full(pre, "FA009"))))
            continue
        r = rerate(v, c, sh, ds.index, s, pre)
        ep = _early_pay(v, c, s, r.recoverable)
        out.append(r if ep is None else replace(r, findings=_sorted([*r.findings, ep])))
    return Audit(tuple(out), s, ds.contracts, ds.shipments, ds.index)
