"""Inputs are read strictly: a bad row stops the run with its file, line and column."""

import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from helpers import CONTRACTS

from freight_audit.demo import write_demo
from freight_audit.loader import (
    InputError,
    attach,
    load_folder,
    parse_accessorials,
    parse_index,
    parse_invoices,
    parse_shipments,
)
from freight_audit.model import INVOICE_COLUMNS, Accessorial

GOOD = {"invoice_id": "I1", "carrier": "Test LTL", "pro_number": "P1", "bol": "B1",
        "ship_date": "2026-03-02", "invoice_date": "2026-03-06", "origin_zip3": "100",
        "dest_zip3": "200", "mode": "LTL", "weight_lb": "1200", "freight_class": "70",
        "linehaul": "216.00", "fuel": "43.20", "total": "259.20", "paid_date": "",
        "paid_amount": ""}


def row(**over):
    r = dict(GOOD)
    r.update(over)
    return r


def test_good_invoice_parses():
    v = parse_invoices([row()], CONTRACTS)[0]
    assert v.invoice_id == "I1" and v.linehaul == 21600 and v.total == 25920
    assert v.ship_date == date(2026, 3, 2) and v.paid_date is None and v.line == 2
    assert v.lane == "100-200"


def test_paid_invoice_parses():
    v = parse_invoices([row(paid_date="2026-03-20", paid_amount="259.20")], CONTRACTS)[0]
    assert v.paid_date == date(2026, 3, 20) and v.paid_amount == 25920


@pytest.mark.parametrize("col,value,msg", [
    ("invoice_id", "", "invoice_id: blank"),
    ("carrier", "Nobody", "no contract for carrier 'Nobody'"),
    ("mode", "rail", "mode must be one of"),
    ("ship_date", "2026-02-30", "ship_date: not a real day"),
    ("invoice_date", "3/6/2026", "invoice_date: not a YYYY-MM-DD"),
    ("origin_zip3", "10", "origin_zip3: not a 3-digit"),
    ("dest_zip3", "2000", "dest_zip3: not a 3-digit"),
    ("weight_lb", "0", "weight_lb: not a whole number"),
    ("weight_lb", "12.5", "weight_lb: not a whole number"),
    ("weight_lb", "-3", "weight_lb: not a whole number"),
    ("freight_class", "72", "not a freight class"),
    ("freight_class", "", "freight_class is required for LTL"),
    ("linehaul", "216.001", "linehaul: not a money amount"),
    ("fuel", "$43.20", "fuel: not a money amount"),
    ("total", "", "total: not a money amount"),
    ("pro_number", " ", "pro_number: blank"),
    ("bol", "", "bol: blank"),
    ("paid_date", "2026-03-20", "paid_date and paid_amount go together"),
    ("paid_amount", "10.00", "paid_date and paid_amount go together"),
])
def test_bad_invoice_fields(col, value, msg):
    with pytest.raises(InputError, match=msg) as e:
        parse_invoices([row(**{col: value})], CONTRACTS)
    assert str(e.value).startswith("invoices.csv:2:")


def test_repeated_invoice_id_names_the_first_line():
    with pytest.raises(InputError, match="invoices.csv:3: invoice_id I1 repeats line 2"):
        parse_invoices([row(), row()], CONTRACTS)


def test_negative_amounts_are_read_not_rejected():
    v = parse_invoices([row(fuel="-1.00", total="215.00")], CONTRACTS)[0]
    assert v.fuel == -100


def test_extra_fields_are_rejected():
    r = row()
    r[None] = ["x"]
    with pytest.raises(InputError, match="more fields than columns"):
        parse_invoices([r], CONTRACTS)


def test_accessorials_parse_and_attach():
    vs = parse_invoices([row(), row(invoice_id="I2", pro_number="P2")], CONTRACTS)
    acc = parse_accessorials([{"invoice_id": "I2", "code": "LFTD", "amount": "50.00"}],
                             {"I1", "I2"})
    out = attach(vs, acc)
    assert out[0].accessorials == ()
    assert out[1].accessorials == (Accessorial("I2", "LFTD", 5000, 2),)
    assert out[1].accessorial_total == 5000 and out[1].line_sum == 21600 + 4320 + 5000


@pytest.mark.parametrize("r,msg", [
    ({"invoice_id": "I9", "code": "LFTD", "amount": "1.00"}, "I9 is not in invoices.csv"),
    ({"invoice_id": "I1", "code": "lftd", "amount": "1.00"}, "2 to 8 capitals"),
    ({"invoice_id": "I1", "code": "A", "amount": "1.00"}, "2 to 8 capitals"),
    ({"invoice_id": "I1", "code": "LFTD", "amount": "x"}, "amount: not a money amount"),
    ({"invoice_id": "I1", "code": "", "amount": "1.00"}, "code: blank"),
])
def test_bad_accessorials(r, msg):
    with pytest.raises(InputError, match=msg):
        parse_accessorials([r], {"I1"})


