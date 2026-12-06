"""Roll the audit up: totals, carrier scorecards, rules, lanes, months and the story."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from statistics import median_low
from typing import Any

from freight_audit.audit import RATED, Audit, Finding, Rerate
from freight_audit.dates import month_key, week_start
from freight_audit.money import pct
from freight_audit.rules import RULES


@dataclass(frozen=True)
class Summary:
    totals: dict[str, Any]
    carriers: list[dict[str, Any]]
    rules: dict[str, dict[str, Any]]
    lanes: list[dict[str, Any]]
    months: list[dict[str, Any]]
    story: dict[str, Any]


def _top_rule(fs: list[Finding]) -> tuple[str, int, int]:
    """The rule with the most recoverable dollars; by count when nothing is recoverable."""
    if not fs:
        return "", 0, 0
    money: Counter[str] = Counter()
    count: Counter[str] = Counter()
    for f in fs:
        money[f.rule] += f.recoverable
        count[f.rule] += 1
    best = min(count, key=lambda r: (-money[r], -count[r], r))
    return best, money[best], count[best]


def _carrier(name: str, rr: list[Rerate], audit: Audit) -> dict[str, Any]:
    c = audit.contracts[name]
    fs = [f for r in rr for f in r.findings]
    billed = sum(r.invoice.total for r in rr)
    rec = sum(f.recoverable for f in fs)
    flagged = sum(1 for r in rr if r.findings)
    top, top_rec, top_n = _top_rule(fs)
    lag = [(r.invoice.invoice_date - r.invoice.ship_date).days for r in rr]
    return {
        "carrier": name, "mode": c.mode, "contract": c.source, "invoices": len(rr),
        "billed": billed, "flagged": flagged, "error_rate": pct(flagged, len(rr)),
        "findings": len(fs), "errors": sum(1 for f in fs if f.severity == "error"),
        "recoverable": rec, "recoverable_pct": pct(rec, billed, 2),
        "top_issue": top, "top_issue_title": RULES[top].title if top else "",
        "top_issue_recoverable": top_rec, "top_issue_count": top_n,
        "rules": dict(sorted(Counter(f.rule for f in fs).items())),
        "median_days_to_invoice": median_low(lag) if lag else 0,
        "terms": f"net {c.net_days}" + (f", {c.early_pay_pct}% {c.early_pay_days}"
                                        if c.early_pay_pct else ""),
    }


def _fuel_story(audit: Audit) -> dict[str, Any] | None:
    fa3 = [f for f in audit.findings if f.rule == "FA003"]
    if not fa3:
        return None
    name = min(Counter(f.carrier for f in fa3).items(), key=lambda kv: (-kv[1], kv[0]))[0]
    c = audit.contracts[name]
    changes = [t.effective for t in c.fuel if t.effective > c.effective]
    if not changes or c.fuel[0].basis != "percent":
        return None
    change = changes[-1]
    rr = [r for r in audit.rerates if r.invoice.carrier == name and r.status == RATED]
    before = [r for r in rr if r.invoice.ship_date < change]
    after = [r for r in rr if r.invoice.ship_date >= change]

    def hits(rs: list[Rerate]) -> list[Finding]:
        return [f for r in rs for f in r.findings if f.rule == "FA003"]

    stale = [f for f in hits(after) if "superseded table" in f.evidence]
    weeks: dict[date, list[Rerate]] = defaultdict(list)
    for r in rr:
        weeks[week_start(r.invoice.ship_date)].append(r)
    old = [t for t in c.fuel if t.effective < change][-1]
    series = []
    for wk in sorted(weeks):
        price = audit.index.get(wk)
        if price is None:
            continue
        lh = sum(r.invoice.linehaul for r in weeks[wk])
        fuel = sum(r.invoice.fuel for r in weeks[wk])
        cur = c.fuel_table(wk) or c.fuel[0]
        series.append({"week": wk.isoformat(), "diesel": str(price),
                       "billed_pct": pct(fuel, lh, 2),
                       "contract_pct": float(cur.value_for(price)),
                       "superseded_pct": float(old.value_for(price))})
    return {"carrier": name, "change": change.isoformat(),
            "old_effective": old.effective.isoformat(),
            "before_invoices": len(before), "before_hits": len(hits(before)),
            "after_invoices": len(after), "after_hits": len(hits(after)),
            "stale_matches": len(stale), "overbilled": sum(f.recoverable for f in hits(after)),
            "series": series}


def _dupe_story(audit: Audit) -> dict[str, Any] | None:
    fa1 = [(f, r) for r in audit.rerates for f in r.findings if f.rule == "FA001"]
    if not fa1:
        return None
    reissued = [(f, r) for f, r in fa1 if f.evidence.startswith("same BOL")]
    same_pro = [(f, r) for f, r in fa1 if f.evidence.startswith("same pro")]
    out: dict[str, Any] = {"total": len(fa1), "recoverable": sum(f.recoverable for f, _ in fa1),
                           "same_pro": len(same_pro), "reissued": len(reissued)}
    if reissued:
        name = min(Counter(f.carrier for f, _ in reissued).items(),
                   key=lambda kv: (-kv[1], kv[0]))[0]
        mine = [(f, r) for f, r in reissued if f.carrier == name]
        days = [int(f.evidence.split(" billed ")[1].split(" days")[0]) for f, _ in mine]
        paid = [r for _, r in mine if r.invoice.paid_date is not None]
        out.update({"carrier": name, "count": len(mine),
                    "amount": sum(f.recoverable for f, _ in mine), "min_days": min(days),
                    "max_days": max(days), "paid": len(paid),
                    "paid_amount": sum(r.invoice.paid_amount or 0 for r in paid)})
    if same_pro:
        out["same_pro_carriers"] = sorted({f.carrier for f, _ in same_pro})
        out["same_pro_amount"] = sum(f.recoverable for f, _ in same_pro)
    return out


def summarize(audit: Audit) -> Summary:
    rr = list(audit.rerates)
    fs = audit.findings
    billed = sum(r.invoice.total for r in rr)
    rec = sum(f.recoverable for f in fs)
    ships = [r.invoice.ship_date for r in rr]
    by_carrier: dict[str, list[Rerate]] = defaultdict(list)
    for r in rr:
        by_carrier[r.invoice.carrier].append(r)
    carriers = [_carrier(n, by_carrier[n], audit) for n in sorted(by_carrier)]
    carriers.sort(key=lambda c: (-c["recoverable"], c["carrier"]))

    rules: dict[str, dict[str, Any]] = {}
    for rid, rule in RULES.items():
        mine = [f for f in fs if f.rule == rid]
        rules[rid] = {"severity": rule.severity, "title": rule.title, "recovers": rule.recovers,
                      "count": len(mine), "recoverable": sum(f.recoverable for f in mine),
                      "invoices": len({f.invoice_id for f in mine}),
                      "carriers": dict(sorted(Counter(f.carrier for f in mine).items()))}

    lanes: dict[str, dict[str, Any]] = {}
    months: dict[str, dict[str, Any]] = {}
    names = sorted(by_carrier)
    for r in rr:
        v = r.invoice
        ln = lanes.setdefault(v.lane, {"lane": v.lane, "carriers": set(), "invoices": 0,
                                       "billed": 0, "findings": 0, "recoverable": 0})
        ln["carriers"].add(v.carrier)
        mo = months.setdefault(month_key(v.ship_date), {
            "month": month_key(v.ship_date), "invoices": 0, "billed": 0, "findings": 0,
            "recoverable": 0, "by_carrier": dict.fromkeys(names, 0)})
        for agg in (ln, mo):
            agg["invoices"] += 1
            agg["billed"] += v.total
            agg["findings"] += len(r.findings)
            agg["recoverable"] += r.recoverable
        mo["by_carrier"][v.carrier] += r.recoverable
    lane_list = sorted(({**ln, "carriers": sorted(ln["carriers"])} for ln in lanes.values()),
                       key=lambda x: (-x["recoverable"], x["lane"]))
    statuses = Counter(r.status for r in rr)
    totals = {
        "invoices": len(rr), "carriers": len(by_carrier), "shipments": len(audit.shipments),
        "first_ship": min(ships).isoformat() if ships else "",
        "last_ship": max(ships).isoformat() if ships else "",
        "as_of": audit.settings.as_of.isoformat() if audit.settings.as_of else None,
        "billed": billed, "rated": statuses.get(RATED, 0),
        "statuses": dict(sorted(statuses.items())),
        "flagged": sum(1 for r in rr if r.findings), "flagged_pct": pct(
            sum(1 for r in rr if r.findings), len(rr)),
        "findings": len(fs), "errors": sum(1 for f in fs if f.severity == "error"),
        "warnings": sum(1 for f in fs if f.severity == "warning"),
        "recoverable": rec, "recoverable_pct": pct(rec, billed, 2),
        "dispute_lines": sum(1 for f in fs if f.recoverable > 0),
        "lanes": len(lanes), "months": len(months),
        "accessorial_lines": sum(len(r.invoice.accessorials) for r in rr),
        "tolerance": audit.settings.tolerance,
        "weight_tolerance_pct": str(audit.settings.weight_tolerance_pct),
        "duplicate_window_days": audit.settings.duplicate_window_days,
    }
    story = {"fuel": _fuel_story(audit), "dupes": _dupe_story(audit)}
    return Summary(totals, carriers, rules, lane_list,
                   [months[k] for k in sorted(months)], story)

