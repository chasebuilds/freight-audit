"""Command line: demo, check, report, rerate, dispute, rules, settings."""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from freight_audit import __version__
from freight_audit.audit import Audit, audit
from freight_audit.contract import ContractError
from freight_audit.dates import ParseError, parse_date
from freight_audit.demo import write_demo
from freight_audit.loader import InputError, load_folder
from freight_audit.reports import dispute_csv, findings_csv, rerate_csv, to_json, to_text
from freight_audit.rules import RULES
from freight_audit.settings import SETTINGS_TOML, SettingsError, load_settings


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="freight-audit", description=__doc__)
    p.add_argument("--version", action="version", version=f"freight-audit {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("folder", help="folder with invoices.csv, accessorials.csv, "
                        "shipments.csv, diesel_index.csv and contracts/*.toml")
        sp.add_argument("--settings", help="settings TOML (default: <folder>/audit.toml if "
                        "present, else built-in defaults with no as-of date)")
        sp.add_argument("--as-of", help="dates after this day are future (FA015), YYYY-MM-DD")
        sp.add_argument("-o", "--output", help="write to this file instead of stdout")

    d = sub.add_parser("demo", help="write the synthetic inputs and every output")
    d.add_argument("folder")
    d.add_argument("--inputs-only", action="store_true")
    c = sub.add_parser("check", help="list findings as CSV, exit 1 if any error")
    common(c)
    c.add_argument("--rule", help="only this rule, such as FA003")
    r = sub.add_parser("report", help="the full report")
    common(r)
    r.add_argument("--format", choices=["text", "json", "html"], default="text")
    rr = sub.add_parser("rerate", help="per-invoice re-rate as CSV")
    common(rr)
    dp = sub.add_parser("dispute", help="the dispute file as CSV")
    common(dp)
    dp.add_argument("--carrier", help="only this carrier")
    st = sub.add_parser("settings", help="print the example settings file")
    st.add_argument("-o", "--output")
    sub.add_parser("rules", help="list the audit rules")
    return p


def _emit(text: str, output: str | None) -> None:
    if output:
        Path(output).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)


def _audit(args: argparse.Namespace) -> Audit:
    settings = None
    if args.settings:
        settings = load_settings(args.settings)
    if args.as_of:
        try:
            day = parse_date(args.as_of)
        except ParseError as e:
            raise SettingsError(f"--as-of: {e}") from e
        if settings is None:
            s = Path(args.folder) / "audit.toml"
            settings = load_settings(s if s.is_file() else None)
        settings = replace(settings, as_of=day)
    return audit(load_folder(args.folder, settings))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "demo":
            files = write_demo(args.folder, args.inputs_only)
            print(f"wrote {len(files)} files under {args.folder}")
            return 0
        if args.cmd == "settings":
            _emit(SETTINGS_TOML, args.output)
            return 0
        if args.cmd == "rules":
            for r in RULES.values():
                print(f"{r.id}  {r.severity:<8} {r.title}")
            return 0
        if args.cmd == "check" and args.rule and args.rule.upper() not in RULES:
            print(f"freight-audit: unknown rule {args.rule}", file=sys.stderr)
            return 2
        a = _audit(args)
        if args.cmd == "check":
            rule = args.rule.upper() if args.rule else None
            _emit(findings_csv(a, rule), args.output)
            return 1 if any(f.severity == "error" and (rule is None or f.rule == rule)
                            for f in a.findings) else 0
        if args.cmd == "rerate":
            _emit(rerate_csv(a), args.output)
            return 0
        if args.cmd == "dispute":
            if args.carrier and args.carrier not in a.contracts:
                print(f"freight-audit: no contract for carrier {args.carrier!r}",
                      file=sys.stderr)
                return 2
            _emit(dispute_csv(a, args.carrier), args.output)
            return 0
        if args.format == "json":
            _emit(to_json(a), args.output)
        elif args.format == "html":
            from freight_audit.html_report import to_html

            _emit(to_html(a), args.output)
        else:
            _emit(to_text(a), args.output)
        return 0
    except (InputError, ContractError, SettingsError, OSError) as e:
        print(f"freight-audit: {e}", file=sys.stderr)
        return 2
