"""The committed examples are exactly what the generator writes, byte for byte."""

import csv
import json
from pathlib import Path

import pytest

from freight_audit.cli import main
from freight_audit.demo import PLANTED
from freight_audit.reports import OUTPUTS

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples" / "demo"
COMMITTED = sorted(p.relative_to(EX).as_posix() for p in EX.rglob("*") if p.is_file())


def test_expected_files_are_committed():
    assert COMMITTED == sorted([
        "accessorials.csv", "audit.toml", "contracts/alder-ltl.toml",
        "contracts/birch-freight.toml", "contracts/cedar-truckload.toml",
        "contracts/dogwood-parcel.toml", "diesel_index.csv", "invoices.csv", "shipments.csv",
        *(f"out/{n}" for n in OUTPUTS)])


@pytest.fixture(scope="module")
def fresh(tmp_path_factory):
    d = tmp_path_factory.mktemp("fresh") / "demo"
    assert main(["demo", str(d)]) == 0
    return d


@pytest.mark.parametrize("name", COMMITTED)
def test_committed_file_matches_regenerated_bytes(fresh, name):
    assert (EX / name).read_bytes() == (fresh / name).read_bytes()


@pytest.mark.parametrize("name", COMMITTED)
def test_no_carriage_returns_in_committed_files(name):
    assert b"\r" not in (EX / name).read_bytes()


@pytest.mark.parametrize("name", COMMITTED)
def test_committed_files_end_with_newline(name):
    assert (EX / name).read_bytes().endswith(b"\n")


def test_docs_report_is_the_demo_report():
    assert (ROOT / "docs" / "example-report.html").read_bytes() == (
        EX / "out" / "report.html").read_bytes()


def test_report_json_matches_planted():
    data = json.loads((EX / "out" / "report.json").read_text(encoding="utf-8"))
    assert data["totals"]["findings"] == sum(PLANTED.values())
    assert {r: v["count"] for r, v in data["rules"].items()} == PLANTED
    assert data["tool"] == "freight-audit" and "synthetic" in data["note"]
    assert data["story"]["fuel"]["carrier"] == "Birch Freight"


def _csv(name):
    with (EX / "out" / name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_findings_csv_lists_every_finding():
    rows = _csv("findings.csv")
    assert len(rows) == sum(PLANTED.values())
    assert {r["rule"] for r in rows} == {f"FA{n:03d}" for n in range(1, 16)}


def test_dispute_csv_is_the_findings_with_money():
    money = [r for r in _csv("findings.csv") if float(r["recoverable"]) > 0]
    disputes = _csv("dispute.csv")
    assert len(disputes) == len(money)
    assert round(sum(float(r["dispute_amount"]) for r in disputes), 2) == round(
        sum(float(r["recoverable"]) for r in money), 2)


def test_rerate_csv_has_every_invoice():
    with (EX / "invoices.csv").open(encoding="utf-8", newline="") as fh:
        ids = [r["invoice_id"] for r in csv.DictReader(fh)]
    assert sorted(r["invoice_id"] for r in _csv("rerate.csv")) == sorted(ids)


def test_check_on_committed_inputs_matches_findings_csv(capsys):
    assert main(["check", str(EX)]) == 1
    assert capsys.readouterr().out == (EX / "out" / "findings.csv").read_text(encoding="utf-8")


@pytest.mark.parametrize("cmd,name", [(["report", "--format", "text"], "report.txt"),
                                      (["report", "--format", "json"], "report.json"),
                                      (["report", "--format", "html"], "report.html"),
                                      (["rerate"], "rerate.csv"),
                                      (["dispute"], "dispute.csv")])
def test_cli_on_committed_inputs_matches(capsys, cmd, name):
    assert main([cmd[0], str(EX), *cmd[1:]]) == 0
    assert capsys.readouterr().out == (EX / "out" / name).read_text(encoding="utf-8")


def test_gitattributes_forces_lf():
    attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "* text=auto eol=lf" in attrs and "*.png binary" in attrs
    assert "*.csv text eol=lf" in attrs and "*.toml text eol=lf" in attrs
