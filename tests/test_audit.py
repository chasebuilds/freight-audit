"""Each rule fires on its case and stays quiet on its near miss; dollars split exactly."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from helpers import (
    CONTRACTS,
    INDEX,
    LTL,
    contract,
    data,
    ftl,
    index,
    inv,
    one,
    parcel,
    rules_of,
    run,
    ship,
    with_settings,
)

from freight_audit.audit import RATED, STATUSES
from freight_audit.money import pct_of
from freight_audit.rating import rate


def only(a):
    assert len(a.findings) == 1, [f.rule for f in a.findings]
    return a.findings[0]


# ------------------------------------------------------------------ clean invoices

@pytest.mark.parametrize("v", [inv(), ftl(), parcel(),
                               ftl("F2", "F2", dest="300", linehaul=150000, fuel=16000),
                               inv(weight=800, linehaul=18000, fuel=3600),
                               inv(weight=300, linehaul=10000, fuel=2000)],
                         ids=["ltl", "ftl", "parcel", "ftl-flat", "ltl-deficit", "ltl-min"])
def test_clean_invoice_has_no_findings(v):
    a = run([v])
    r = a.rerates[0]
    assert a.findings == [] and r.status == RATED
    assert r.expected_total == v.total and r.recoverable == 0


def test_statuses_are_listed():
    assert STATUSES[0] == RATED and len(set(STATUSES)) == len(STATUSES)


# ------------------------------------------------------------------ FA002 rate

def test_fa002_linehaul_over_contract_carries_fuel_on_it():
    f = only(run([inv(linehaul=25000, fuel=5000)]))
    assert f.rule == "FA002" and f.billed == 25000 and f.expected == 21600
    assert (f.overcharge, f.fuel_on, f.recoverable) == (3400, 680, 4080)
    assert "contract 216.00 for class 70, 1,200 lb at 60.00/cwt" in f.evidence


@pytest.mark.parametrize("over,fires", [(50, False), (51, True), (0, False), (-500, False)])
def test_fa002_tolerance(over, fires):
    lh = 21600 + over
    rules = one(inv(linehaul=lh, fuel=pct_of(lh, Decimal(20))))
    assert ("FA002" in rules) is fires


def test_fa002_tolerance_is_a_setting():
    v = inv(linehaul=21700, fuel=4340)
    assert one(v) == ["FA002"]
    assert one(v, settings=with_settings(tolerance=100)) == []


def test_fa002_ftl_per_mile():
    f = only(run([ftl(linehaul=140000)]))
    assert f.rule == "FA002" and f.overcharge == 15000 and f.fuel_on == 0


# ------------------------------------------------------------------ FA003 fuel

def test_fa003_fuel_over_contract():
    f = only(run([inv(fuel=5000)]))
    assert f.rule == "FA003" and f.recoverable == 680 and f.expected == 4320
    assert "diesel 3.500 -> 20.0% (table effective 2026-01-01)" in f.evidence
    assert "superseded" not in f.evidence


def test_fa003_underbilled_fuel_is_not_a_finding():
    a = run([inv(fuel=3000)])
    assert a.findings == [] and a.rerates[0].expected_total == 25920


def test_fa003_uses_the_index_for_the_ship_week():
    idx = dict(INDEX)
    idx[date(2026, 3, 2)] = Decimal("4.200")
    assert one(inv(fuel=5400), idx=idx) == []
    assert one(inv(fuel=5400)) == ["FA003"]


def _amended():
    d = data(LTL)
    d["fuel"].append({"effective": date(2026, 4, 6), "basis": "percent",
                      "steps": [{"at_least": "3.000", "surcharge": "15.0"}]})
    return {**CONTRACTS, "Test LTL": contract(d)}


def test_fa003_stale_table_is_named_in_the_evidence():
    v = inv(ship=date(2026, 4, 6), fuel=4320)
    f = only(run([v], contracts=_amended()))
    assert f.rule == "FA003" and f.expected == 3240 and f.recoverable == 1080
    assert "matches the superseded table effective 2026-01-01" in f.evidence


def test_fa003_old_table_still_applies_before_the_change():
    assert one(inv(ship=date(2026, 4, 5), fuel=4320), contracts=_amended()) == []


def test_fa003_ftl_per_mile():
    f = only(run([ftl(fuel=25000)]))
    assert f.rule == "FA003" and f.recoverable == 5000


# ------------------------------------------------------------------ accessorials

def test_fa004_not_in_contract():
    f = only(run([inv(acc=(("SORT", 3000),))]))
    assert f.rule == "FA004" and f.recoverable == 3000 and f.field == "accessorial:SORT"
    assert "not in the contract (test.toml)" in f.evidence


def test_fa005_not_requested():
    f = only(run([inv(acc=(("LFTD", 5000),))]))
    assert f.rule == "FA005" and f.recoverable == 5000
    assert "requested none" in f.evidence


def test_fa005_quiet_when_requested():
    v = inv(acc=(("LFTD", 5000),))
    assert one(v, ship(requested=("LFTD",))) == []


def test_fa005_names_what_was_requested():
    f = only(run([inv(acc=(("LFTD", 5000),))], [ship(requested=("APPT", "INSD"))]))
    assert "requested APPT, INSD" in f.evidence


def test_fa005_skips_codes_that_need_no_request():
    assert one(inv(acc=(("DETN", 6000),))) == []


@pytest.mark.parametrize("amount,rules", [(6000, ["FA006"]), (5050, []), (5051, ["FA006"]),
                                          (4000, [])])
def test_fa006_over_contract_price(amount, rules):
    assert one(inv(acc=(("LFTD", amount),)), ship(requested=("LFTD",))) == rules


def test_fa006_amount():
    f = only(run([inv(acc=(("DETN", 9000),))]))
    assert f.rule == "FA006" and f.recoverable == 3000 and f.expected == 6000


def test_expected_accessorials_count_allowed_lines_at_contract_price():
    v = inv(acc=(("LFTD", 6000), ("SORT", 1000), ("DETN", 6000)))
    r = run([v], [ship(requested=("LFTD",))]).rerates[0]
    assert r.expected_accessorials == 5000 + 6000
    assert sorted(rules_of(run([v], [ship(requested=("LFTD",))]))) == ["FA004", "FA006"]


# ------------------------------------------------------------------ weight and class

@pytest.mark.parametrize("billed,fires", [(1224, False), (1225, True), (1500, True),
                                          (1200, False), (1100, False)])
def test_fa007_weight_tolerance(billed, fires):
    c = CONTRACTS["Test LTL"]
    lh = rate(c, "100", "200", billed, "70", 2).linehaul
    rules = one(inv(weight=billed, linehaul=lh, fuel=pct_of(lh, Decimal(20))), ship())
    assert ("FA007" in rules) is fires


def test_fa007_amounts():
    f = only(run([inv(weight=1500, linehaul=27000, fuel=5400)], [ship()]))
    assert f.rule == "FA007" and (f.overcharge, f.fuel_on) == (5400, 1080)
    assert "billed 1,500 lb; shipment record 1,200 lb (tolerance 2%)" in f.evidence


def test_fa007_within_tolerance_rates_at_billed_weight():
    r = run([inv(weight=1210, linehaul=21780, fuel=4356)], [ship()]).rerates[0]
    assert r.findings == () and r.expected_linehaul == 21780


def test_fa007_parcel():
    f = only(run([parcel(weight=20, linehaul=2080, fuel=208)],
                 [ship("Q1", "BQQ1", 10, 2, "")]))
    assert f.rule == "FA007" and f.overcharge == 400 and f.fuel_on == 40


def test_fa007_not_for_truckload():
    assert one(ftl(weight=44000), ship("F1", "BFF1", 20000, 20, "")) == []


def test_fa008_class_mismatch():
    f = only(run([inv(cls="85", linehaul=25920, fuel=5184)], [ship(cls="70")]))
    assert f.rule == "FA008" and f.severity == "warning"
    assert (f.overcharge, f.fuel_on) == (4320, 864)


def test_fa008_lower_class_billed_fires_with_nothing_to_recover():
    f = only(run([inv(cls="70")], [ship(cls="85")]))
    assert f.rule == "FA008" and f.recoverable == 0


def test_fa008_blank_shipment_class_trusts_the_invoice():
    assert one(inv(), ship(cls="")) == []


def test_chain_adds_up_to_the_whole_variance():
    # billed: 1500 lb class 85 at 80.00 more than contract, fuel at 20% of the billed linehaul
    v = inv(weight=1500, cls="85", linehaul=32400 + 8000, fuel=8080)
    a = run([v], [ship(weight=1200, cls="70")])
    r = a.rerates[0]
    assert sorted(rules_of(a)) == ["FA002", "FA007", "FA008"]
    assert r.expected_total == 21600 + 4320
    assert r.recoverable == v.total - r.expected_total


@pytest.mark.parametrize("w,cls,extra", [(1300, "85", 0), (1800, "70", 1234), (2500, "85", 99),
                                         (900, "85", 5000), (1250, "70", 777)])
def test_chain_telescopes_for_many_shapes(w, cls, extra):

    lh = rate(CONTRACTS["Test LTL"], "100", "200", w, cls, 2).linehaul + extra
    v = inv(weight=w, cls=cls, linehaul=lh, fuel=pct_of(lh, Decimal(20)))
    r = run([v], [ship(weight=1000, cls="70")]).rerates[0]
    assert r.recoverable == v.total - r.expected_total


# ------------------------------------------------------------------ duplicates

def test_fa001_same_pro_any_distance():
    a = run([inv("I1"), inv("I2", invoiced=date(2026, 5, 30))], [ship()],
            settings=with_settings(duplicate_window_days=0))
    dup = a.rerates[1]
    assert dup.status == "duplicate" and dup.invoice.invoice_id == "I2"
    f = only(a)
    assert f.rule == "FA001" and f.recoverable == 25920 and "same pro P1 as I1" in f.evidence
    assert dup.expected_total == 0


def test_fa001_reissued_pro_same_bol_and_total_within_window():
    a = run([inv("I1"), inv("I2", pro="P9", invoiced=date(2026, 3, 30))], [ship()])
    f = only(a)
    assert f.rule == "FA001" and f.invoice_id == "I2"
    assert "same BOL B1 and total 259.20 as I1 (pro P1), billed 24 days earlier under pro P9" \
        in f.evidence


def test_fa001_outside_window_is_not_a_duplicate():
    a = run([inv("I1"), inv("I2", pro="P9", invoiced=date(2026, 5, 25))], [ship()],
            settings=with_settings(duplicate_window_days=30))
    assert rules_of(a) == ["FA009"]


def test_fa001_same_bol_other_total_is_not_a_duplicate():
    a = run([inv("I1"), inv("I2", pro="P9", acc=(("DETN", 6000),))], [ship()])
    assert rules_of(a) == ["FA009"]


def test_fa001_other_carrier_same_pro_is_not_a_duplicate():
    a = run([inv("I1"), parcel("Q1", pro="P1", bol="BX")],
            [ship(), ship("P1", "B1")])
    assert "FA001" not in rules_of(a)


def test_fa001_order_is_by_invoice_date_then_id():
    a = run([inv("I9", invoiced=date(2026, 3, 5)), inv("I1", invoiced=date(2026, 3, 9))],
            [ship()])
    assert only(a).invoice_id == "I1"


def test_fa001_third_bill_is_caught_against_the_second():
    a = run([inv("I1", invoiced=date(2026, 3, 5)),
             inv("I2", pro="P8", invoiced=date(2026, 3, 20)),
             inv("I3", pro="P9", invoiced=date(2026, 4, 5))], [ship()],
            settings=with_settings(duplicate_window_days=20))
    assert [f.invoice_id for f in a.findings] == ["I2", "I3"]


# ------------------------------------------------------------------ records and dates

def test_fa009_unknown_shipment():
    a = run([inv()], [])
    f = only(a)
    assert f.rule == "FA009" and f.recoverable == 25920
    assert a.rerates[0].status == "no shipment record" and a.rerates[0].expected_total == 0


def test_fa010_ship_after_invoice():
    f = only(run([inv(invoiced=date(2026, 3, 1))]))
    assert f.rule == "FA010" and f.recoverable == 0


@pytest.mark.parametrize("days,fires", [(90, False), (91, True), (200, True)])
def test_fa011_late_invoice(days, fires):
    v = inv(invoiced=date(2026, 1, 5) + timedelta(days=days), ship=date(2026, 1, 5))
    assert ("FA011" in one(v)) is fires


def test_fa011_window_is_per_contract():
    v = ftl(ship=date(2026, 1, 5), invoiced=date(2026, 3, 10))
    assert one(v) == ["FA011"]


@pytest.mark.parametrize("paid_days,amount,rules", [
    (5, 25920, ["FA012"]), (10, 25920, ["FA012"]), (11, 25920, []), (5, 25402, []),
    (5, 25452, []), (5, 25453, ["FA012"]), (0, 25920, ["FA012"]),
])
def test_fa012_early_pay(paid_days, amount, rules):
    v = inv(paid=date(2026, 3, 6) + timedelta(days=paid_days), paid_amount=amount)
    assert one(v) == rules


def test_fa012_amount_and_evidence():
    f = only(run([inv(paid=date(2026, 3, 10), paid_amount=25920)]))
    assert f.recoverable == 518 and f.expected == 25402
    assert "terms allow 2% off within 10 days (5.18)" in f.evidence


def test_fa012_needs_terms():
    assert one(ftl(paid=date(2026, 3, 7), paid_amount=145000)) == []


def test_fa013_total_over_lines():
    f = only(run([inv(total=26920)]))
    assert f.rule == "FA013" and f.recoverable == 1000
    assert "lines sum to 259.20" in f.evidence


def test_fa013_total_under_lines_recovers_nothing():
    f = only(run([inv(total=25000)]))
    assert f.rule == "FA013" and f.recoverable == 0


def test_fa014_negative_accessorial_skips_line_checks():
    a = run([inv(acc=(("LFTD", -5000),))])
    f = only(a)
    assert f.rule == "FA014" and f.field == "accessorial:LFTD" and f.recoverable == 0
    assert a.rerates[0].expected_accessorials == 0


@pytest.mark.parametrize("over,field", [({"fuel": -100}, "fuel"),
                                        ({"linehaul": -100, "fuel": 0}, "linehaul")])
def test_fa014_negative_charge_lines(over, field):
    assert "FA014" in one(inv(**over))
    assert any(f.field == field for f in run([inv(**over)]).findings if f.rule == "FA014")


def test_fa014_negative_total():
    a = run([inv(linehaul=0, fuel=0, total=-5)])
    assert sorted(rules_of(a)) == ["FA013", "FA014"]


@pytest.mark.parametrize("v,field", [
    (inv(ship=date(2026, 7, 1), invoiced=date(2026, 8, 20)), "invoice_date"),
    (inv(ship=date(2026, 8, 16), invoiced=date(2026, 8, 18)), "ship_date"),
])
def test_fa015_future(v, field):
    a = run([v], settings=with_settings(as_of=date(2026, 8, 15)))
    f = only(a)
    assert f.rule == "FA015" and f.field == field and a.rerates[0].status == "future-dated"


def test_fa015_needs_as_of():
    assert one(inv(invoiced=date(2030, 1, 1), ship=date(2029, 12, 28))) == []


def test_fa015_on_the_as_of_day_is_fine():
    assert one(inv(ship=date(2026, 7, 1), invoiced=date(2026, 8, 15)), settings=with_settings(
        as_of=date(2026, 8, 15))) == []


# ------------------------------------------------------------------ not rated

@pytest.mark.parametrize("v,status", [
    (inv(mode="FTL"), "mode not in contract"),
    (inv(dest="999"), "lane not in contract"),
    (inv(cls="50"), "class not in contract"),
    (inv(ship=date(2025, 12, 29), invoiced=date(2026, 1, 2)), "no fuel table for date"),
])
def test_not_rated_statuses(v, status):
    r = run([v], [ship(cls=v.freight_class)]).rerates[0]
    assert r.status == status and r.expected_total is None and r.findings == ()


def test_no_diesel_index_for_week():
    r = run([inv()], idx=index()).rerates[0]
    assert r.status == RATED
    r = run([inv()], idx={}).rerates[0]
    assert r.status == "no diesel index for week"


def test_structure_findings_survive_when_not_rated():
    r = run([inv(dest="999", total=1)]).rerates[0]
    assert r.status == "lane not in contract" and r.rules == ("FA013",)


def test_findings_are_sorted_by_rule_within_an_invoice():
    v = inv(linehaul=25000, fuel=6000, acc=(("SORT", 100),), total=99999)
    rr = [f.rule for f in run([v]).findings]
    assert rr == sorted(rr) and set(rr) == {"FA002", "FA003", "FA004", "FA013"}


# ------------------------------------------------------------------ no dollar counted twice

def test_chain_never_claims_more_than_was_billed():
    # billed 1,200 lb but under the contract at that weight; shipment is 600 lb
    v = inv(weight=1200, linehaul=15000, fuel=3000)
    a = run([v], [ship(weight=600)])
    f = only(a)
    assert f.rule == "FA007" and (f.overcharge, f.fuel_on) == (600, 120)
    assert a.rerates[0].recoverable == v.total - a.rerates[0].expected_total


@pytest.mark.parametrize("pro,rule", [("P1", "FA001"), ("PX", "FA009")])
def test_total_over_lines_is_not_counted_again_when_the_invoice_is_recovered(pro, rule):
    first = inv("I1", invoiced=date(2026, 3, 5))
    second = inv("I2", pro=pro, bol="B2", invoiced=date(2026, 3, 9), total=25920 + 5000)
    r = run([first, second], [ship()]).rerates[1]
    assert sorted(r.rules) == sorted([rule, "FA013"])
    assert r.recoverable == second.total
    assert "recovered in full under " + rule in next(
        f.evidence for f in r.findings if f.rule == "FA013")


def test_fa012_discount_is_on_the_amount_not_in_dispute():
    v = inv(linehaul=25000, fuel=5000, paid=date(2026, 3, 8), paid_amount=30000)
    a = run([v])
    by = {f.rule: f for f in a.findings}
    assert by["FA002"].recoverable == 4080
    assert by["FA012"].recoverable == pct_of(30000 - 4080, Decimal(2)) == 518
    assert "on the 259.20 not in dispute" in by["FA012"].evidence
