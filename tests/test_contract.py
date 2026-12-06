"""Contracts load strictly: decimals as strings, one table per effective date, lanes once."""

from datetime import date
from decimal import Decimal

import pytest
from helpers import FTL, LTL, PARCEL, contract, data

from freight_audit.contract import ContractError, FuelTable, load_contract, load_contracts


def test_ltl_contract_loads():
    c = contract(LTL)
    assert c.mode == "LTL" and c.carrier == "Test LTL" and c.breaks == (0, 500, 1000)
    assert c.discount_pct == Decimal(70) and c.minimum == 10000
    assert c.ltl_lanes[("100", "200")].rates["70"] == (Decimal(100), Decimal(80), Decimal(60))
    assert c.accessorials["LFTD"].price == 5000 and c.accessorials["LFTD"].requires_request
    assert not c.accessorials["DETN"].requires_request
    assert c.early_pay_pct == Decimal(2) and c.early_pay_days == 10


def test_ftl_contract_loads():
    c = contract(FTL)
    assert c.ftl_lanes[("100", "200")].per_mile == Decimal("2.50")
    assert c.ftl_lanes[("100", "300")].flat == 150000
    assert c.discount_pct == 0 and c.fuel[0].basis == "per_mile"


def test_parcel_contract_loads():
    c = contract(PARCEL)
    assert c.parcel_zones[("100", "200")] == "2"
    assert c.zone_rates["2"].per_piece == Decimal(8)


@pytest.mark.parametrize("base", [LTL, FTL, PARCEL], ids=["ltl", "ftl", "parcel"])
def test_has_lane(base):
    c = contract(base)
    assert c.has_lane("100", "200") and not c.has_lane("200", "100")


def _bad(base, msg, **over):
    with pytest.raises(ContractError, match=msg):
        contract(base, **over)


def test_rejects_unknown_mode():
    _bad(LTL, "mode must be one of", mode="rail")


def test_rejects_blank_carrier():
    _bad(LTL, "carrier must be a name", carrier=" ")


def test_rejects_missing_terms():
    d = data(LTL)
    del d["terms"]
    with pytest.raises(ContractError, match="missing terms"):
        contract(d)


def test_rejects_float_rates():
    d = data(LTL)
    d["ltl"]["discount_pct"] = 70.0
    with pytest.raises(ContractError, match="quoted decimal string, not a float"):
        contract(d)


def test_rejects_unquoted_minimum():
    d = data(LTL)
    d["ltl"]["minimum"] = 100
    with pytest.raises(ContractError, match="quoted amount"):
        contract(d)


@pytest.mark.parametrize("disc", ["100", "150"])
def test_rejects_discount_of_100_or_more(disc):
    d = data(LTL)
    d["ltl"]["discount_pct"] = disc
    with pytest.raises(ContractError, match="below 100"):
        contract(d)


def test_rejects_negative_minimum():
    d = data(LTL)
    d["ltl"]["minimum"] = "-1.00"
    with pytest.raises(ContractError, match="must not be negative"):
        contract(d)


@pytest.mark.parametrize("breaks", [[], [500, 1000], [0, 1000, 500], [0, 0, 500],
                                    [0, "500", 1000]])
def test_rejects_bad_breaks(breaks):
    d = data(LTL)
    d["ltl"]["breaks"] = breaks
    with pytest.raises(ContractError, match="breaks"):
        contract(d)


def test_rejects_rate_row_of_wrong_length():
    d = data(LTL)
    d["ltl"]["lanes"][0]["rates"]["70"] = ["1.00", "2.00"]
    with pytest.raises(ContractError, match="one rate per break"):
        contract(d)


def test_rejects_unknown_freight_class():
    d = data(LTL)
    d["ltl"]["lanes"][0]["rates"]["72"] = ["1.00", "2.00", "3.00"]
    with pytest.raises(ContractError, match="not a freight class"):
        contract(d)


@pytest.mark.parametrize("zip3", ["10", "1000", "abc", 100])
def test_rejects_bad_zip3(zip3):
    d = data(LTL)
    d["ltl"]["lanes"][0]["origin"] = zip3
    with pytest.raises(ContractError, match="3-digit zip"):
        contract(d)


def test_rejects_repeated_lane():
    d = data(LTL)
    d["ltl"]["lanes"].append(d["ltl"]["lanes"][0])
    with pytest.raises(ContractError, match="repeats lane 100-200"):
        contract(d)


def test_rejects_no_lanes():
    d = data(LTL)
    d["ltl"]["lanes"] = []
    with pytest.raises(ContractError, match="at least one lane"):
        contract(d)


@pytest.mark.parametrize("lane", [
    {"origin": "100", "dest": "200", "miles": 5},
    {"origin": "100", "dest": "200", "miles": 5, "per_mile": "1.00", "flat": "10.00"},
])
def test_ftl_lane_needs_exactly_one_price(lane):
    d = data(FTL)
    d["ftl"]["lanes"] = [lane]
    with pytest.raises(ContractError, match="exactly one of per_mile or flat"):
        contract(d)


def test_ftl_lane_needs_positive_miles():
    d = data(FTL)
    d["ftl"]["lanes"][0]["miles"] = 0
    with pytest.raises(ContractError, match="miles must be a whole number >= 1"):
        contract(d)


