"""README claims are backed by real output: demo numbers, links, counts, rule table."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

from freight_audit.analysis import summarize
from freight_audit.audit import audit
from freight_audit.demo import PLANTED, REISSUED_PROS
from freight_audit.loader import load_folder
from freight_audit.model import (
    ACCESSORIAL_COLUMNS,
    INDEX_COLUMNS,
    INVOICE_COLUMNS,
    MODES,
    SHIPMENT_COLUMNS,
)
from freight_audit.money import money
from freight_audit.reports import OUTPUTS, story_lines
from freight_audit.rules import RULES, STOPS_RATING
from freight_audit.settings import SETTINGS_TOML

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
FLAT = " ".join(README.split())
STATED_TESTS = 1100
A = audit(load_folder(ROOT / "examples" / "demo"))
S = summarize(A)
T = S.totals
CARD = {c["carrier"]: c for c in S.carriers}
RULE = S.rules


def test_first_line():
    assert README.splitlines()[0] == "# freight-audit"


def test_badge_line_is_second_block():
    badge = README.split("\n\n")[1]
    assert badge.startswith("[![ci](https://github.com/chasebuilds/freight-audit/actions/"
                            "workflows/ci.yml/badge.svg)](https://github.com/chasebuilds/"
                            "freight-audit/actions)")
    assert "python-3.11%2B-blue" in badge and "license-MIT-green" in badge


def test_top_section_order():
    order = ["**Who it's for:**", "**All data in this repository is synthetic.**",
             "**Not legal or accounting advice.**",
             "![Overview of the freight-audit report, light theme](docs/overview-light.png)",
             "![Birch Freight fuel surcharge against its contract, dark theme]"
             "(docs/fuel-dark.png)",
             "[Live example report](https://chasebuilds.github.io/freight-audit/"
             "example-report.html)", "## What it answers"]
    at_ = [README.index(s) for s in order]
    assert at_ == sorted(at_)


def test_who_its_for_names_the_audience():
    who = README.split("**Who it's for:**")[1].split("\n\n")[0].lower()
    assert "logistics finance analysts" in who and "smb controllers" in who


@pytest.mark.parametrize("name", ["overview-light.png", "fuel-dark.png"])
def test_screenshots_exist_and_are_png(name):
    data = (ROOT / "docs" / name).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 20_000


def test_related_repos_line():
    for repo in ("wrvu-prod", "loss-triangle"):
        assert f"https://github.com/chasebuilds/{repo}" in README


def test_demo_scope_line():
    assert f"{T['carriers']} carriers, ship dates {T['first_ship']} to {T['last_ship']}, as " \
        f"of {T['as_of']}" in FLAT


def test_headline_numbers():
    assert f"{T['invoices']:,} invoices billed {money(T['billed'])}" in FLAT
    assert f"{money(T['recoverable'])} of it ({T['recoverable_pct']:.2f}%) is recoverable, on " \
        f"{T['dispute_lines']} dispute lines" in FLAT
    assert f"{T['flagged']} invoices ({T['flagged_pct']}%) have a finding: {T['errors']} " \
        f"errors and {T['warnings']} warnings" in FLAT


def test_every_rule_fires_exactly_planted():
    assert {r: RULE[r]["count"] for r in RULE} == PLANTED
    assert "Every rule fires exactly the number of times the generator planted it" in FLAT


@pytest.mark.parametrize("i", range(3), ids=["fuel", "reissued", "same-pro"])
def test_story_sentences_appear_verbatim(i):
    assert story_lines(S)[i].rstrip(".") in FLAT


def test_birch_share_claim():
    others = sorted(c["error_rate"] for n, c in CARD.items() if n != "Birch Freight")
    birch = CARD["Birch Freight"]["error_rate"]
    assert (f"With it, {birch}% of Birch's invoices have a finding, against {others[0]}% to "
            f"{others[-1]}% for the other three carriers") in FLAT
    fuel = S.story["fuel"]
    assert fuel["after_hits"] < CARD["Birch Freight"]["flagged"]


def test_reissue_window_claim():
    assert f"inside a {T['duplicate_window_days']}-day window" in FLAT
    assert S.story["dupes"]["count"] == REISSUED_PROS


def test_carrier_claims():
    b, a, c = CARD["Birch Freight"], CARD["Alder LTL"], CARD["Cedar Truckload"]
    assert [x["carrier"] for x in S.carriers[:2]] == ["Birch Freight", "Alder LTL"]
    assert f"Birch Freight ({money(b['recoverable'])} recoverable, " \
        f"{b['recoverable_pct']:.2f}% of its billing)" in FLAT
    assert f"Alder LTL ({money(a['recoverable'])}, {a['recoverable_pct']:.2f}%)" in FLAT
    assert max(x["billed"] for x in S.carriers) == c["billed"]
    assert f"Cedar Truckload bills the most ({money(c['billed'])})" in FLAT
    assert f"{c['flagged']} invoices, {money(c['recoverable'])}, mostly linehaul over the " \
        f"contract rate per mile ({money(c['top_issue_recoverable'])})" in FLAT
    assert c["top_issue"] == "FA002"


@pytest.mark.parametrize("rule,phrase", [
    ("FA002", "Linehaul over contract ({n} invoices, {m})"),
    ("FA009", "invoices with no shipment record ({n}, {m})"),
    ("FA007", "billed weight over the shipment weight ({n}, {m})"),
    ("FA008", "class higher than the shipment record ({n}, {m};"),
    ("FA012", "early-payment discounts not taken ({n}, {m})"),
    ("FA013", "totals that do not add up ({n}, {m})"),
])
def test_rule_money_claims(rule, phrase):
    assert phrase.format(n=RULE[rule]["count"], m=money(RULE[rule]["recoverable"])) in FLAT


def test_accessorial_claim():
    rs = ("FA004", "FA005", "FA006")
    n = sum(RULE[r]["count"] for r in rs)
    m = sum(RULE[r]["recoverable"] for r in rs)
    assert f"over price ({n} lines, {money(m)})" in FLAT


def test_one_class_mismatch_costs_nothing():
    assert sum(1 for f in A.findings if f.rule == "FA008" and f.recoverable == 0) == 1
    assert "one sits on a minimum charge and costs nothing" in FLAT


def test_hold_claims():
    c = {r: RULE[r]["count"] for r in RULE}
    assert f"{c['FA010']} invoices are dated before their shipment, {c['FA015']} are dated " \
        f"after the as-of day, {c['FA014']} carry a negative charge line instead of a credit " \
        f"memo, and {c['FA011']} arrived later" in FLAT


def test_test_count_is_stated_and_true():
    assert f"{STATED_TESTS:,}+ tests (the suite collects at least {STATED_TESTS:,})" in README
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p",
                        "no:cacheprovider", str(ROOT / "tests")], capture_output=True, text=True,
                       cwd=ROOT, check=False)
    m = re.search(r"(\d+) tests? collected", r.stdout)
    assert m and int(m.group(1)) >= STATED_TESTS


@pytest.mark.parametrize("rid", list(RULES))
def test_rule_table_matches_rules(rid):
    m = re.search(rf"\| {rid} \| (\w+) \| (.+?) \|", README)
    assert m and m.group(1) == RULES[rid].severity and m.group(2) == RULES[rid].title


def test_rule_range_stated():
    assert "`FA001` to `FA015`" in FLAT


def test_stopping_rules_stated():
    assert ", ".join(f"`{r}`" for r in STOPS_RATING[:2]) + f" and `{STOPS_RATING[2]}` stop" \
        in FLAT


@pytest.mark.parametrize("cmd", ["demo", "check", "report", "rerate", "dispute", "settings",
                                 "rules"])
def test_quickstart_commands_exist(cmd):
    assert f"freight-audit {cmd}" in README


@pytest.mark.parametrize("col", [*INVOICE_COLUMNS, *ACCESSORIAL_COLUMNS, *SHIPMENT_COLUMNS,
                                 *INDEX_COLUMNS, *MODES])
def test_input_section_names_every_column(col):
    section = README.split("## Input")[1].split("## Definitions")[0]
    assert col in section


@pytest.mark.parametrize("key", ["as_of", "tolerance", "weight_tolerance_pct",
                                 "duplicate_window_days"])
def test_settings_keys_are_real(key):
    assert key in README and f"{key} = " in SETTINGS_TOML


@pytest.mark.parametrize("key", ["net_days", "early_pay_pct", "early_pay_days",
                                 "invoice_window_days", "discount_pct", "minimum", "breaks",
                                 "per_mile", "flat", "zone", "effective", "basis",
                                 "requires_request", "price"])
def test_contract_keys_are_real(key):
    text = "".join(p.read_text(encoding="utf-8")
                   for p in (ROOT / "examples" / "demo" / "contracts").glob("*.toml"))
    assert f"`{key}`" in README and f"{key} = " in text


@pytest.mark.parametrize("term", ["re-rate", "weight break", "deficit weight", "audited weight",
                                  "fuel surcharge", "chain", "recoverable", "dispute line",
                                  "error rate", "top issue", "tolerance", "duplicate window"])
def test_definitions_table_has_term(term):
    assert f"| {term} |" in README


@pytest.mark.parametrize("name", OUTPUTS)
def test_output_files_are_named(name):
    assert f"`{name}`" in README and (ROOT / "examples" / "demo" / "out" / name).is_file()


def test_carriers_named_in_readme_are_the_demo_carriers():
    for name in A.contracts:
        assert name in README
