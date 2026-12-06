"""Text, JSON and CSV outputs: findings, per-invoice re-rate, the dispute file, the report."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from freight_audit import __version__
from freight_audit.analysis import Summary, summarize
from freight_audit.audit import Audit, Finding, audit
from freight_audit.loader import load_folder
from freight_audit.money import fmt, money
from freight_audit.rules import RULES

NOTE = ("All data is synthetic: invented carriers, contract rates and diesel index. "
        "Not legal or accounting advice.")
FINDING_COLUMNS = ("invoice_id", "carrier", "rule", "severity", "field", "billed", "expected",
                   "overcharge", "fuel_on_overcharge", "recoverable", "evidence")
RERATE_COLUMNS = ("invoice_id", "carrier", "pro_number", "lane", "mode", "ship_date",
                  "invoice_date", "status", "billed_linehaul", "billed_fuel",
                  "billed_accessorials", "billed_total", "expected_linehaul", "expected_fuel",
                  "expected_accessorials", "expected_total", "variance", "recoverable", "rules",
                  "basis")
DISPUTE_COLUMNS = ("carrier", "invoice_id", "pro_number", "bol", "ship_date", "invoice_date",
                   "rule", "issue", "billed", "contract", "overcharge", "fuel_on_overcharge",
                   "dispute_amount", "evidence", "contract_file")


def _m(v: int | None) -> str:
    return "" if v is None else fmt(v)


def _csv(header: tuple[str, ...], rows: list[list[Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def _finding_row(f: Finding) -> list[Any]:
    return [f.invoice_id, f.carrier, f.rule, f.severity, f.field, _m(f.billed), _m(f.expected),
            fmt(f.overcharge), fmt(f.fuel_on), fmt(f.recoverable), f.evidence]


def findings_csv(a: Audit, rule: str | None = None) -> str:
    return _csv(FINDING_COLUMNS, [_finding_row(f) for f in a.findings
                                  if rule is None or f.rule == rule])


def rerate_csv(a: Audit) -> str:
    rows = []
    for r in a.rerates:
        v = r.invoice
        exp = r.expected_total
        rows.append([v.invoice_id, v.carrier, v.pro_number, v.lane, v.mode, v.ship_date,
                     v.invoice_date, r.status, fmt(v.linehaul), fmt(v.fuel),
                     fmt(v.accessorial_total), fmt(v.total), _m(r.expected_linehaul),
                     _m(r.expected_fuel), _m(r.expected_accessorials), _m(exp),
                     "" if exp is None else fmt(v.total - exp), fmt(r.recoverable),
                     ";".join(r.rules), r.basis])
    return _csv(RERATE_COLUMNS, rows)


def dispute_rows(a: Audit, carrier: str | None = None) -> list[list[Any]]:
    rows = []
    for r in a.rerates:
        v = r.invoice
        if carrier and v.carrier != carrier:
            continue
        for f in r.findings:
            if f.recoverable <= 0:
                continue
            rows.append([v.carrier, v.invoice_id, v.pro_number, v.bol, v.ship_date,
                         v.invoice_date, f.rule, RULES[f.rule].title, _m(f.billed),
                         _m(f.expected), fmt(f.overcharge), fmt(f.fuel_on), fmt(f.recoverable),
                         f.evidence, a.contracts[v.carrier].source])
    rows.sort(key=lambda x: (x[0], x[1], x[6], x[13]))
    return rows


def dispute_csv(a: Audit, carrier: str | None = None) -> str:
    return _csv(DISPUTE_COLUMNS, dispute_rows(a, carrier))


# ---------------------------------------------------------------- story

def story_lines(s: Summary) -> list[str]:
    out = []
    fu = s.story.get("fuel")
    if fu:
        head = f"{fu['carrier']}'s contract moved to a new fuel table on {fu['change']}, but "
        if fu["after_hits"] == fu["after_invoices"] == fu["stale_matches"]:
            mid = (f"all {fu['after_invoices']} of its invoices for freight shipped since then "
                   "still bill the superseded table, to the cent")
        else:
            mid = (f"{fu['after_hits']} of its {fu['after_invoices']} invoices shipped since "
                   f"then bill fuel above it, {fu['stale_matches']} of them at the superseded "
                   "table")
        out.append(f"{head}{mid}: {money(fu['overbilled'])} of fuel over contract. Before the "
                   f"change, {fu['before_hits']} of {fu['before_invoices']} were off.")
    du = s.story.get("dupes")
    if du and du.get("carrier"):
        out.append(f"{du['carrier']} billed {du['count']} shipments a second time under a new "
                   f"pro number, {du['min_days']} to {du['max_days']} days after the first "
                   f"invoice, for {money(du['amount'])}; {du['paid']} of the second bills were "
                   f"already paid ({money(du['paid_amount'])}).")
    if du and du.get("same_pro"):
        out.append(f"{du['same_pro']} more invoices repeat a pro number that was already billed "
                   f"({', '.join(du['same_pro_carriers'])}), {money(du['same_pro_amount'])}.")
    return out


# ---------------------------------------------------------------- text

def _table(headers: list[str], rows: list[list[str]], left: int = 1) -> list[str]:
    w = [max(len(str(x)) for x in col) for col in zip(headers, *rows, strict=True)]
    def line(r: list[str]) -> str:
        return "  ".join(str(c).ljust(w[i]) if i < left else str(c).rjust(w[i])
                         for i, c in enumerate(r)).rstrip()
    return [line(headers), line(["-" * x for x in w]), *(line(r) for r in rows)]


def to_text(a: Audit, s: Summary | None = None) -> str:
    s = s or summarize(a)
    t = s.totals
    out = [f"freight-audit {__version__}", NOTE, "",
           f"Invoices {t['invoices']:,} from {t['carriers']} carriers, shipped "
           f"{t['first_ship']} to {t['last_ship']}" + (f", as of {t['as_of']}" if t["as_of"]
                                                       else ""),
           f"Billed {money(t['billed'])}; recoverable {money(t['recoverable'])} "
           f"({t['recoverable_pct']:.2f}% of billed) on {t['dispute_lines']} dispute lines",
           f"Findings {t['findings']} ({t['errors']} error, {t['warnings']} warning) on "
           f"{t['flagged']:,} invoices ({t['flagged_pct']}%)",
           "Status " + ", ".join(f"{k} {v:,}" for k, v in t["statuses"].items()), ""]
    lines = story_lines(s)
    if lines:
        out += ["What stands out", *(f"- {x}" for x in lines), ""]
    out += ["Carrier scorecards", *_table(
        ["carrier", "mode", "invoices", "billed", "flagged", "error rate", "recoverable",
         "% billed", "top issue"],
        [[c["carrier"], c["mode"], f"{c['invoices']:,}", money(c["billed"]), str(c["flagged"]),
          f"{c['error_rate']}%", money(c["recoverable"]), f"{c['recoverable_pct']:.2f}%",
          f"{c['top_issue']} {money(c['top_issue_recoverable'])}" if c["top_issue"] else "-"]
         for c in s.carriers], 2), ""]
    out += ["By rule", *_table(
        ["rule", "severity", "count", "recoverable", "title"],
        [[rid, r["severity"], str(r["count"]), money(r["recoverable"]), r["title"]]
         for rid, r in s.rules.items()], 2), ""]
    out += ["Top lanes by recoverable", *_table(
        ["lane", "invoices", "billed", "findings", "recoverable"],
        [[ln["lane"], f"{ln['invoices']:,}", money(ln["billed"]), str(ln["findings"]),
          money(ln["recoverable"])] for ln in s.lanes[:10]]), ""]
    out += ["By ship month", *_table(
        ["month", "invoices", "billed", "findings", "recoverable"],
        [[m["month"], f"{m['invoices']:,}", money(m["billed"]), str(m["findings"]),
          money(m["recoverable"])] for m in s.months]), ""]
    top = sorted((r for r in a.rerates if r.recoverable > 0),
                 key=lambda r: (-r.recoverable, r.invoice.invoice_id))[:10]
    out += ["Largest recoveries", *_table(
        ["invoice", "carrier", "billed", "expected", "recoverable", "rules"],
        [[r.invoice.invoice_id, r.invoice.carrier, money(r.invoice.total),
          "-" if r.expected_total is None else money(r.expected_total), money(r.recoverable),
          " ".join(r.rules)] for r in top], 2), ""]
    return "\n".join(out)


# ---------------------------------------------------------------- json

def to_json(a: Audit, s: Summary | None = None) -> str:
    s = s or summarize(a)
    data = {
        "tool": "freight-audit", "version": __version__, "note": NOTE,
        "money": "integer cents", "totals": s.totals, "story": s.story,
        "story_lines": story_lines(s), "carriers": s.carriers, "rules": s.rules,
        "lanes": s.lanes, "months": s.months,
        "findings": [dict(zip(FINDING_COLUMNS, [f.invoice_id, f.carrier, f.rule, f.severity,
                                                f.field, f.billed, f.expected, f.overcharge,
                                                f.fuel_on, f.recoverable, f.evidence],
                              strict=True)) for f in a.findings],
    }
    return json.dumps(data, indent=1, sort_keys=False, default=str) + "\n"


# ---------------------------------------------------------------- everything at once

OUTPUTS = ("report.txt", "report.json", "report.html", "findings.csv", "rerate.csv",
           "dispute.csv")


def write_outputs(folder: str | Path, out: str | Path) -> list[Path]:
    from freight_audit.html_report import to_html

    a = audit(load_folder(folder))
    s = summarize(a)
    texts = {"report.txt": to_text(a, s), "report.json": to_json(a, s),
             "report.html": to_html(a, s), "findings.csv": findings_csv(a),
             "rerate.csv": rerate_csv(a), "dispute.csv": dispute_csv(a)}
    d = Path(out)
    d.mkdir(parents=True, exist_ok=True)
    written = []
    for name in OUTPUTS:
        p = d / name
        p.write_text(texts[name], encoding="utf-8", newline="\n")
        written.append(p)
    return written