def test_parcel_lane_zone_needs_a_rate():
    d = data(PARCEL)
    d["parcel"]["lanes"][0]["zone"] = "9"
    with pytest.raises(ContractError, match="zone 9 with no rate"):
        contract(d)


def test_fuel_basis_must_match_mode():
    d = data(FTL)
    d["fuel"][0]["basis"] = "percent"
    with pytest.raises(ContractError, match="basis must be 'per_mile' for FTL"):
        contract(d)


def test_fuel_needs_a_table():
    _bad(LTL, "at least one", fuel=[])


def test_fuel_steps_must_rise():
    d = data(LTL)
    d["fuel"][0]["steps"].reverse()
    with pytest.raises(ContractError, match="rise strictly"):
        contract(d)


def test_fuel_steps_not_empty():
    d = data(LTL)
    d["fuel"][0]["steps"] = []
    with pytest.raises(ContractError, match="steps is empty"):
        contract(d)


def test_fuel_tables_need_distinct_dates():
    d = data(LTL)
    d["fuel"].append(dict(d["fuel"][0]))
    with pytest.raises(ContractError, match="share an effective date"):
        contract(d)


def test_fuel_effective_must_be_a_date():
    d = data(LTL)
    d["fuel"][0]["effective"] = "2026-01-01"
    with pytest.raises(ContractError, match="TOML date"):
        contract(d)


def test_accessorial_price_required():
    d = data(LTL)
    del d["accessorials"]["LFTD"]["price"]
    with pytest.raises(ContractError, match="missing accessorials.LFTD.price"):
        contract(d)


def test_terms_need_window():
    d = data(LTL)
    del d["terms"]["invoice_window_days"]
    with pytest.raises(ContractError, match="invoice_window_days"):
        contract(d)


@pytest.mark.parametrize("v", [-1, True, "10", 1.5])
def test_terms_whole_numbers(v):
    d = data(LTL)
    d["terms"]["early_pay_days"] = v
    with pytest.raises(ContractError, match="whole number"):
        contract(d)


def _table(*steps):
    return FuelTable(date(2026, 1, 1), "percent",
                     tuple((Decimal(a), Decimal(v)) for a, v in steps))


@pytest.mark.parametrize("price,value", [
    ("2.999", "0"), ("3.000", "20"), ("3.999", "20"), ("4.000", "25"), ("9.000", "25"),
])
def test_fuel_value_for_steps(price, value):
    t = _table(("3.000", "20"), ("4.000", "25"))
    assert t.value_for(Decimal(price)) == Decimal(value)


def test_fuel_table_by_ship_date():
    d = data(LTL)
    d["fuel"].append({"effective": date(2026, 4, 6), "basis": "percent",
                      "steps": [{"at_least": "3.000", "surcharge": "15.0"}]})
    c = contract(d)
    assert c.fuel_table(date(2025, 12, 31)) is None
    assert c.fuel_table(date(2026, 4, 5)).effective == date(2026, 1, 1)
    assert c.fuel_table(date(2026, 4, 6)).effective == date(2026, 4, 6)
    assert c.fuel_table(date(2026, 9, 1)).effective == date(2026, 4, 6)


def test_fuel_tables_sorted_whatever_the_file_order():
    d = data(LTL)
    d["fuel"].insert(0, {"effective": date(2026, 6, 1), "basis": "percent",
                         "steps": [{"at_least": "3.000", "surcharge": "1.0"}]})
    assert [t.effective for t in contract(d).fuel] == [date(2026, 1, 1), date(2026, 6, 1)]


TOML = """carrier = "File LTL"
mode = "LTL"
effective = 2026-01-01
[terms]
net_days = 30
invoice_window_days = 90
[ltl]
minimum = "10.00"
breaks = [0]
[[ltl.lanes]]
origin = "100"
dest = "200"
[ltl.lanes.rates]
"70" = ["1.00"]
[[fuel]]
effective = 2026-01-01
basis = "percent"
steps = [{ at_least = "1.000", surcharge = "1.0" }]
"""


def test_load_contract_from_file(tmp_path):
    p = tmp_path / "file.toml"
    p.write_text(TOML, encoding="utf-8")
    c = load_contract(p)
    assert c.source == "file.toml" and c.carrier == "File LTL" and c.discount_pct == 0


def test_load_contract_bad_toml(tmp_path):
    p = tmp_path / "bad.toml"
    p.write_text("carrier = ", encoding="utf-8")
    with pytest.raises(ContractError, match="bad.toml: not valid TOML"):
        load_contract(p)


def test_load_contracts_rejects_two_for_one_carrier(tmp_path):
    (tmp_path / "a.toml").write_text(TOML, encoding="utf-8")
    (tmp_path / "b.toml").write_text(TOML, encoding="utf-8")
    with pytest.raises(ContractError, match="second contract for 'File LTL'"):
        load_contracts(tmp_path)


def test_load_contracts_needs_files(tmp_path):
    with pytest.raises(ContractError, match="no contract files"):
        load_contracts(tmp_path)


def test_load_contracts_keys_by_carrier(tmp_path):
    (tmp_path / "a.toml").write_text(TOML, encoding="utf-8")
    (tmp_path / "b.toml").write_text(TOML.replace("File LTL", "Other"), encoding="utf-8")
    assert sorted(load_contracts(tmp_path)) == ["File LTL", "Other"]
