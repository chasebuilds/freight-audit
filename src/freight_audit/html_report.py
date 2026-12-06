"""Self-contained HTML report: inline SVG charts, tabs, light and dark, no external assets."""

from __future__ import annotations

import math
from html import escape
from typing import Any

from freight_audit import __version__
from freight_audit._style import CSS as BASE_CSS
from freight_audit.analysis import Summary, summarize
from freight_audit.audit import Audit
from freight_audit.money import money
from freight_audit.reports import NOTE, dispute_rows, story_lines
from freight_audit.rules import RULES

TABS = (("overview", "Overview"), ("carriers", "Carriers"), ("fuel", "Fuel"),
        ("duplicates", "Duplicates"), ("rules", "Rules"), ("lanes", "Lanes"),
        ("disputes", "Dispute file"), ("method", "Method"))
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

EXTRA_CSS = """
a:focus-visible,button:focus-visible,.scroll:focus-visible{outline:2px solid var(--accent);
outline-offset:2px}
.callout{border-left:4px solid var(--accent);padding:8px 14px;margin:0 0 10px;font-size:14px}
.pt{stroke:var(--panel);stroke-width:1.5}
.tiles{grid-template-columns:repeat(3,minmax(0,1fr))}
@media (max-width:640px){.tiles{grid-template-columns:repeat(2,minmax(0,1fr))}}
.grid{stroke:var(--track);stroke-width:1}
.two{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:16px}
@media (max-width:860px){.two{grid-template-columns:1fr}}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:14px}
.card{padding:16px;border-radius:18px;background:var(--pill);border:1px solid var(--edge)}
.card h3{margin:0 0 2px;font-size:16px}
.card .big{font-size:24px;font-weight:650;color:var(--accent);font-variant-numeric:tabular-nums}
.card dl{display:grid;grid-template-columns:auto auto;gap:2px 12px;margin:10px 0 0;font-size:13px}
.card dt{color:var(--muted)}.card dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}
.chips{display:flex;flex-wrap:wrap;gap:4px;margin-top:10px}
.chip{font-size:11px;padding:1px 8px;border-radius:999px;border:1px solid var(--edge);
background:var(--panel)}
.chg{stroke:var(--ink);stroke-width:1.2;stroke-dasharray:3 3;opacity:.7}
.ev{font-size:12px;color:var(--muted);min-width:260px}
@media (max-width:640px){.tile .v{font-size:17px}}
#disputetable td:nth-child(-n+4){white-space:nowrap}
.ln.dash{stroke-dasharray:5 5;stroke-width:1.8}
.ln.l0{stroke-width:4;opacity:.85}
"""

JS = """
(function(){
var p=new URLSearchParams(location.search),t=p.get('theme');
if(t==='dark'||t==='light'){document.documentElement.setAttribute('data-theme',t);}
var tabs=%TABS%;
function show(id){if(tabs.indexOf(id)<0)id='overview';
tabs.forEach(function(x){var s=document.getElementById(x);if(s)s.hidden=(x!==id);
var a=document.querySelector('nav a[href="#'+x+'"]');if(a){a.classList.toggle('on',x===id);
if(x===id)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');}});}
window.addEventListener('hashchange',function(){show(location.hash.slice(1));});
show(location.hash.slice(1));window.scrollTo(0,0);
setTimeout(function(){window.scrollTo(0,0);},0);
document.getElementById('theme').addEventListener('click',function(){
var r=document.documentElement,d=r.getAttribute('data-theme');
var dark=d?d==='dark':matchMedia('(prefers-color-scheme: dark)').matches;
r.setAttribute('data-theme',dark?'light':'dark');});
function rows(sel,table){document.querySelectorAll(sel+' button').forEach(function(b){
b.addEventListener('click',function(){var k=b.getAttribute('data-k');
document.querySelectorAll(sel+' button').forEach(function(x){x.classList.toggle('on',x===b);
x.setAttribute('aria-pressed',x===b?'true':'false');});
document.querySelectorAll(table+' tbody tr').forEach(function(tr){
tr.hidden=!(k==='all'||tr.getAttribute('data-g')===k);});});});}
rows('#dfilter','#disputetable');
})();
""".replace("%TABS%", "[" + ",".join(f"'{k}'" for k, _ in TABS) + "]")


