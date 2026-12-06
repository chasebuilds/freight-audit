"""Settings: the example file parses, defaults are safe, bad values are named."""

import tomllib
from datetime import date
from decimal import Decimal

import pytest

from freight_audit.settings import (
    SETTINGS_TOML,
    Settings,
    SettingsError,
    load_settings,
    parse_settings,
)


def test_example_file_parses():
    s = parse_settings(tomllib.loads(SETTINGS_TOML))
    assert s == Settings(date(2026, 8, 15), 50, Decimal(2), 60)


def test_no_file_means_defaults_without_as_of():
    assert load_settings(None) == Settings()
    assert Settings().as_of is None


def test_empty_settings_are_defaults():
    assert parse_settings({}) == Settings()


@pytest.mark.parametrize("data,msg", [
    ({"as_of": "2026-08-15"}, "as_of must be a TOML date"),
    ({"tolerance": 0.5}, "quoted decimals"),
    ({"tolerance": "-1.00"}, "must not be negative"),
    ({"tolerance": "abc"}, "not a money amount"),
    ({"weight_tolerance_pct": "-2"}, "not a decimal"),
    ({"duplicate_window_days": -1}, "duplicate_window_days"),
    ({"duplicate_window_days": True}, "duplicate_window_days"),
    ({"surprise": 1}, "unknown setting 'surprise'"),
])
def test_bad_settings(data, msg):
    with pytest.raises(SettingsError, match=msg):
        parse_settings(data)


def test_load_settings_file(tmp_path):
    p = tmp_path / "audit.toml"
    p.write_text('tolerance = "1.00"\nduplicate_window_days = 7\n', encoding="utf-8")
    s = load_settings(p)
    assert s.tolerance == 100 and s.duplicate_window_days == 7 and s.as_of is None


def test_load_settings_bad_toml(tmp_path):
    p = tmp_path / "audit.toml"
    p.write_text("as_of = ", encoding="utf-8")
    with pytest.raises(SettingsError, match="audit.toml: not valid TOML"):
        load_settings(p)


@pytest.mark.parametrize("key", ["as_of", "tolerance", "weight_tolerance_pct",
                                 "duplicate_window_days"])
def test_example_file_documents_every_key(key):
    assert f"\n{key} = " in SETTINGS_TOML


def test_example_file_says_numbers_are_examples():
    assert "Every number here is an example" in SETTINGS_TOML
