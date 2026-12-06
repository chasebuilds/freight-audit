"""Seeded generator for the synthetic demo: four invented carriers, six months of freight.

Everything here is invented: carrier names, rates, the diesel index and every shipment. The
planted errors are counted as they are made, and the audit must find exactly those.
"""

from __future__ import annotations

import csv
import io
import math
import random
import tomllib
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from freight_audit.contract import Contract, parse_contract
from freight_audit.dates import week_start
from freight_audit.model import (
    ACCESSORIAL_COLUMNS,
    FREIGHT_CLASSES,
    INDEX_COLUMNS,
    INVOICE_COLUMNS,
    SHIPMENT_COLUMNS,
)
from freight_audit.money import fmt, pct_of
from freight_audit.rating import fuel_charge, rate
from freight_audit.settings import SETTINGS_TOML

SEED = 2026
START = date(2026, 1, 5)
END = date(2026, 6, 30)
AS_OF = date(2026, 8, 15)
INDEX_FIRST = date(2025, 12, 29)
INDEX_LAST = date(2026, 9, 28)
ORIGINS = ("303", "462")
DESTS = ("191", "281", "331", "441", "606", "640", "752", "802", "850", "972")
BREAKS = (0, 500, 1000, 2000, 5000, 10000)
BASE_CLASS_100 = ("168.40", "131.20", "108.90", "86.30", "64.80", "49.70")
CLASS_FACTOR = {"50": "0.52", "55": "0.57", "60": "0.62", "65": "0.67", "70": "0.73",
                "77.5": "0.79", "85": "0.86", "92.5": "0.93", "100": "1.00", "110": "1.09",
                "125": "1.24", "150": "1.47"}
SHIP_CLASSES = ("50", "55", "60", "65", "70", "77.5", "85", "92.5", "100", "110", "125")
CLASS_WEIGHTS = (3, 4, 6, 7, 10, 8, 9, 7, 6, 3, 2)
FUEL_STEPS = 20
STORY_FUEL_CHANGE = date(2026, 4, 6)

# Errors planted one invoice at a time. FA001 is 11 re-issued pros (the story) and 3 repeats.
SCATTERED: dict[str, int] = {
    "FA001": 14, "FA002": 16, "FA003": 5, "FA004": 9, "FA005": 12, "FA006": 10, "FA007": 10,
    "FA008": 8, "FA009": 6, "FA010": 4, "FA011": 5, "FA012": 9, "FA013": 7, "FA014": 4,
    "FA015": 4,
}
# Every planted finding: FA003 adds each Birch Freight invoice shipped on or after its fuel
# table change (the story). The generator counts as it plants and a test checks this table.
STORY_FUEL_INVOICES = 305
REISSUED_PROS = 11
REPEATED_PROS = 3
PLANTED: dict[str, int] = {**SCATTERED, "FA003": SCATTERED["FA003"] + STORY_FUEL_INVOICES}


@dataclass(frozen=True)
class CarrierSpec:
    name: str
    code: str
    slug: str
    mode: str
    pro_prefix: str
    per_day: tuple[int, int]
    discount: str
    minimum: str
    window: int
    net: int
    early: tuple[str, int]
    fuel_base: str
    fuel_step: str
    accessorials: tuple[tuple[str, str, str, bool], ...]
    not_in_contract: tuple[str, str]


