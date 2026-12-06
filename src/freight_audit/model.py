"""Records read from the three CSV files. Money is integer cents, weight whole pounds."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

INVOICE_COLUMNS = ("invoice_id", "carrier", "pro_number", "bol", "ship_date", "invoice_date",
                   "origin_zip3", "dest_zip3", "mode", "weight_lb", "freight_class", "linehaul",
                   "fuel", "total", "paid_date", "paid_amount")
ACCESSORIAL_COLUMNS = ("invoice_id", "code", "amount")
SHIPMENT_COLUMNS = ("pro_number", "bol", "weight_lb", "pieces", "freight_class",
                    "delivery_date", "accessorials")
INDEX_COLUMNS = ("week_start", "usd_per_gal", "series")
MODES = ("LTL", "FTL", "parcel")
FREIGHT_CLASSES = ("50", "55", "60", "65", "70", "77.5", "85", "92.5", "100", "110", "125",
                   "150", "175", "200", "250", "300", "400", "500")


@dataclass(frozen=True)
class Accessorial:
    invoice_id: str
    code: str
    amount: int
    line: int


@dataclass(frozen=True)
class Invoice:
    invoice_id: str
    carrier: str
    pro_number: str
    bol: str
    ship_date: date
    invoice_date: date
    origin: str
    dest: str
    mode: str
    weight_lb: int
    freight_class: str
    linehaul: int
    fuel: int
    total: int
    paid_date: date | None
    paid_amount: int | None
    line: int
    accessorials: tuple[Accessorial, ...] = ()

    @property
    def lane(self) -> str:
        return f"{self.origin}-{self.dest}"

    @property
    def accessorial_total(self) -> int:
        return sum(a.amount for a in self.accessorials)

    @property
    def line_sum(self) -> int:
        return self.linehaul + self.fuel + self.accessorial_total


@dataclass(frozen=True)
class Shipment:
    pro_number: str
    bol: str
    weight_lb: int
    pieces: int
    freight_class: str
    delivery_date: date | None
    requested: frozenset[str]
    line: int