def _e(v: object) -> str:
    return escape(str(v), quote=True)


def _usd(cents: int) -> str:
    """Whole dollars for chart labels: 123456 -> '$1,235'."""
    return f"${round(cents / 100):,}"


def _tile(k: str, v: str, hi: bool = False) -> str:
    return (f'<div class="tile{" hi" if hi else ""}"><div class="k">{_e(k)}</div>'
            f'<div class="v">{_e(v)}</div></div>')


def _table(headers: list[str], rows: list[list[Any]], left: int = 1,
           keys: list[str] | None = None, table_id: str = "", wide: int = -1) -> str:
    head = "".join(f'<th scope="col" class="{"" if i < left or i == wide else "n"}">{_e(h)}'
                   "</th>" for i, h in enumerate(headers))
    body = []
    for k, r in enumerate(rows):
        cells = "".join(
            f'<td class="{"ev" if i == wide else "" if i < left else "n"}">{_e(c)}</td>'
            for i, c in enumerate(r))
        attr = f' data-g="{_e(keys[k])}"' if keys else ""
        body.append(f"<tr{attr}>{cells}</tr>")
    tid = f' id="{table_id}"' if table_id else ""
    label = _e(", ".join(headers[:3]) + " table")
    return (f'<div class="scroll" tabindex="0" role="region" aria-label="{label}">'
            f'<table{tid}><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def _svg(w: int, h: int, aria: str, body: str) -> str:
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="{_e(aria)}" '
            f'xmlns="http://www.w3.org/2000/svg">{body}</svg>')


def _none() -> str:
    return '<p class="note">Nothing to show.</p>'


def nice_ticks(top: float, n: int = 4) -> list[float]:
    """Round tick values from 0 to at least top, about n steps of 1, 2 or 5 times a power of 10."""
    if top <= 0:
        return [0.0, 1.0]
    raw = top / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)
    return [step * i for i in range(math.ceil(top / step - 1e-9) + 1)]


def hbar(items: list[tuple[str, int, int]], aria: str, fmt: Any = _usd, left: int = 150,
         w: int = 560) -> str:
    """Horizontal bars from zero; each item is (label, value, color index)."""
    if not items or max(v for _, v, _ in items) <= 0:
        return _none()
    right, row = 86, 24
    top = max(v for _, v, _ in items) * 1.02
    sc = (w - left - right) / top
    p = []
    for i, (label, v, c) in enumerate(items):
        y = 4 + row * i
        bw = max(v, 0) * sc
        p.append(f'<text class="muted" x="{left - 8}" y="{y + 15}" text-anchor="end">'
                 f'{_e(label)}</text><rect class="bar b{c}" x="{left}" y="{y + 3}" '
                 f'width="{max(bw, 1.5):.1f}" height="{row - 8}" rx="4"><title>{_e(label)}: '
                 f'{_e(fmt(v))}</title></rect><text x="{left + bw + 6:.1f}" y="{y + 15}">'
                 f'{_e(fmt(v))}</text>')
    return _svg(w, 8 + row * len(items), aria, "".join(p))


def stacked(labels: list[str], series: list[tuple[str, list[int]]], aria: str) -> str:
    """Stacked columns of cents, one column per label, one color per series."""
    totals = [sum(vs[i] for _, vs in series) for i in range(len(labels))]
    if not labels or max(totals) <= 0:
        return _none()
    w, h, left, bottom, pad = 560, 220, 52, 24, 14
    plot = h - bottom - pad
    ticks = nice_ticks(max(totals) / 100)
    top = ticks[-1] * 100
    step = (w - left - 8) / len(labels)
    p = []
    for tv in ticks:
        y = pad + plot - plot * tv * 100 / top
        p.append(f'<line class="{"axis" if tv == 0 else "grid"}" x1="{left}" x2="{w - 8}" '
                 f'y1="{y:.1f}" y2="{y:.1f}"/><text class="muted" x="{left - 6}" y="{y + 4:.1f}" '
                 f'text-anchor="end">${tv:,.0f}</text>')
    for i, label in enumerate(labels):
        x = left + i * step
        base = 0
        for k, (name, vs) in enumerate(series):
            v = vs[i]
            if v <= 0:
                continue
            y0 = pad + plot - plot * (base + v) / top
            bh = plot * v / top
            p.append(f'<rect class="bar b{k}" x="{x + 8:.1f}" y="{y0:.1f}" '
                     f'width="{max(step - 16, 1):.1f}" height="{bh:.1f}"><title>{_e(label)} '
                     f'{_e(name)}: {_e(money(v))}</title></rect>')
            base += v
        p.append(f'<text class="muted" x="{x + step / 2:.1f}" y="{h - 8}" '
                 f'text-anchor="middle">{_e(label)}</text><text x="{x + step / 2:.1f}" '
                 f'y="{pad + plot - plot * base / top - 5:.1f}" text-anchor="middle">'
                 f'{_e(_usd(base))}</text>')
    legend = "".join(f'<span><span class="sw b{k}"></span>{_e(n)}</span>'
                     for k, (n, _) in enumerate(series))
    return _svg(w, h, aria, "".join(p)) + f'<div class="legend">{legend}</div>'