CARRIERS = (
    CarrierSpec("Alder LTL", "ALD", "alder-ltl", "LTL", "41", (4, 7), "71", "112.00", 120, 30,
                ("0", 0), "20.5", "1.0",
                (("LFTD", "Liftgate at delivery", "75.00", True),
                 ("RESD", "Residential delivery", "95.00", True),
                 ("APPT", "Delivery appointment", "25.00", True),
                 ("INSD", "Inside delivery", "110.00", True),
                 ("NOTF", "Notify before delivery", "15.00", True),
                 ("LMTA", "Limited access delivery", "85.00", True)), ("SORT", "REDL")),
    CarrierSpec("Birch Freight", "BRC", "birch-freight", "LTL", "52", (4, 6), "69", "118.00", 90,
                30, ("1", 10), "21.0", "1.0",
                (("LFTD", "Liftgate at delivery", "82.00", True),
                 ("RESD", "Residential delivery", "105.00", True),
                 ("APPT", "Delivery appointment", "30.00", True),
                 ("INSD", "Inside delivery", "120.00", True),
                 ("NOTF", "Notify before delivery", "18.00", True),
                 ("LMTA", "Limited access delivery", "90.00", True)), ("SORT", "REDL")),
    CarrierSpec("Cedar Truckload", "CDR", "cedar-truckload", "FTL", "63", (1, 3), "0",
                "750.00", 60, 30, ("2", 10), "0.35", "0.05",
                (("DETN", "Detention per occurrence", "75.00", False),
                 ("STOP", "Extra stop", "150.00", True),
                 ("DRVA", "Driver assist unload", "100.00", True)), ("LUMP", "TONU")),
    CarrierSpec("Dogwood Parcel", "DGW", "dogwood-parcel", "parcel", "74", (5, 8), "22", "9.50",
                90, 21, ("0", 0), "9.0", "0.5",
                (("RESD", "Residential surcharge", "4.85", True),
                 ("ADSG", "Adult signature", "6.50", True)), ("ADHD", "LGPK")),
)
BIRCH_NEW_FUEL = ("16.5", "0.8")
REQUEST_ODDS = {"LFTD": 0.12, "RESD": 0.05, "APPT": 0.10, "INSD": 0.03, "NOTF": 0.06,
                "LMTA": 0.03, "STOP": 0.10, "DRVA": 0.08}
PARCEL_ODDS = {"RESD": 0.30, "ADSG": 0.05}


# ---------------------------------------------------------------- contracts and the index

def _q(s: str) -> str:
    return f'"{s}"'


def _steps(base: str, step: str) -> list[tuple[str, str]]:
    b, s = Decimal(base), Decimal(step)
    return [(f"{Decimal('3.000') + Decimal('0.100') * i:.3f}", f"{b + s * i}")
            for i in range(FUEL_STEPS)]


def _fuel_toml(effective: date, basis: str, steps: list[tuple[str, str]]) -> str:
    rows = ",\n".join(f"  {{ at_least = {_q(a)}, surcharge = {_q(v)} }}" for a, v in steps)
    return f"[[fuel]]\neffective = {effective}\nbasis = {_q(basis)}\nsteps = [\n{rows},\n]\n"


