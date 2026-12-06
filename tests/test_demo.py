"""The generator: seeded, deterministic, invented, and the audit finds exactly what it plants."""

import csv
import io
import re
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from freight_audit.analysis import summarize
from freight_audit.audit import audit
from freight_audit.demo import (
    AS_OF,
    CARRIERS,
    PLANTED,
    REISSUED_PROS,
    REPEATED_PROS,
    SCATTERED,
    STORY_FUEL_CHANGE,
    inputs,
)
from freight_audit.loader import load_folder


def _write(files: dict[str, str], d: Path) -> Path:
    for rel, text in files.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    return d


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    files, planted = inputs()
    d = _write(files, tmp_path_factory.mktemp("demo"))
    a = audit(load_folder(d))
    return files, planted, a, summarize(a)



def test_inputs_are_deterministic():
    assert inputs() == inputs()


def test_other_seeds_differ():
    assert inputs(7)[0]["invoices.csv"] != inputs()[0]["invoices.csv"]


def test_generator_counts_match_the_planted_table(demo):
    assert demo[1] == PLANTED


@pytest.mark.parametrize("rule", list(PLANTED))
def test_each_rule_fires_exactly_as_planted(demo, rule):
    assert Counter(f.rule for f in demo[2].findings)[rule] == PLANTED[rule]


def test_scattered_plus_story_is_planted():
    assert sum(PLANTED.values()) - sum(SCATTERED.values()) == PLANTED["FA003"] - \
        SCATTERED["FA003"]
    assert SCATTERED["FA001"] == REISSUED_PROS + REPEATED_PROS


@pytest.mark.parametrize("seed", [1, 2, 3, 11])
def test_other_seeds_also_find_exactly_what_was_planted(tmp_path, seed):
    files, planted = inputs(seed)
    a = audit(load_folder(_write(files, tmp_path)))
    got = Counter(f.rule for f in a.findings)
    assert {r: got[r] for r in planted} == planted


def test_four_invented_carriers_one_per_mode(demo):
    names = {s.name for s in CARRIERS}
    assert names == {"Alder LTL", "Birch Freight", "Cedar Truckload", "Dogwood Parcel"}
    assert sorted(s.mode for s in CARRIERS) == ["FTL", "LTL", "LTL", "parcel"]
    assert set(demo[2].contracts) == names


def test_six_months_of_ship_dates(demo):
    t = demo[3].totals
    assert (t["first_ship"], t["last_ship"]) == ("2026-01-05", "2026-06-30")
    assert t["months"] == 6 and t["as_of"] == AS_OF.isoformat()


def test_fuel_story(demo):
    fu = demo[3].story["fuel"]
    assert fu["carrier"] == "Birch Freight" and fu["change"] == STORY_FUEL_CHANGE.isoformat()
    assert fu["before_hits"] == 0
    assert fu["after_hits"] == fu["after_invoices"] == fu["stale_matches"]
    assert fu["after_hits"] == PLANTED["FA003"] - SCATTERED["FA003"]


def test_duplicate_story(demo):
    du = demo[3].story["dupes"]
    assert du["carrier"] == "Alder LTL" and du["count"] == REISSUED_PROS
    assert du["same_pro"] == REPEATED_PROS and du["same_pro_carriers"] == ["Dogwood Parcel"]
    assert 18 <= du["min_days"] <= du["max_days"] <= 40


def test_birch_contract_has_the_amendment(demo):
    text = demo[0]["contracts/birch-freight.toml"]
    assert "Amendment 1: new fuel table from 2026-04-06" in text
    assert text.count("[[fuel]]") == 2


@pytest.mark.parametrize("slug", [s.slug for s in CARRIERS])
def test_contracts_say_they_are_invented(demo, slug):
    head = demo[0][f"contracts/{slug}.toml"].splitlines()[:2]
    assert "Synthetic contract for an invented carrier" in head[0]
    assert "not a real tariff" in head[1]


def _rows(demo, name):
    return list(csv.DictReader(io.StringIO(demo[0][name])))


def test_diesel_index_is_labelled_synthetic(demo):
    rows = _rows(demo, "diesel_index.csv")
    assert rows and all(r["series"] == "SYNTHETIC-DIESEL" for r in rows)
    assert all(date.fromisoformat(r["week_start"]).weekday() == 0 for r in rows)


def test_diesel_index_stays_in_a_plausible_band(demo):
    prices = [float(r["usd_per_gal"]) for r in _rows(demo, "diesel_index.csv")]
    assert 3.3 <= min(prices) and max(prices) <= 4.6


def test_ids_look_synthetic(demo):
    inv = _rows(demo, "invoices.csv")
    assert all(re.fullmatch(r"(ALD|BRC|CDR|DGW)-\d{6}", r["invoice_id"]) for r in inv)
    assert all(re.fullmatch(r"(41|52|63|74)\d{7}", r["pro_number"]) for r in inv)
    assert all(re.fullmatch(r"B\d{6}", r["bol"]) for r in inv)


def test_invoice_ids_unique_and_pros_unique_in_shipments(demo):
    inv = _rows(demo, "invoices.csv")
    assert len({r["invoice_id"] for r in inv}) == len(inv)
    ships = _rows(demo, "shipments.csv")
    assert len({r["pro_number"] for r in ships}) == len(ships)


def test_invoices_sorted_by_invoice_date(demo):
    dates = [r["invoice_date"] for r in _rows(demo, "invoices.csv")]
    assert dates == sorted(dates)


def test_unpaid_after_as_of(demo):
    for r in _rows(demo, "invoices.csv"):
        if r["paid_date"]:
            assert r["paid_date"] <= AS_OF.isoformat()


def test_ltl_has_class_others_do_not(demo):
    for r in _rows(demo, "invoices.csv"):
        assert bool(r["freight_class"]) == (r["mode"] == "LTL")


def test_volume_is_a_realistic_scale(demo):
    t = demo[3].totals
    assert 2000 < t["invoices"] < 3000 and 1_000_000_00 < t["billed"] < 2_500_000_00
    assert 0.5 < t["recoverable_pct"] < 3.0


def test_settings_file_is_the_example(demo):
    from freight_audit.settings import SETTINGS_TOML

    assert demo[0]["audit.toml"] == SETTINGS_TOML
