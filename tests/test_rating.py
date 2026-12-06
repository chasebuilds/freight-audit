"""Re-rating by hand-worked examples: weight breaks, deficit weight, discount, minimums, fuel."""

from datetime import date
from decimal import Decimal

import pytest
from helpers import FTL, LTL, PARCEL, contract, data

from freight_audit.rating import (
    fuel_basis,
    fuel_charge,
    ltl_gross,
    rate,
    rate_ftl,
    rate_ltl,
    rate_parcel,
    superseded_match,
)

BREAKS = (0, 500, 1000)
RATES = (Decimal(100), Decimal(80), Decimal(60))
C = contract(LTL)


@pytest.mark.parametrize("weight,gross,idx,charged", [
    (100, "100", 0, 100),    # 1 cwt at 100
    (300, "300", 0, 300),    # 3 cwt at 100; 500 at 80 = 400 is dearer
    (400, "400", 0, 400),    # tie with 500 lb at 80: keep the actual weight
    (450, "400", 1, 500),    # 450 at 100 = 450, deficit 500 at 80 = 400
    (500, "400", 1, 500),    # exactly on the break
    (700, "560", 1, 700),    # 7 cwt at 80
    (750, "600", 1, 750),    # 600 ties the 1000 lb deficit
    (800, "600", 2, 1000),   # 640 at 80, deficit 1000 at 60 = 600
    (999, "600", 2, 1000),
    (1000, "600", 2, 1000),
    (1200, "720", 2, 1200),
    (5000, "3000", 2, 5000),
])
def test_ltl_gross_weight_breaks_and_deficit(weight, gross, idx, charged):
    g, i, ch = ltl_gross(BREAKS, RATES, weight)
    assert (g, i, ch) == (Decimal(gross), idx, charged)


def test_ltl_gross_never_beats_a_cheaper_higher_break():
    for w in range(1, 3000, 37):
        g, _, _ = ltl_gross(BREAKS, RATES, w)
        for j, b in enumerate(BREAKS):
            if b > w:
                assert g <= RATES[j] * b / 100


@pytest.mark.parametrize("weight,cls,cents", [
    (1200, "70", 21600),   # 720 x 30%
    (800, "70", 18000),    # deficit 600 x 30%
    (300, "70", 10000),    # 90.00 is under the 100.00 minimum
    (1200, "85", 25920),   # 72 x 12 = 864 x 30%
    (2000, "85", 43200),
])
def test_rate_ltl(weight, cls, cents):
    assert rate_ltl(C, "100", "200", weight, cls).linehaul == cents


def test_rate_ltl_basis_names_the_break_discount_and_minimum():
    assert "class 70, 1,200 lb at 60.00/cwt (1,000 lb break), 70% discount" in \
        rate_ltl(C, "100", "200", 1200, "70").basis
    assert "rated as 1,000 lb" in rate_ltl(C, "100", "200", 800, "70").basis
    assert rate_ltl(C, "100", "200", 300, "70").basis.endswith("minimum charge")


@pytest.mark.parametrize("o,d,cls", [("100", "999", "70"), ("100", "200", "50"),
                                     ("200", "100", "70")])
def test_rate_ltl_unknown_lane_or_class_is_none(o, d, cls):
    assert rate_ltl(C, o, d, 1000, cls) is None


def test_rate_ltl_rounds_half_up_once():
    d = data(LTL)
    d["ltl"]["discount_pct"] = "0"
    d["ltl"]["minimum"] = "0.00"
    d["ltl"]["lanes"][0]["rates"]["70"] = ["0.005", "0.005", "0.005"]
    assert rate_ltl(contract(d), "100", "200", 100, "70").linehaul == 1  # 0.005 -> 0.01


F = contract(FTL)


@pytest.mark.parametrize("dest,cents", [("200", 125000), ("300", 150000), ("400", 90000)])
def test_rate_ftl(dest, cents):
    assert rate_ftl(F, "100", dest).linehaul == cents


def test_rate_ftl_basis():
    assert rate_ftl(F, "100", "200").basis == "500 mi at 2.50/mi"
    assert rate_ftl(F, "100", "300").basis == "flat lane rate 1,500.00"
    assert rate_ftl(F, "100", "400").basis.endswith("minimum charge")
    assert rate_ftl(F, "100", "999") is None


def test_rate_ftl_ignores_weight_and_class():
    assert rate(F, "100", "200", 1, "", 1) == rate(F, "100", "200", 44000, "", 26)


P = contract(PARCEL)


@pytest.mark.parametrize("weight,pieces,cents", [
    (10, 2, 1680),   # (16 + 5) x 80%
    (1, 1, 900),     # 8.50 x 80% = 6.80 -> minimum 9.00
    (40, 3, 3520),   # (24 + 20) x 80%
])
def test_rate_parcel(weight, pieces, cents):
    assert rate_parcel(P, "100", "200", weight, pieces).linehaul == cents


def test_rate_parcel_unknown_lane():
    assert rate_parcel(P, "100", "999", 5, 1) is None
    assert "zone 2, 2 pc" in rate_parcel(P, "100", "200", 10, 2).basis


@pytest.mark.parametrize("c,mode", [(C, "LTL"), (F, "FTL"), (P, "parcel")])
def test_rate_dispatches_on_mode(c, mode):
    assert c.mode == mode and rate(c, "100", "200", 1200, "70", 2) is not None


@pytest.mark.parametrize("price,lh,cents", [
    ("3.500", 21600, 4320), ("4.100", 21600, 5400), ("2.000", 21600, 0), ("3.500", 1, 0),
    ("3.500", 3, 1),
])
def test_fuel_percent(price, lh, cents):
    assert fuel_charge(C, C.fuel[0], Decimal(price), lh, "100", "200") == cents


@pytest.mark.parametrize("dest,cents", [("200", 20000), ("300", 16000), ("400", 4000)])
def test_fuel_per_mile_uses_lane_miles_not_linehaul(dest, cents):
    assert fuel_charge(F, F.fuel[0], Decimal("3.5"), 999999, "100", dest) == cents


def test_fuel_basis_text():
    assert fuel_basis(C.fuel[0], Decimal("3.912")) == \
        "diesel 3.912 -> 20.0% (table effective 2026-01-01)"
    assert fuel_basis(F.fuel[0], Decimal("3.1")).startswith("diesel 3.1 -> 0.40/mi")


def _two_tables():
    d = data(LTL)
    d["fuel"].append({"effective": date(2026, 4, 6), "basis": "percent",
                      "steps": [{"at_least": "3.000", "surcharge": "15.0"}]})
    return contract(d)


def test_superseded_match_finds_the_old_table():
    c = _two_tables()
    old = superseded_match(c, date(2026, 5, 1), Decimal("3.5"), 21600, 4320, "100", "200")
    assert old is not None and old.effective == date(2026, 1, 1)


def test_superseded_match_none_when_amount_differs():
    c = _two_tables()
    assert superseded_match(c, date(2026, 5, 1), Decimal("3.5"), 21600, 4321, "100",
                            "200") is None


def test_superseded_match_never_uses_a_later_table():
    c = _two_tables()
    assert superseded_match(c, date(2026, 2, 1), Decimal("3.5"), 21600, 3240, "100",
                            "200") is None


def test_superseded_match_needs_more_than_one_table():
    assert superseded_match(C, date(2026, 5, 1), Decimal("3.5"), 21600, 4320, "100",
                            "200") is None
