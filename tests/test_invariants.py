"""Accounting invariants over the committed demo, checked carrier by carrier."""

from pathlib import Path

import pytest

from freight_audit.analysis import summarize
from freight_audit.audit import RATED, audit
from freight_audit.loader import load_folder
from freight_audit.rules import STOPS_RATING

ROOT = Path(__file__).resolve().parents[1]
A = audit(load_folder(ROOT / "examples" / "demo"))
S = summarize(A)
CARRIERS = sorted(A.contracts)


def mine(c):
    return [r for r in A.rerates if r.invoice.carrier == c]


@pytest.mark.parametrize("c", CARRIERS)
def test_recoverable_is_never_negative(c):
    assert all(f.overcharge >= 0 and f.fuel_on >= 0 for r in mine(c) for f in r.findings)


@pytest.mark.parametrize("c", CARRIERS)
def test_invoice_recoverable_is_its_findings(c):
    for r in mine(c):
        assert r.recoverable == sum(f.recoverable for f in r.findings)


@pytest.mark.parametrize("c", CARRIERS)
def test_recoverable_never_exceeds_billed(c):
    assert all(r.recoverable <= r.invoice.total for r in mine(c))


@pytest.mark.parametrize("c", CARRIERS)
def test_clean_rated_invoices_match_the_contract(c):
    for r in mine(c):
        if r.status == RATED and not r.findings:
            assert abs(r.invoice.total - r.expected_total) <= A.settings.tolerance


@pytest.mark.parametrize("c", CARRIERS)
def test_rated_overbilled_invoices_split_exactly(c):
    for r in mine(c):
        if r.status != RATED or r.invoice.line_sum != r.invoice.total:
            continue
        if any(f.rule in ("FA008", "FA014") for f in r.findings):
            continue
        if r.invoice.total > r.expected_total + A.settings.tolerance:
            assert r.recoverable == r.invoice.total - r.expected_total, r.invoice.invoice_id


@pytest.mark.parametrize("c", CARRIERS)
def test_stopping_rules_leave_no_rating_findings(c):
    for r in mine(c):
        if any(f.rule in STOPS_RATING for f in r.findings):
            assert r.status != RATED
            assert not {"FA002", "FA003", "FA004", "FA005", "FA006", "FA007",
                        "FA008"} & set(r.rules)


@pytest.mark.parametrize("c", CARRIERS)
def test_scorecard_matches_rerates(c):
    card = next(x for x in S.carriers if x["carrier"] == c)
    rr = mine(c)
    assert card["invoices"] == len(rr)
    assert card["billed"] == sum(r.invoice.total for r in rr)
    assert card["recoverable"] == sum(r.recoverable for r in rr)
    assert card["flagged"] == sum(1 for r in rr if r.findings)


@pytest.mark.parametrize("c", CARRIERS)
def test_mode_rules_respect_the_mode(c):
    mode = A.contracts[c].mode
    rules = {f.rule for r in mine(c) for f in r.findings}
    if mode != "LTL":
        assert "FA008" not in rules
    if mode == "FTL":
        assert "FA007" not in rules


@pytest.mark.parametrize("c", CARRIERS)
def test_every_finding_has_evidence(c):
    for r in mine(c):
        for f in r.findings:
            assert len(f.evidence) > 20 and f.carrier == c


@pytest.mark.parametrize("month", [m["month"] for m in S.months])
def test_month_by_carrier_adds_up(month):
    m = next(x for x in S.months if x["month"] == month)
    assert sum(m["by_carrier"].values()) == m["recoverable"]


def test_rules_total_is_the_grand_total():
    assert sum(r["recoverable"] for r in S.rules.values()) == S.totals["recoverable"]
    assert sum(c["recoverable"] for c in S.carriers) == S.totals["recoverable"]
    assert sum(ln["recoverable"] for ln in S.lanes) == S.totals["recoverable"]