def contract_toml(spec: CarrierSpec, rng: random.Random) -> str:
    m = spec.mode.lower()
    out = ["# Synthetic contract for an invented carrier. Rates, fuel tables and terms are "
           "invented\n# for the freight-audit demo; they are not a real tariff.\n",
           f"carrier = {_q(spec.name)}\nmode = {_q(spec.mode)}\neffective = 2026-01-01\n",
           f"[terms]\nnet_days = {spec.net}\nearly_pay_pct = {_q(spec.early[0])}\n"
           f"early_pay_days = {spec.early[1]}\ninvoice_window_days = {spec.window}\n"]
    out.append(f"[{m}]\ndiscount_pct = {_q(spec.discount)}\nminimum = {_q(spec.minimum)}\n"
               + (f"breaks = [{', '.join(str(b) for b in BREAKS)}]\n" if m == "ltl" else ""))
    if m == "parcel":
        for z in range(2, 9):
            pp = Decimal("7.40") + Decimal("0.85") * (z - 2)
            pl = Decimal("0.31") + Decimal("0.07") * (z - 2)
            out.append(f"[parcel.zones.{z}]\nper_piece = {_q(str(pp))}\nper_lb = {_q(str(pl))}\n")
    dests = list(DESTS) if m == "parcel" else sorted(rng.sample(DESTS, 6 if m == "ltl" else 5))
    for o in ORIGINS:
        for d in dests:
            lane = f"[[{m}.lanes]]\norigin = {_q(o)}\ndest = {_q(d)}\n"
            if m == "ltl":
                f = Decimal(rng.randint(80, 135)) / 100
                lane += f"[{m}.lanes.rates]\n"
                for cls, cf in CLASS_FACTOR.items():
                    vals = [f"{(Decimal(b) * Decimal(cf) * f).quantize(Decimal('0.01'))}"
                            for b in BASE_CLASS_100]
                    lane += f"{_q(cls)} = [{', '.join(_q(v) for v in vals)}]\n"
            elif m == "ftl":
                lane += f"miles = {rng.randint(260, 1450)}\n"
                if rng.random() < 0.3:
                    lane += f"flat = {_q(f'{rng.randint(14, 32) * 50}.00')}\n"
                else:
                    lane += f"per_mile = {_q(f'{rng.randint(215, 295) / 100:.2f}')}\n"
            else:
                lane += f"zone = {_q(str(rng.randint(2, 8)))}\n"
            out.append(lane)
    basis = "per_mile" if spec.mode == "FTL" else "percent"
    out.append(_fuel_toml(date(2026, 1, 1), basis, _steps(spec.fuel_base, spec.fuel_step)))
    if spec.code == "BRC":
        out.append("# Amendment 1: new fuel table from 2026-04-06.\n"
                   + _fuel_toml(STORY_FUEL_CHANGE, basis, _steps(*BIRCH_NEW_FUEL)))
    for code, desc, price, req in spec.accessorials:
        out.append(f"[accessorials.{code}]\ndescription = {_q(desc)}\nprice = {_q(price)}\n"
                   f"requires_request = {'true' if req else 'false'}\n")
    return "\n".join(out)


def diesel_index(rng: random.Random) -> dict[date, Decimal]:
    out = {}
    price = 3820
    d = INDEX_FIRST
    while d <= INDEX_LAST:
        out[d] = Decimal(price) / 1000
        price = min(4550, max(3350, price + rng.randint(-55, 60)))
        d += timedelta(days=7)
    return out


# ---------------------------------------------------------------- shipments and invoices

@dataclass
class Bill:
    spec: CarrierSpec
    pro: str
    bol: str
    ship: date
    origin: str
    dest: str
    weight: int
    cls: str
    pieces: int
    requested: set[str]
    delivery: date
    billed_weight: int = 0
    billed_cls: str = ""
    invoice_date: date = START
    linehaul: int = 0
    fuel: int = 0
    acc: list[tuple[str, int]] = field(default_factory=list)
    total_bump: int = 0
    miss_discount: bool = False
    in_records: bool = True
    tag: str = ""
    invoice_id: str = ""
    paid: date | None = None
    paid_amount: int | None = None

    @property
    def total(self) -> int:
        return self.linehaul + self.fuel + sum(a for _, a in self.acc) + self.total_bump


