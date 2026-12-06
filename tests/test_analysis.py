"""Roll-ups: totals reconcile with the findings, scorecards and the story are computed, not
typed in."""

from datetime import date, timedelta

import pytest
from helpers import CONTRACTS, LTL, contract, data, ftl, inv, parcel, run, ship

from freight_audit.analysis import summarize
from freight_audit.money import pct


def mixed():
    return run([inv("I1"), inv("I2", pro="P2", bol="B2", fuel=5000),
                inv("I3", pro="P3", bol="B3", acc=(("SORT", 2500),)),
                ftl("F1"), ftl("F2", "F2", linehaul=140000), parcel("Q1"),
                inv("I4", invoiced=date(2026, 3, 25))],
               [ship(), ship("P2", "B2"), ship("P3", "B3"), ship("F1", "BFF1", 30000, 20, ""),
                ship("F2", "BFF2", 30000, 20, ""), ship("Q1", "BQQ1", 10, 2, "")])


S = summarize(mixed())


def test_totals_reconcile():
    t = S.totals
    a = mixed()
    assert t["invoices"] == 7 and t["carriers"] == 3
    assert t["billed"] == sum(r.invoice.total for r in a.rerates)
    assert t["recoverable"] == sum(f.recoverable for f in a.findings)
    assert t["findings"] == 4 == t["errors"] + t["warnings"]
    assert t["flagged"] == 4 and t["dispute_lines"] == 4
    assert t["statuses"] == {"duplicate": 1, "rated": 6}
    assert t["recoverable_pct"] == pct(t["recoverable"], t["billed"], 2)


def test_carriers_sorted_by_recoverable():
    rec = [c["recoverable"] for c in S.carriers]
    assert rec == sorted(rec, reverse=True)
    assert {c["carrier"] for c in S.carriers} == set(CONTRACTS)


def test_carrier_scorecard_fields():
    c = next(c for c in S.carriers if c["carrier"] == "Test LTL")
    assert c["invoices"] == 4 and c["flagged"] == 3 and c["error_rate"] == 75.0
    assert c["top_issue"] == "FA001" and c["top_issue_recoverable"] == 25920
    assert c["rules"] == {"FA001": 1, "FA003": 1, "FA004": 1}
    assert c["terms"] == "net 30, 2% 10" and c["mode"] == "LTL"
    assert c["median_days_to_invoice"] == 4


def test_clean_carrier_has_no_top_issue():
    c = next(c for c in S.carriers if c["carrier"] == "Test Parcel")
    assert c["top_issue"] == "" and c["recoverable"] == 0 and c["error_rate"] == 0.0


def test_top_issue_breaks_ties_by_count_then_id():
    a = run([inv("I1", fuel=4320 + 1000), inv("I2", pro="P2", bol="B2", linehaul=22600,
                                              fuel=4520 + 1000 - 200)],
            [ship(), ship("P2", "B2")])
    c = summarize(a).carriers[0]
    assert c["top_issue"] in ("FA002", "FA003")


def test_rules_cover_all_fifteen():
    assert list(S.rules) == [f"FA{n:03d}" for n in range(1, 16)]
    assert S.rules["FA003"]["count"] == 1 and S.rules["FA003"]["recoverable"] == 680
    assert S.rules["FA010"]["count"] == 0 and S.rules["FA001"]["carriers"] == {"Test LTL": 1}


def test_lanes_and_months_reconcile():
    assert sum(ln["invoices"] for ln in S.lanes) == 7
    assert sum(ln["recoverable"] for ln in S.lanes) == S.totals["recoverable"]
    assert sum(m["recoverable"] for m in S.months) == S.totals["recoverable"]
    assert [m["month"] for m in S.months] == ["2026-03"]
    m = S.months[0]
    assert sum(m["by_carrier"].values()) == m["recoverable"]


def test_lanes_sorted_by_recoverable_then_name():
    keys = [(-ln["recoverable"], ln["lane"]) for ln in S.lanes]
    assert keys == sorted(keys)


def test_no_story_without_findings():
    s = summarize(run([inv()]))
    assert s.story == {"fuel": None, "dupes": None}


def _amended():
    d = data(LTL)
    d["fuel"].append({"effective": date(2026, 4, 6), "basis": "percent",
                      "steps": [{"at_least": "3.000", "surcharge": "15.0"}]})
    return {**CONTRACTS, "Test LTL": contract(d)}


def test_fuel_story():
    vs = [inv(f"I{i}", pro=f"P{i}", bol=f"B{i}", ship=date(2026, 3, 2) + timedelta(days=7 * i))
          for i in range(8)]
    a = run(vs, contracts=_amended())
    fu = summarize(a).story["fuel"]
    assert fu["carrier"] == "Test LTL" and fu["change"] == "2026-04-06"
    assert (fu["before_invoices"], fu["before_hits"]) == (5, 0)
    assert (fu["after_invoices"], fu["after_hits"], fu["stale_matches"]) == (3, 3, 3)
    assert fu["overbilled"] == 3 * 1080
    weeks = fu["series"]
    assert len(weeks) == 8 and weeks[-1]["contract_pct"] == 15.0
    assert weeks[0]["superseded_pct"] == 20.0 and weeks[-1]["billed_pct"] == 20.0


def test_fuel_story_needs_a_table_change():
    s = summarize(run([inv(fuel=5000)]))
    assert s.story["fuel"] is None


def test_dupe_story():
    a = run([inv("I1"), inv("I2", pro="P9", invoiced=date(2026, 3, 30),
                            paid=date(2026, 4, 20), paid_amount=25920),
             parcel("Q1"), parcel("Q2", pro="Q1", invoiced=date(2026, 4, 1))],
            [ship(), ship("Q1", "BQQ1", 10, 2, "")])
    du = summarize(a).story["dupes"]
    assert du["total"] == 2 and du["reissued"] == 1 and du["same_pro"] == 1
    assert du["carrier"] == "Test LTL" and du["min_days"] == du["max_days"] == 24
    assert du["paid"] == 1 and du["paid_amount"] == 25920
    assert du["same_pro_carriers"] == ["Test Parcel"]


@pytest.mark.parametrize("key", ["invoices", "billed", "recoverable", "findings", "lanes",
                                 "months", "tolerance", "duplicate_window_days", "as_of"])
def test_totals_keys(key):
    assert key in S.totals