SHIP = {"pro_number": "P1", "bol": "B1", "weight_lb": "1200", "pieces": "2",
        "freight_class": "70", "delivery_date": "2026-03-04", "accessorials": "LFTD; APPT"}


def test_shipment_parses():
    s = parse_shipments([SHIP])["P1"]
    assert s.requested == frozenset({"LFTD", "APPT"}) and s.pieces == 2
    assert s.delivery_date == date(2026, 3, 4)


def test_shipment_blank_optional_fields():
    s = parse_shipments([dict(SHIP, freight_class="", delivery_date="", accessorials="")])["P1"]
    assert s.freight_class == "" and s.delivery_date is None and s.requested == frozenset()


@pytest.mark.parametrize("col,value,msg", [
    ("pro_number", "", "pro_number: blank"), ("weight_lb", "0", "weight_lb"),
    ("pieces", "0", "pieces"), ("freight_class", "71", "not a freight class"),
    ("accessorials", "LFTD;bad code", "not an accessorial code"),
    ("delivery_date", "soon", "delivery_date"),
])
def test_bad_shipments(col, value, msg):
    with pytest.raises(InputError, match=msg):
        parse_shipments([dict(SHIP, **{col: value})])


def test_repeated_pro_in_shipments():
    with pytest.raises(InputError, match="pro_number P1 repeats line 2"):
        parse_shipments([SHIP, SHIP])


def test_index_parses():
    idx = parse_index([{"week_start": "2026-01-05", "usd_per_gal": "3.912", "series": "S"}])
    assert idx == {date(2026, 1, 5): Decimal("3.912")}


@pytest.mark.parametrize("r,msg", [
    ({"week_start": "2026-01-06", "usd_per_gal": "3.9"}, "is not a Monday"),
    ({"week_start": "2026-01-05", "usd_per_gal": "-3.9"}, "not a decimal"),
    ({"week_start": "x", "usd_per_gal": "3.9"}, "week_start"),
])
def test_bad_index(r, msg):
    with pytest.raises(InputError, match=msg):
        parse_index([r])


def test_index_week_repeats():
    r = {"week_start": "2026-01-05", "usd_per_gal": "3.9"}
    with pytest.raises(InputError, match="repeats"):
        parse_index([r, r])


@pytest.fixture(scope="module")
def demo_inputs(tmp_path_factory):
    d = tmp_path_factory.mktemp("in") / "demo"
    write_demo(d, inputs_only=True)
    return d


def _copy(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst)
    return dst


def test_load_folder_reads_the_demo(demo_inputs):
    ds = load_folder(demo_inputs)
    assert len(ds.invoices) > 2000 and len(ds.contracts) == 4
    assert ds.settings.as_of == date(2026, 8, 15)
    assert sum(len(v.accessorials) for v in ds.invoices) > 100


@pytest.mark.parametrize("name", ["invoices.csv", "accessorials.csv", "shipments.csv",
                                  "diesel_index.csv"])
def test_load_folder_missing_file(demo_inputs, tmp_path, name):
    d = _copy(demo_inputs, tmp_path / "x")
    (d / name).unlink()
    with pytest.raises(InputError, match=f"missing {name}"):
        load_folder(d)


@pytest.mark.parametrize("col", INVOICE_COLUMNS)
def test_load_folder_missing_invoice_column(demo_inputs, tmp_path, col):
    d = _copy(demo_inputs, tmp_path / "x")
    p = d / "invoices.csv"
    lines = p.read_text(encoding="utf-8").splitlines()
    head = lines[0].split(",")
    i = head.index(col)
    p.write_text("\n".join(",".join(c for j, c in enumerate(ln.split(",")) if j != i)
                           for ln in lines[:3]) + "\n", encoding="utf-8")
    with pytest.raises(InputError, match=f"missing column '{col}'"):
        load_folder(d)


def test_load_folder_without_settings_has_no_as_of(demo_inputs, tmp_path):
    d = _copy(demo_inputs, tmp_path / "x")
    (d / "audit.toml").unlink()
    assert load_folder(d).settings.as_of is None


def test_load_folder_reads_a_bom(demo_inputs, tmp_path):
    d = _copy(demo_inputs, tmp_path / "x")
    p = d / "shipments.csv"
    p.write_bytes(b"\xef\xbb\xbf" + p.read_bytes())
    assert len(load_folder(d).shipments) > 2000


def test_load_folder_empty_file(demo_inputs, tmp_path):
    d = _copy(demo_inputs, tmp_path / "x")
    (d / "accessorials.csv").write_text("", encoding="utf-8")
    with pytest.raises(InputError, match="accessorials.csv: empty file"):
        load_folder(d)


def test_load_folder_not_a_folder(tmp_path):
    with pytest.raises(InputError, match="not a folder"):
        load_folder(tmp_path / "nope")