class Gen:
    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.texts = {s.code: contract_toml(s, self.rng) for s in CARRIERS}
        self.contracts: dict[str, Contract] = {
            s.code: parse_contract(tomllib.loads(self.texts[s.code]), f"{s.slug}.toml")
            for s in CARRIERS}
        self.index = diesel_index(self.rng)
        self.pro_next = {s.code: int(s.pro_prefix) * 10_000_000 + self.rng.randint(1000, 90000)
                         for s in CARRIERS}
        self.bol_next = 260_001
        self.bills: list[Bill] = []
        self.planted: dict[str, int] = dict.fromkeys(SCATTERED, 0)

    # -- helpers
    def next_pro(self, code: str) -> str:
        self.pro_next[code] += self.rng.randint(1, 9)
        return str(self.pro_next[code])

    def next_bol(self) -> str:
        self.bol_next += 1
        return f"B{self.bol_next:06d}"

    def lanes(self, c: Contract) -> list[tuple[str, str]]:
        return sorted(c.ltl_lanes or c.ftl_lanes or c.parcel_zones)

    def price_bill(self, b: Bill, fuel_table_override: Any = None) -> None:
        c = self.contracts[b.spec.code]
        r = rate(c, b.origin, b.dest, b.billed_weight, b.billed_cls, b.pieces)
        assert r is not None
        b.linehaul = r.linehaul
        self.price_fuel(b, fuel_table_override)

    def price_fuel(self, b: Bill, table: Any = None) -> None:
        c = self.contracts[b.spec.code]
        t = table or c.fuel_table(b.ship)
        if b.spec.code == "BRC" and b.ship >= STORY_FUEL_CHANGE:
            t = c.fuel[0]  # the story: Birch keeps billing the superseded table
        b.fuel = fuel_charge(c, t, self.index[week_start(b.ship)], b.linehaul, b.origin, b.dest)

    def acc_price(self, code: str, spec: CarrierSpec) -> int:
        return self.contracts[spec.code].accessorials[code].price

    def shipment(self, spec: CarrierSpec, ship: date) -> Bill:
        rng = self.rng
        c = self.contracts[spec.code]
        o, d = rng.choice(self.lanes(c))
        if spec.mode == "LTL":
            w = int(min(14000, max(80, math.exp(rng.gauss(6.6, 0.9)))))
            cls = rng.choices(SHIP_CLASSES, CLASS_WEIGHTS)[0]
            pieces = rng.randint(1, max(1, min(20, w // 250)))
            req = {k for k in ("LFTD", "RESD", "APPT", "INSD", "NOTF", "LMTA")
                   if rng.random() < REQUEST_ODDS[k]}
            transit = rng.randint(1, 5)
        elif spec.mode == "FTL":
            w, cls, pieces = rng.randint(18000, 42000), "", rng.randint(10, 26)
            req = {k for k in ("STOP", "DRVA") if rng.random() < REQUEST_ODDS[k]}
            transit = rng.randint(1, 3)
        else:
            w, cls, pieces = rng.randint(2, 70), "", rng.randint(1, 3)
            req = {k for k in ("RESD", "ADSG") if rng.random() < PARCEL_ODDS[k]}
            transit = rng.randint(1, 5)
        b = Bill(spec, self.next_pro(spec.code), self.next_bol(), ship, o, d, w, cls, pieces,
                 req, ship + timedelta(days=transit))
        b.billed_weight, b.billed_cls = w, cls
        if spec.mode == "LTL" and rng.random() < 0.08:
            b.billed_weight = int(w * (1 + rng.randint(1, 15) / 1000))
        self.price_bill(b)
        b.acc = [(k, self.acc_price(k, spec)) for k in sorted(req)]
        if spec.mode == "FTL" and rng.random() < 0.07:
            b.acc.append(("DETN", self.acc_price("DETN", spec)))
        lag = rng.randint(1, 5) if spec.mode == "FTL" else rng.randint(1, 9)
        b.invoice_date = b.delivery + timedelta(days=lag)
        return b

    def clean(self) -> None:
        d = START
        while d <= END:
            if d.weekday() < 5:
                for spec in CARRIERS:
                    for _ in range(self.rng.randint(*spec.per_day)):
                        self.bills.append(self.shipment(spec, d))
            d += timedelta(days=1)

    # -- planting
    def story_bill(self, b: Bill) -> bool:
        return b.spec.code == "BRC" and b.ship >= STORY_FUEL_CHANGE

    def plant(self) -> None:
        rng = self.rng
        pool = [b for b in self.bills if not self.story_bill(b)]
        rng.shuffle(pool)

        def take(pred: Any) -> Bill:
            for i, b in enumerate(pool):
                if pred(b):
                    return pool.pop(i)
            raise RuntimeError("no bill left for a plant")

        def count(rule: str) -> None:
            self.planted[rule] += 1

        late_ok = AS_OF - timedelta(days=45)
        for _ in range(REISSUED_PROS):  # the story: Alder re-bills under a new pro number
            b = take(lambda b: b.spec.code == "ALD" and b.invoice_date <= late_ok)
            dup = Bill(**{**b.__dict__, "acc": list(b.acc)})
            dup.pro, dup.in_records, dup.tag = self.next_pro("ALD"), False, "reissue"
            dup.invoice_date = b.invoice_date + timedelta(days=rng.randint(18, 40))
            self.bills.append(dup)
            count("FA001")
        for _ in range(REPEATED_PROS):
            b = take(lambda b: b.spec.code == "DGW" and b.invoice_date <= late_ok)
            dup = Bill(**{**b.__dict__, "acc": list(b.acc)})
            dup.tag = "same-pro"
            dup.invoice_date = b.invoice_date + timedelta(days=rng.randint(14, 40))
            self.bills.append(dup)
            count("FA001")
        for _ in range(SCATTERED["FA002"]):
            b = take(lambda b: True)
            b.linehaul = round(b.linehaul * (1 + rng.choice((10, 12, 15, 18, 20)) / 100))
            self.price_fuel(b)
            count("FA002")
        for _ in range(SCATTERED["FA003"]):
            b = take(lambda b: b.spec.code != "BRC")
            b.fuel += max(pct_of(b.linehaul, Decimal(4)), 300)
            count("FA003")
        for _ in range(SCATTERED["FA004"]):
            b = take(lambda b: True)
            code = rng.choice(b.spec.not_in_contract)
            amt = rng.randint(1200, 2400) if b.spec.mode == "parcel" else rng.randint(45, 175) * 100
            b.acc.append((code, amt))
            count("FA004")
        for _ in range(SCATTERED["FA005"]):
            b = take(lambda b: any(r and k not in b.requested for k, _, _, r in
                                   b.spec.accessorials))
            code = rng.choice([k for k, _, _, r in b.spec.accessorials
                               if r and k not in b.requested])
            b.acc.append((code, self.acc_price(code, b.spec)))
            b.acc.sort()
            count("FA005")
        for _ in range(SCATTERED["FA006"]):
            b = take(lambda b: bool(b.acc))
            i = rng.randrange(len(b.acc))
            code, amt = b.acc[i]
            bump = rng.randint(2, 5) * 100 if b.spec.mode == "parcel" else rng.randint(15, 60) * 100
            b.acc[i] = (code, amt + bump)
            count("FA006")
        for _ in range(SCATTERED["FA007"]):
            b = take(lambda b: (b.spec.mode == "LTL" and b.weight >= 600)
                     or (b.spec.mode == "parcel" and b.weight >= 8))
            b.billed_weight = int(b.weight * rng.randint(112, 135) / 100)
            self.price_bill(b)
            count("FA007")
        for _ in range(SCATTERED["FA008"]):
            b = take(lambda b: b.spec.mode == "LTL" and b.billed_weight == b.weight)
            b.billed_cls = FREIGHT_CLASSES[FREIGHT_CLASSES.index(b.cls) + 1]
            self.price_bill(b)
            count("FA008")
        for _ in range(SCATTERED["FA009"]):
            spec = rng.choice(CARRIERS)
            ship = START + timedelta(days=rng.randint(10, (END - START).days - 10))
            ship -= timedelta(days=max(0, ship.weekday() - 4))
            b = self.shipment(spec, ship)
            b.in_records, b.tag = False, "phantom"
            self.bills.append(b)
            count("FA009")
        for _ in range(SCATTERED["FA010"]):
            b = take(lambda b: b.ship >= START + timedelta(days=14))
            b.invoice_date = b.ship - timedelta(days=rng.randint(2, 6))
            count("FA010")
        for _ in range(SCATTERED["FA011"]):
            b = take(lambda b: b.ship + timedelta(days=b.spec.window + 45) <= AS_OF)
            b.invoice_date = b.ship + timedelta(days=b.spec.window + rng.randint(5, 40))
            count("FA011")
        for _ in range(SCATTERED["FA012"]):
            b = take(lambda b: b.spec.early[1] > 0 and b.invoice_date <= late_ok)
            b.miss_discount = True
            count("FA012")
        for _ in range(SCATTERED["FA013"]):
            b = take(lambda b: True)
            b.total_bump = rng.randint(10, 60) * 100
            count("FA013")
        for _ in range(SCATTERED["FA014"]):
            b = take(lambda b: b.spec.mode != "parcel")
            code = rng.choice([k for k, _, _, r in b.spec.accessorials if r])
            b.acc.append((code, -self.acc_price(code, b.spec)))
            b.acc.sort()
            count("FA014")
        for _ in range(SCATTERED["FA015"]):
            b = take(lambda b: b.ship >= date(2026, 6, 15) and b.spec.window >= 90)
            b.invoice_date = AS_OF + timedelta(days=rng.randint(3, 25))
            count("FA015")
        self.planted["FA003"] += sum(1 for b in self.bills if self.story_bill(b) and not b.tag)

    def pay(self) -> None:
        rng = self.rng
        for b in self.bills:
            c = self.contracts[b.spec.code]
            total = b.total
            if c.early_pay_pct and b.miss_discount:
                day, amt = rng.randint(2, c.early_pay_days), total
            elif c.early_pay_pct and rng.random() < 0.55:
                day = rng.randint(3, c.early_pay_days)
                amt = total - pct_of(total, c.early_pay_pct)
            else:
                day, amt = rng.randint(max(c.early_pay_days + 3, c.net_days - 10),
                                       c.net_days + 5), total
            paid = b.invoice_date + timedelta(days=day)
            if paid <= AS_OF and b.invoice_date <= AS_OF:
                b.paid, b.paid_amount = paid, amt

    def number(self) -> None:
        self.bills.sort(key=lambda b: (b.invoice_date, b.spec.code, b.pro, b.tag))
        seq = {s.code: 10000 + self.rng.randint(0, 900) for s in CARRIERS}
        for b in self.bills:
            seq[b.spec.code] += 1
            b.invoice_id = f"{b.spec.code}-{seq[b.spec.code]:06d}"

    def run(self) -> None:
        self.clean()
        self.plant()
        self.pay()
        self.number()


# ---------------------------------------------------------------- writing

def _csv(header: tuple[str, ...], rows: list[list[str]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def inputs(seed: int = SEED) -> tuple[dict[str, str], dict[str, int]]:
    """Every input file as text, keyed by its path in the demo folder, and the planted counts."""
    g = Gen(seed)
    g.run()
    inv, acc = [], []
    for b in g.bills:
        inv.append([b.invoice_id, b.spec.name, b.pro, b.bol, b.ship.isoformat(),
                    b.invoice_date.isoformat(), b.origin, b.dest, b.spec.mode,
                    str(b.billed_weight), b.billed_cls, fmt(b.linehaul), fmt(b.fuel),
                    fmt(b.total), b.paid.isoformat() if b.paid else "",
                    "" if b.paid_amount is None else fmt(b.paid_amount)])
        acc.extend([b.invoice_id, code, fmt(amt)] for code, amt in b.acc)
    seen: set[str] = set()
    ships = []
    for b in sorted(g.bills, key=lambda b: (b.ship, b.bol)):
        if not b.in_records or b.pro in seen:
            continue
        seen.add(b.pro)
        ships.append([b.pro, b.bol, str(b.weight), str(b.pieces), b.cls,
                      b.delivery.isoformat(), ";".join(sorted(b.requested))])
    idx = [[d.isoformat(), f"{p:.3f}", "SYNTHETIC-DIESEL"] for d, p in sorted(g.index.items())]
    files = {
        "invoices.csv": _csv(INVOICE_COLUMNS, inv),
        "accessorials.csv": _csv(ACCESSORIAL_COLUMNS, acc),
        "shipments.csv": _csv(SHIPMENT_COLUMNS, ships),
        "diesel_index.csv": _csv(INDEX_COLUMNS, idx),
        "audit.toml": SETTINGS_TOML,
    }
    for s in CARRIERS:
        files[f"contracts/{s.slug}.toml"] = g.texts[s.code]
    return files, g.planted


def write_demo(folder: str | Path, inputs_only: bool = False) -> list[Path]:
    from freight_audit.reports import write_outputs

    root = Path(folder)
    files, _ = inputs()
    written = []
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
        written.append(p)
    if not inputs_only:
        written.extend(write_outputs(root, root / "out"))
    return written