def lines(series: list[tuple[str, list[float | None], int, bool]], labels: list[str], aria: str,
          unit: str = "", mark: int | None = None, mark_label: str = "", snap: int = 1) -> str:
    """One polyline per series (name, values, color index, dashed) over the labels, drawn in
    order so the last sits on top; a dashed vertical line at index mark."""
    vals = [v for _, vs, _, _ in series for v in vs if v is not None]
    if not vals or not labels:
        return _none()
    w, h, left, right, bottom, pad = 560, 230, 44, 14, 24, 14
    floor = math.floor(min(vals) / snap) * snap
    ticks = nice_ticks(max(vals) - floor)
    hi = floor + ticks[-1]
    plot_w, plot_h = w - left - right, h - bottom - pad
    stepx = plot_w / max(len(labels) - 1, 1)

    def y(v: float) -> float:
        return pad + plot_h - plot_h * (v - floor) / (hi - floor)

    p = []
    for tv in ticks:
        val = floor + tv
        p.append(f'<line class="{"axis" if tv == 0 else "grid"}" x1="{left}" x2="{w - right}" '
                 f'y1="{y(val):.1f}" y2="{y(val):.1f}"/><text class="muted" x="{left - 6}" '
                 f'y="{y(val) + 4:.1f}" text-anchor="end">{val:g}{_e(unit)}</text>')
    every = max(1, len(labels) // 7)
    for i, lab in enumerate(labels):
        if i % every == 0:
            p.append(f'<text class="muted" x="{left + i * stepx:.1f}" y="{h - 6}" '
                     f'text-anchor="middle">{_e(lab)}</text>')
    if mark is not None:
        x = left + mark * stepx
        p.append(f'<line class="chg" x1="{x:.1f}" x2="{x:.1f}" y1="{pad}" y2="{pad + plot_h}"/>'
                 f'<text x="{x + 4:.1f}" y="{pad + 10}">{_e(mark_label)}</text>')
    for name, vs, k, dashed in series:
        pts = [(i, left + i * stepx, y(v), v) for i, v in enumerate(vs) if v is not None]
        if len(pts) > 1:
            path = " ".join(f"{a:.1f},{b:.1f}" for _, a, b, _ in pts)
            p.append(f'<polyline class="ln l{k}{" dash" if dashed else ""}" points="{path}"/>')
        if not dashed:
            for i, a, b, v in pts:
                p.append(f'<circle class="pt f{k}" cx="{a:.1f}" cy="{b:.1f}" r="2.6"><title>'
                         f'{_e(name)}, {_e(labels[i])}: {v:g}{_e(unit)}</title></circle>')
    legend = "".join(f'<span><span class="sw f{k}"></span>{_e(n)}</span>'
                     for n, _, k, _ in series)
    return _svg(w, h, aria, "".join(p)) + f'<div class="legend">{legend}</div>'


def _wk(iso: str) -> str:
    return f"{MONTHS[int(iso[5:7]) - 1]} {int(iso[8:10])}"


def _card(c: dict[str, Any]) -> str:
    chips = "".join(f'<span class="chip">{_e(r)} x{n}</span>' for r, n in c["rules"].items())
    top = (f'{c["top_issue"]} {RULES[c["top_issue"]].short.lower()}: '
           f'{money(c["top_issue_recoverable"])} on {c["top_issue_count"]}'
           if c["top_issue"] else "no findings")
    return (f'<div class="card"><h3>{_e(c["carrier"])}</h3><div class="sub">{_e(c["mode"])}, '
            f'{_e(c["terms"])}, {_e(c["contract"])}</div><div class="big">'
            f'{_e(money(c["recoverable"]))}</div><div class="sub">recoverable, '
            f'{c["recoverable_pct"]:.2f}% of billed</div><dl>'
            f'<dt>Invoices</dt><dd>{c["invoices"]:,}</dd>'
            f'<dt>Billed</dt><dd>{_e(money(c["billed"]))}</dd>'
            f'<dt>Invoices with a finding</dt><dd>{c["flagged"]:,} ({c["error_rate"]}%)</dd>'
            f'<dt>Median days ship to invoice</dt><dd>{c["median_days_to_invoice"]}</dd>'
            f'</dl><p class="note" style="margin:10px 0 0">Top issue: {_e(top)}</p>'
            f'<div class="chips">{chips}</div></div>')


def to_html(a: Audit, s: Summary | None = None) -> str:
    s = s or summarize(a)
    t = s.totals
    names = sorted(c["carrier"] for c in s.carriers)
    tiles = "".join([
        _tile("Invoices audited", f"{t['invoices']:,}"),
        _tile("Billed", money(t["billed"])),
        _tile("Recoverable", money(t["recoverable"]), True),
        _tile("Of billed", f"{t['recoverable_pct']:.2f}%"),
        _tile("Invoices with a finding", f"{t['flagged']:,} ({t['flagged_pct']}%)"),
        _tile("Dispute lines", f"{t['dispute_lines']:,}"),
    ])
    stories = "".join(f'<p class="callout">{_e(x)}</p>' for x in story_lines(s)) or _none()
    month_chart = stacked([MONTHS[int(m["month"][5:]) - 1] for m in s.months],
                          [(n, [m["by_carrier"][n] for m in s.months]) for n in names],
                          "Recoverable by ship month and carrier")
    by_rule = hbar([(f"{rid} {RULES[rid].short}", r["recoverable"],
                     0 if r["severity"] == "error" else 3)
                    for rid, r in sorted(s.rules.items(), key=lambda kv: -kv[1]["recoverable"])
                    if r["recoverable"] > 0], "Recoverable by rule", left=210)
    cards = "".join(_card(c) for c in s.carriers)
    err_rate = hbar([(c["carrier"], round(c["error_rate"] * 10), k)
                     for k, c in enumerate(s.carriers)], "Share of invoices with a finding",
                    fmt=lambda v: f"{v / 10:g}%")
    score_rows = [[c["carrier"], c["mode"], f"{c['invoices']:,}", money(c["billed"]),
                   f"{c['flagged']:,}", f"{c['error_rate']}%", c["findings"],
                   money(c["recoverable"]), f"{c['recoverable_pct']:.2f}%",
                   c["top_issue"] or "-"] for c in s.carriers]

    fu = s.story.get("fuel")
    if fu:
        ser = fu["series"]
        labels = [_wk(x["week"]) for x in ser]
        mark = next((i for i, x in enumerate(ser) if x["week"] >= fu["change"]), None)
        fuel_chart = lines([("Contract table in effect", [x["contract_pct"] for x in ser], 1,
                             False),
                            ("Billed fuel, % of linehaul", [x["billed_pct"] for x in ser], 0,
                             False),
                            (f"Table effective {fu['old_effective']}",
                             [x["superseded_pct"] for x in ser], 2, True)],
                           labels, f"{fu['carrier']} fuel surcharge by ship week", "%", mark,
                           f"new table {_wk(fu['change'])}", snap=5)
        diesel = lines([("Diesel index, USD per gallon (synthetic)",
                         [float(x["diesel"]) for x in ser], 3, False)], labels,
                       "Synthetic diesel index by week", "", mark, "")
        fuel_months: dict[str, list[int]] = {}
        for r in a.rerates:
            if r.invoice.carrier != fu["carrier"] or r.status != "rated":
                continue
            row = fuel_months.setdefault(r.invoice.ship_date.isoformat()[:7], [0, 0, 0])
            row[0] += 1
            hits = [f for f in r.findings if f.rule == "FA003"]
            row[1] += len(hits)
            row[2] += sum(f.recoverable for f in hits)
        fuel_rows = [[m, f"{v[0]:,}", f"{v[1]:,}", money(v[2])]
                     for m, v in sorted(fuel_months.items())]
        fuel_html = (f'<p class="callout">{_e(story_lines(s)[0])}</p><div class="two"><div '
                     f'class="chartbox"><h3>{_e(fu["carrier"])} fuel surcharge by ship week'
                     f'</h3>{fuel_chart}</div><div class="chartbox"><h3>Diesel index by week'
                     f'</h3>{diesel}</div></div>'
                     + _table(["Ship month", "Rated invoices", "Fuel over contract",
                               "Overbilled"], fuel_rows))
    else:
        fuel_html = _none()
    fa3_other = [[f.invoice_id, f.carrier, money(f.billed or 0), money(f.expected or 0),
                  money(f.recoverable), f.evidence] for f in a.findings
                 if f.rule == "FA003" and (not fu or f.carrier != fu["carrier"])]

    dup_rows = [[f.invoice_id, f.carrier, r.invoice.pro_number, r.invoice.bol,
                 str(r.invoice.invoice_date), money(f.recoverable),
                 "paid" if r.invoice.paid_date else "open", f.evidence]
                for r in a.rerates for f in r.findings if f.rule == "FA001"]
    rule_rows = [[rid, r["severity"], r["title"], r["count"], money(r["recoverable"]),
                  ", ".join(f"{k} {v}" for k, v in r["carriers"].items()) or "-",
                  RULES[rid].recovers] for rid, r in s.rules.items()]
    lane_rows = [[ln["lane"], ", ".join(ln["carriers"]), f"{ln['invoices']:,}",
                  money(ln["billed"]), ln["findings"], money(ln["recoverable"])]
                 for ln in s.lanes[:20]]
    lane_bars = hbar([(ln["lane"], ln["recoverable"], 1) for ln in s.lanes[:10]],
                     "Top lanes by recoverable", left=80)
    month_rows = [[m["month"], f"{m['invoices']:,}", money(m["billed"]), m["findings"],
                   money(m["recoverable"])] for m in s.months]
    drows = dispute_rows(a)
    dfilt = ('<button type="button" class="on" data-k="all" aria-pressed="true">All '
             f'({len(drows)})</button>' + "".join(
                 f'<button type="button" data-k="{_e(n)}" aria-pressed="false">{_e(n)} '
                 f'({sum(1 for d in drows if d[0] == n)})</button>' for n in names))
    dtable = _table(["Carrier", "Invoice", "Pro", "Rule", "Billed", "Contract", "Overcharge",
                     "Fuel on it", "Dispute", "Evidence"],
                    [[d[0], d[1], d[2], d[6], d[8] or "-", d[9] or "-", d[10], d[11], d[12],
                      d[13]] for d in drows], 4, [d[0] for d in drows], "disputetable", 9)
    statuses = ", ".join(f"{k} {v:,}" for k, v in t["statuses"].items())
    nav = "".join(f'<a href="#{k}">{v}</a>' for k, v in TABS)
    head = ('<header><div><h1>freight-audit report</h1><div class="sub">Synthetic invoices, '
            f'{t["carriers"]} invented carriers, shipped {_e(t["first_ship"])} to '
            f'{_e(t["last_ship"])}' + (f', as of {_e(t["as_of"])}' if t["as_of"] else "")
            + f', freight-audit {__version__}</div></div>'
            f'<nav aria-label="Report sections">{nav}<button id="theme" type="button" '
            'aria-label="Switch light or dark theme">Theme</button></nav></header>')
    sections = f"""
<section id="overview"><div class="panel"><h2>Overview</h2><div class="tiles">{tiles}</div>
<p class="note" style="margin:12px 0 0">{t["findings"]} findings ({t["errors"]} error,
{t["warnings"]} warning). Status: {_e(statuses)}.</p></div>
<div class="panel"><h2>What stands out</h2>{stories}</div>
<div class="two"><div class="panel"><h2>Recoverable by ship month</h2>{month_chart}</div>
<div class="panel"><h2>Recoverable by rule</h2>{by_rule}</div></div></section>
<section id="carriers" hidden><div class="panel"><h2>Carrier scorecards</h2><p class="note">
Sorted by recoverable dollars. Top issue is the rule with the most recoverable dollars.</p>
<div class="cards">{cards}</div></div>
<div class="two"><div class="panel"><h2>Invoices with a finding</h2>{err_rate}</div>
<div class="panel"><h2>Scorecard table</h2>{_table(["Carrier", "Mode", "Invoices", "Billed",
"Flagged", "Rate", "Findings", "Recoverable", "% billed", "Top"], score_rows, 2)}</div></div>
</section>
<section id="fuel" hidden><div class="panel"><h2>Fuel surcharge</h2><p class="note">Fuel is
re-rated from the contract table in effect on the ship date and the diesel index for the ship
week (the Monday on or before it). The index is synthetic.</p>{fuel_html}</div>
<div class="panel"><h2>Other fuel findings</h2>{_table(["Invoice", "Carrier", "Billed",
"Contract", "Over", "Evidence"], fa3_other, 2, wide=5) if fa3_other else _none()}</div>
</section>
<section id="duplicates" hidden><div class="panel"><h2>Duplicate billing</h2><p class="note">
The same pro billed twice by a carrier, or the same BOL, carrier and total within
{t["duplicate_window_days"]} days under a new pro. The whole second invoice is
recoverable.</p>{_table(["Invoice", "Carrier", "Pro", "BOL", "Invoice date", "Amount",
"Paid", "Evidence"], dup_rows, 5, wide=7) if dup_rows else _none()}</div></section>
<section id="rules" hidden><div class="panel"><h2>Rules</h2>{_table(["Rule", "Severity",
"Title", "Count", "Recoverable", "By carrier", "Recovers"], rule_rows, 3)}</div>
<div class="panel"><h2>By ship month</h2>{_table(["Month", "Invoices", "Billed", "Findings",
"Recoverable"], month_rows)}</div></section>
<section id="lanes" hidden><div class="two"><div class="panel"><h2>Top lanes by recoverable
</h2>{lane_bars}</div><div class="panel"><h2>Lanes</h2><p class="note">Origin and destination
3-digit zip prefixes; top 20 of {t["lanes"]}.</p>{_table(["Lane", "Carriers", "Invoices",
"Billed", "Findings", "Recoverable"], lane_rows, 2)}</div></div></section>
<section id="disputes" hidden><div class="panel"><h2>Dispute file</h2><p class="note">Every
finding with money to recover, with its evidence: the same rows as dispute.csv. Overcharge
plus fuel on it is the dispute amount.</p><div class="filters" id="dfilter">{dfilt}</div>
{dtable}</div></section>
<section id="method" hidden><div class="panel"><h2>Method</h2>
<p>Each invoice is matched to the shipper's record by pro number and re-rated against the
carrier's contract: lane rate per hundredweight by class and weight break (with deficit weight
rating), discount, minimum charge, truckload rate per mile or flat, parcel zone rates, the
fuel surcharge from the table in effect on the ship date and the diesel index for the ship week, and
accessorials at contract prices when they were requested.</p>
<p>Linehaul variance is split along one chain: billed, then the contract rate at the billed
weight and class (FA002), then at the audited weight (FA007), then at the shipment's class
(FA008). Each step carries the fuel on its difference, so the parts add up to the whole.
Underbilled amounts are shown in the re-rate but never netted against overcharges.</p>
<p>Settings: tolerance {money(t["tolerance"])}, weight tolerance
{_e(t["weight_tolerance_pct"])}%, duplicate window {t["duplicate_window_days"]} days.
Money is held in integer cents and rounded half up once per charge.</p>
<p class="note">{_e(NOTE)}</p></div></section>"""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>freight-audit report</title><style>{BASE_CSS}{EXTRA_CSS}</style></head>"
            f'<body><div class="wrap">{head}<main>{sections}</main>'
            f"<footer>{_e(NOTE)}</footer></div>"
            f"<script>{JS}</script></body></html>\n")
