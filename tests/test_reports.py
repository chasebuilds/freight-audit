"""Text, JSON and CSV outputs carry the same numbers as the audit."""

import csv
import io
import json
from datetime import date

import pytest
from helpers import inv, parcel, run, ship

from freight_audit.reports import (
    DISPUTE_COLUMNS,
    FINDING_COLUMNS,
    NOTE,
    RERATE_COLUMNS,
    dispute_csv,
    dispute_rows,
    findings_csv,
    rerate_csv,
    story_lines,
    to_json,
    to_text,
)


def audit_():
    return run([inv("I1", linehaul=25000, fuel=5000), inv("I2", pro="P2", bol="B2"),
                inv("I3", pro="P3", bol="B3", invoiced=date(2026, 3, 1)),
                parcel("Q1", acc=(("ADHD", 1500),))],
               [ship(), ship("P2", "B2"), ship("P3", "B3"), ship("Q1", "BQQ1", 10, 2, "")])


A = audit_()


def rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def test_findings_csv_header_and_rows():
    text = findings_csv(A)
    assert text.splitlines()[0] == ",".join(FINDING_COLUMNS)
    r = rows(text)
    assert [x["rule"] for x in r] == ["FA010", "FA002", "FA004"]  # by invoice date
    assert r[1]["overcharge"] == "34.00" and r[1]["fuel_on_overcharge"] == "6.80"
    assert r[1]["recoverable"] == "40.80"


def test_findings_csv_filters_by_rule():
    assert [x["rule"] for x in rows(findings_csv(A, "FA010"))] == ["FA010"]
    assert rows(findings_csv(A, "FA015")) == []


def test_rerate_csv_has_every_invoice():
    r = rows(rerate_csv(A))
    assert len(r) == 4 and list(r[0]) == list(RERATE_COLUMNS)
    first = next(x for x in r if x["invoice_id"] == "I1")
    assert first["expected_total"] == "259.20" and first["billed_total"] == "300.00"
    assert first["variance"] == "40.80" and first["recoverable"] == "40.80"
    assert first["rules"] == "FA002" and first["status"] == "rated"


def test_rerate_blank_expected_when_not_rated():
    a = run([inv(dest="999")])
    r = rows(rerate_csv(a))[0]
    assert r["expected_total"] == "" and r["variance"] == "" and r["status"] == \
        "lane not in contract"


def test_dispute_only_money_rows():
    r = rows(dispute_csv(A))
    assert list(r[0]) == list(DISPUTE_COLUMNS)
    assert [x["rule"] for x in r] == ["FA002", "FA004"]
    assert all(float(x["dispute_amount"]) > 0 for x in r)
    assert r[0]["contract_file"] == "test.toml" and r[0]["bol"] == "B1"


def test_dispute_sorted_by_carrier_then_invoice():
    keys = [(x[0], x[1]) for x in dispute_rows(A)]
    assert keys == sorted(keys)


def test_dispute_carrier_filter():
    assert {x["carrier"] for x in rows(dispute_csv(A, "Test Parcel"))} == {"Test Parcel"}
    assert rows(dispute_csv(A, "Nobody")) == []


def test_dispute_amount_is_overcharge_plus_fuel():
    for x in rows(dispute_csv(A)):
        assert round(float(x["overcharge"]) + float(x["fuel_on_overcharge"]), 2) == \
            float(x["dispute_amount"])


def test_text_report_sections():
    text = to_text(A)
    for s in ("freight-audit 0.1.0", NOTE, "Carrier scorecards", "By rule",
              "Top lanes by recoverable", "By ship month", "Largest recoveries"):
        assert s in text
    assert "Billed $851.88; recoverable $55.80" in text


def test_text_report_without_story_has_no_story_header():
    assert "What stands out" not in to_text(A)


def test_json_report():
    data = json.loads(to_json(A))
    assert data["tool"] == "freight-audit" and data["money"] == "integer cents"
    assert data["totals"]["recoverable"] == 5580
    assert len(data["findings"]) == 3 and set(data["findings"][0]) == set(FINDING_COLUMNS)
    assert len(data["rules"]) == 15 and "synthetic" in data["note"]


def test_json_is_deterministic():
    assert to_json(audit_()) == to_json(audit_())


@pytest.mark.parametrize("fn", [to_text, to_json, findings_csv, rerate_csv, dispute_csv])
def test_outputs_end_with_newline_and_no_cr(fn):
    text = fn(A)
    assert text.endswith("\n") and "\r" not in text


def test_story_lines_empty_without_story():
    from freight_audit.analysis import summarize

    assert story_lines(summarize(A)) == []


def test_csv_quotes_commas_in_evidence():
    a = run([inv(weight=1500, linehaul=27000, fuel=5400)], [ship()])
    r = rows(findings_csv(a))[0]
    assert r["evidence"].startswith("billed 1,500 lb")


def test_story_line_when_only_some_fuel_is_stale():
    from freight_audit.analysis import Summary

    fu = {"carrier": "X", "change": "2026-04-06", "after_hits": 3, "after_invoices": 5,
          "stale_matches": 2, "overbilled": 1234, "before_hits": 1, "before_invoices": 9}
    line = story_lines(Summary({}, [], {}, [], [], {"fuel": fu, "dupes": None}))[0]
    assert "3 of its 5 invoices shipped since then bill fuel above it, 2 of them at the " \
        "superseded table: $12.34 of fuel over contract. Before the change, 1 of 9" in line
