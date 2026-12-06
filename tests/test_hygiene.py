"""Repo hygiene: no em dash, no local paths, synthetic-looking data, packaging metadata."""

import csv
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "build", "dist", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv"}
TEXT_EXT = {".py", ".md", ".toml", ".csv", ".json", ".txt", ".html", ".yml", ".yaml", ".cfg",
            ".gitignore", ".gitattributes", ""}
EM_DASH = chr(0x2014)
LOCAL_PATH = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]|[\\/](Users|home)[\\/]")


def text_files():
    out = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or any(part in SKIP_DIRS or part.endswith(".egg-info")
                                  for part in p.relative_to(ROOT).parts):
            continue
        if p.suffix in TEXT_EXT or p.name in {"LICENSE", ".gitignore", ".gitattributes"}:
            out.append(p)
    return sorted(out)


FILES = text_files()


def test_found_text_files():
    names = {p.name for p in FILES}
    assert {"README.md", "pyproject.toml", "LICENSE", "ci.yml", "invoices.csv",
            "accessorials.csv", "shipments.csv", "diesel_index.csv", "audit.toml",
            "alder-ltl.toml", "findings.csv", "dispute.csv", "rerate.csv", "report.html",
            "report.json", "report.txt", "example-report.html"} <= names


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_em_dash(path):
    assert EM_DASH not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_unix_line_endings(path):
    assert b"\r" not in path.read_bytes()


PUBLIC = [p for p in FILES
          if p.relative_to(ROOT).parts[0] in ("docs", "examples") or p.name == "README.md"]


