"""The command line: every subcommand, its exit code and its errors."""

import csv
import io
import json
import subprocess
import sys

import pytest

from freight_audit import __version__
from freight_audit.cli import main
from freight_audit.demo import PLANTED
from freight_audit.rules import RULES
from freight_audit.settings import SETTINGS_TOML


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    d = tmp_path_factory.mktemp("cli") / "demo"
    assert main(["demo", str(d), "--inputs-only"]) == 0
    return d


def _rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def test_demo_inputs_only_writes_no_outputs(folder):
    assert not (folder / "out").exists()
    assert (folder / "contracts" / "birch-freight.toml").is_file()


def test_check_lists_findings_and_exits_1(folder, capsys):
    assert main(["check", str(folder)]) == 1
    assert len(_rows(capsys.readouterr().out)) == sum(PLANTED.values())


def test_check_one_rule(folder, capsys):
    assert main(["check", str(folder), "--rule", "fa010"]) == 1
    assert {r["rule"] for r in _rows(capsys.readouterr().out)} == {"FA010"}


def test_check_warning_rule_exits_0(folder, capsys):
    assert main(["check", str(folder), "--rule", "FA011"]) == 0
    assert len(_rows(capsys.readouterr().out)) == PLANTED["FA011"]


def test_check_unknown_rule(folder, capsys):
    assert main(["check", str(folder), "--rule", "FA999"]) == 2
    assert "unknown rule FA999" in capsys.readouterr().err


@pytest.mark.parametrize("fmt,probe", [("text", "Carrier scorecards"), ("json", '"tool"'),
                                       ("html", "<!doctype html>")])
def test_report_formats(folder, capsys, fmt, probe):
    assert main(["report", str(folder), "--format", fmt]) == 0
    assert probe in capsys.readouterr().out


def test_report_to_file(folder, tmp_path):
    out = tmp_path / "r.json"
    assert main(["report", str(folder), "--format", "json", "-o", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["tool"] == "freight-audit"
    assert b"\r" not in out.read_bytes()


def test_rerate(folder, capsys):
    assert main(["rerate", str(folder)]) == 0
    assert len(_rows(capsys.readouterr().out)) > 2000


def test_dispute_by_carrier(folder, capsys):
    assert main(["dispute", str(folder), "--carrier", "Birch Freight"]) == 0
    rows = _rows(capsys.readouterr().out)
    assert rows and {r["carrier"] for r in rows} == {"Birch Freight"}


def test_dispute_unknown_carrier(folder, capsys):
    assert main(["dispute", str(folder), "--carrier", "Nobody"]) == 2
    assert "no contract for carrier 'Nobody'" in capsys.readouterr().err


def test_as_of_override_turns_off_future_findings(folder, capsys):
    assert main(["check", str(folder), "--rule", "FA015", "--as-of", "2026-12-31"]) == 0
    assert _rows(capsys.readouterr().out) == []


def test_as_of_earlier_adds_future_findings(folder, capsys):
    main(["check", str(folder), "--rule", "FA015", "--as-of", "2026-06-30"])
    assert len(_rows(capsys.readouterr().out)) > PLANTED["FA015"]


def test_bad_as_of(folder, capsys):
    assert main(["report", str(folder), "--as-of", "06/30/2026"]) == 2
    assert "--as-of" in capsys.readouterr().err


def test_settings_file_option(folder, tmp_path, capsys):
    s = tmp_path / "s.toml"
    s.write_text('tolerance = "1000.00"\n', encoding="utf-8")
    assert main(["check", str(folder), "--rule", "FA002", "--settings", str(s)]) == 0
    assert _rows(capsys.readouterr().out) == []


def test_bad_settings_file(folder, tmp_path, capsys):
    s = tmp_path / "s.toml"
    s.write_text("nope = 1\n", encoding="utf-8")
    assert main(["report", str(folder), "--settings", str(s)]) == 2
    assert "unknown setting" in capsys.readouterr().err


def test_missing_folder(tmp_path, capsys):
    assert main(["report", str(tmp_path / "nothing")]) == 2
    assert "freight-audit:" in capsys.readouterr().err


def test_bad_contract_is_reported(folder, tmp_path, capsys):
    import shutil

    d = tmp_path / "x"
    shutil.copytree(folder, d)
    (d / "contracts" / "zz.toml").write_text("carrier = ", encoding="utf-8")
    assert main(["report", str(d)]) == 2
    assert "zz.toml: not valid TOML" in capsys.readouterr().err


def test_settings_prints_example(capsys):
    assert main(["settings"]) == 0
    assert capsys.readouterr().out == SETTINGS_TOML


def test_settings_to_file(tmp_path):
    p = tmp_path / "a.toml"
    assert main(["settings", "-o", str(p)]) == 0
    assert p.read_text(encoding="utf-8") == SETTINGS_TOML


def test_rules_lists_fifteen(capsys):
    assert main(["rules"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 15 and all(o.split()[0] in RULES for o in out)


def test_version(capsys):
    with pytest.raises(SystemExit):
        main(["--version"])
    assert capsys.readouterr().out.strip() == f"freight-audit {__version__}"


def test_no_command_is_a_usage_error():
    with pytest.raises(SystemExit) as e:
        main([])
    assert e.value.code == 2


def test_module_entry_point():
    r = subprocess.run([sys.executable, "-m", "freight_audit", "rules"], capture_output=True,
                       text=True, check=False)
    assert r.returncode == 0 and "FA001" in r.stdout