@pytest.mark.parametrize("path", PUBLIC, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_local_paths_in_public_files(path):
    assert not LOCAL_PATH.search(path.read_text(encoding="utf-8"))


def test_local_path_regex_works():
    assert LOCAL_PATH.search("C:" + chr(92) + "x")
    assert LOCAL_PATH.search("/" + "home" + "/x")
    assert not LOCAL_PATH.search("https://github.com/chasebuilds/freight-audit")
    assert not LOCAL_PATH.search("FA005: accessorial not requested")


SRC = sorted((ROOT / "src" / "freight_audit").glob("*.py"))


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_no_builtin_hash_in_source(path):
    text = path.read_text(encoding="utf-8")
    assert "hash" + "(" not in text and "random.seed(" not in text


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_stdlib_only_imports(path):
    import sys

    allowed = set(sys.stdlib_module_names) | {"freight_audit", "__future__"}
    for m in re.finditer(r"^(?:from|import)\s+([A-Za-z_][\w]*)", path.read_text(encoding="utf-8"),
                         re.M):
        assert m.group(1) in allowed, m.group(1)


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_source_is_typed_with_future_annotations(path):
    if path.name in ("__init__.py", "__main__.py"):
        pytest.skip("no annotations here")
    assert "from __future__ import annotations" in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_source_has_a_docstring_or_is_tiny(path):
    text = path.read_text(encoding="utf-8")
    assert text.startswith('"""') or len(text) < 100


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_source_never_names_a_local_path(path):
    assert not LOCAL_PATH.search(path.read_text(encoding="utf-8"))


def test_generator_uses_an_explicit_seeded_random():
    text = (ROOT / "src" / "freight_audit" / "demo.py").read_text(encoding="utf-8")
    assert "random.Random(seed)" in text
    assert "import time" not in text and "datetime.now" not in text and "today(" not in text


def test_tests_never_seed_with_hash():
    for p in (ROOT / "tests").glob("*.py"):
        text = p.read_text(encoding="utf-8")
        bad = "hash" + "("
        assert "seed(" + bad not in text and "Random(" + bad not in text


def _rows(name):
    with (ROOT / "examples" / "demo" / name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_demo_ids_look_synthetic():
    rows = _rows("invoices.csv")
    assert len(rows) > 2000
    assert all(re.fullmatch(r"(ALD|BRC|CDR|DGW)-\d{6}", r["invoice_id"]) for r in rows)
    assert all(re.fullmatch(r"B\d{6}", r["bol"]) for r in _rows("shipments.csv"))


def test_demo_has_no_person_or_company_columns():
    for name in ("invoices.csv", "shipments.csv", "accessorials.csv", "diesel_index.csv"):
        head = (ROOT / "examples" / "demo" / name).read_text(encoding="utf-8").splitlines()[0]
        for word in ("name", "address", "phone", "email", "contact", "customer", "consignee",
                     "shipper", "driver", "scac"):
            assert word not in head.lower()


CARRIER_NAMES = {"Alder LTL", "Birch Freight", "Cedar Truckload", "Dogwood Parcel"}


def test_demo_carriers_are_the_invented_four():
    assert {r["carrier"] for r in _rows("invoices.csv")} == CARRIER_NAMES


# Words that would point at a real carrier, parcel company or index publisher. Built from parts
# so this file does not name them either.
REAL = ["fed" + "ex", "u" + "ps ", "d" + "hl", "x" + "po", "es" + "tes", "sa" + "ia",
        "old domin" + "ion", "yel" + "low", "a" + "bf ", "r+" + "l", "jb hu" + "nt",
        "schnei" + "der", "wer" + "ner", "land" + "star", "u" + "sps", "e" + "ia ",
        "o" + "pis", "dat " + "freight"]


@pytest.mark.parametrize("path", PUBLIC + [ROOT / "src" / "freight_audit" / "demo.py"],
                         ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_real_carrier_or_index_names(path):
    text = " ".join(path.read_text(encoding="utf-8").lower().split()) + " "
    for w in REAL:
        assert w not in text, w


def test_diesel_index_says_synthetic_on_every_row():
    assert {r["series"] for r in _rows("diesel_index.csv")} == {"SYNTHETIC-DIESEL"}


def test_no_email_addresses_or_phone_numbers_in_examples():
    email = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
    phone = re.compile(r"\d{3}[-.]\d{3}[-.]\d{4}")
    for p in PUBLIC:
        if p.name == "README.md" or p.suffix == ".html":
            continue
        text = p.read_text(encoding="utf-8")
        assert not email.search(text) and not phone.search(text), p.name


def test_readme_says_synthetic_plainly():
    text = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    assert "All data in this repository is synthetic" in text
    assert "no real carrier" in text.lower() and "invented" in text.lower()
    assert "Not legal or accounting advice" in text


def test_readme_states_the_scope_wording():
    text = " ".join((ROOT / "README.md").read_text(encoding="utf-8").lower().split())
    for s in ("modeled on how shippers and freight payment teams check carrier bills",
              "not legal or accounting advice", "not any carrier's tariff",
              "not a published fuel price series", "your own audit policy",
              "load your own contracts and your own index"):
        assert s in text, s


BANNED = "compl" + "ian"
WORDING = [ROOT / "README.md", ROOT / "docs" / "example-report.html",
           *sorted((ROOT / "examples" / "demo" / "out").glob("*")),
           ROOT / "examples" / "demo" / "audit.toml",
           *sorted((ROOT / "examples" / "demo" / "contracts").glob("*.toml")),
           *sorted((ROOT / "src").rglob("*.py"))]


@pytest.mark.parametrize("path", WORDING, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_compliance_wording(path):
    assert BANNED not in path.read_text(encoding="utf-8").lower()


def test_banned_words_are_built_without_writing_them():
    assert BANNED + "t" == "compl" + "iant" and "compl" + "iance" not in BANNED


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_long_hex_or_base64_blobs(path):
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".html":
        text = re.sub(r"#[0-9a-fA-F]{3,8}", "", text)
    assert not re.search(r"\b[0-9a-fA-F]{32,}\b", text)
    assert not re.search(r"[A-Za-z0-9+/]{40,}={0,2}", text.replace("-", " ").replace("_", " "))


@pytest.fixture(scope="module")
def pyproject():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_pyproject_script_and_python(pyproject):
    assert pyproject["project"]["scripts"]["freight-audit"] == "freight_audit.cli:main"
    assert pyproject["project"]["requires-python"] == ">=3.11"
    assert pyproject["project"]["dependencies"] == []
    assert pyproject["build-system"]["build-backend"] == "setuptools.build_meta"


def test_pyproject_identity(pyproject):
    assert pyproject["project"]["authors"] == [{"name": "chasebuilds"}]
    assert pyproject["project"]["urls"]["Homepage"] == "https://github.com/chasebuilds/freight-audit"
    assert pyproject["project"]["name"] == "freight-audit"


def test_pytest_config(pyproject):
    ini = pyproject["tool"]["pytest"]["ini_options"]
    assert ini["pythonpath"] == ["src"]
    assert "-q" not in ini.get("addopts", "")


def test_ruff_excludes_build_dist(pyproject):
    assert {"build", "dist"} <= set(pyproject["tool"]["ruff"]["extend-exclude"])


def test_license_text():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("MIT License")
    assert "Copyright (c) 2026 chasebuilds" in text


def test_ci_workflow():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for s in ("ubuntu-latest", "windows-latest", '"3.11"', '"3.14"', "actions/checkout@v7",
              "actions/setup-python@v7", "contents: read", "ruff check .", "pytest"):
        assert s in ci, s
    assert " -q" not in ci


def test_gitignore_covers_caches():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for s in (".venv/", "__pycache__/", ".pytest_cache/", ".ruff_cache/", "*.egg-info/"):
        assert s in text


def test_gitattributes_normalizes_line_endings():
    assert "text=auto eol=lf" in (ROOT / ".gitattributes").read_text(encoding="utf-8")


def test_version_matches(pyproject):
    from freight_audit import __version__

    assert pyproject["project"]["version"] == __version__


def test_no_double_q_flag_anywhere():
    for p in FILES:
        if p.suffix in (".md", ".yml", ".toml"):
            assert " -qq" not in p.read_text(encoding="utf-8"), p.name


def test_all_source_modules_present():
    assert {p.name for p in SRC} == {
        "__init__.py", "__main__.py", "_style.py", "analysis.py", "audit.py", "cli.py",
        "contract.py", "dates.py", "demo.py", "html_report.py", "loader.py", "model.py",
        "money.py", "rating.py", "reports.py", "rules.py", "settings.py"}


@pytest.mark.parametrize("path", SRC, ids=lambda p: p.name)
def test_money_never_goes_through_float(path):
    text = path.read_text(encoding="utf-8")
    if path.name in ("html_report.py", "analysis.py", "money.py", "demo.py"):
        pytest.skip("display percentages and chart scaling only")
    assert "float(" not in text, path.name


def test_no_stray_build_artifacts_listed_as_text():
    assert not any(p.name.endswith(".egg-info") for p in FILES)


def test_readme_urls_are_allowlisted():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for url in re.findall(r"https?://[^\s)\]>\"'`]+", text):
        assert url.startswith(("https://github.com/chasebuilds/", "https://img.shields.io/",
                               "https://chasebuilds.github.io/")), url


@pytest.mark.parametrize("path", PUBLIC, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_public_file_urls_are_allowlisted(path):
    for url in re.findall(r"https?://[^\s)\]>\"'`<]+", path.read_text(encoding="utf-8")):
        assert url.startswith(("https://github.com/chasebuilds/", "https://img.shields.io/",
                               "https://chasebuilds.github.io/", "http://www.w3.org/2000/svg"
                               )), url


def test_drive_letter_regex_matches_paths_not_urls():
    rx = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]")
    assert rx.search("C:" + chr(92) + "Users") and rx.search("d:/x")
    assert not rx.search("https://example.org/a")
