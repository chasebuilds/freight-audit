# freight-audit

[![ci](https://github.com/chasebuilds/freight-audit/actions/workflows/ci.yml/badge.svg)](https://github.com/chasebuilds/freight-audit/actions) ![python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue) ![license MIT](https://img.shields.io/badge/license-MIT-green)

Carrier freight invoice audit on synthetic data, modeled on how shippers and freight payment
teams check carrier bills before paying them. It reads three CSV files, the carrier invoices,
their accessorial lines and the shipper's own shipment records, plus a weekly diesel index and
one contract file per carrier, and re-rates every invoice against its contract: lane rate per
hundredweight by freight class and weight break (with deficit weight rating), discount, minimum
charge, truckload rate per mile or flat, parcel zone rates, the fuel surcharge from the table in
effect on the ship date, accessorials at contract prices, and payment terms. Fifteen rules,
`FA001` to `FA015`, catch duplicates, overcharges and bad records. The output is a per-invoice
re-rate, carrier scorecards, totals by carrier, rule, lane and month, a dispute file with the
evidence for every overcharge, and text, JSON, CSV and a single-file HTML report with inline
SVG charts, tabs, and light and dark themes.

**Who it's for:** logistics finance analysts, AP and freight payment teams, and SMB controllers
who pay carrier invoices and want to know what they were overbilled, by whom and why, with the
evidence a carrier will accept, before building a full audit program or hiring a payment
service.

**All data in this repository is synthetic.** The demo comes from a seeded generator in the repo.
It describes no real carrier, shipper or shipment: the four carriers (Alder LTL, Birch Freight,
Cedar Truckload and Dogwood Parcel) are invented, and so is every pro number, BOL and invoice.
The contract rates, fuel tables and accessorial prices are invented and are not any carrier's
tariff. The diesel index is invented too (every row is labelled `SYNTHETIC-DIESEL`); it is not a
published fuel price series. To audit real bills, load your own contracts and your own index in
the same shape.

**Not legal or accounting advice.** It reads invoices and contracts you give it and does the
arithmetic. Whether a charge can be disputed, how far back, and whether a late invoice can be
refused depend on your contracts and on the law that governs them. The tolerances in
`audit.toml` are example values: set them to your own audit policy.

![Overview of the freight-audit report, light theme](docs/overview-light.png)

![Birch Freight fuel surcharge against its contract, dark theme](docs/fuel-dark.png)

[Live example report](https://chasebuilds.github.io/freight-audit/example-report.html) (the committed demo, rendered from synthetic data).

## What it answers

Numbers below are from the committed synthetic demo (`examples/demo/`, 4 carriers, ship dates 2026-01-05 to 2026-06-30, as of 2026-08-15).

- What was billed, and what was it worth? 2,422 invoices billed $1,507,004.41. $19,542.63 of it (1.30%) is recoverable, on 410 dispute lines. 428 invoices (17.7%) have a finding: 406 errors and 22 warnings. Every rule fires exactly the number of times the generator planted it, and nothing else fires.
- What changed, and when? This is the planted story. Birch Freight's contract moved to a new fuel table on 2026-04-06, but all 305 of its invoices for freight shipped since then still bill the superseded table, to the cent: $5,926.95 of fuel over contract. Before the change, 0 of 324 were off. With it, 51.7% of Birch's invoices have a finding, against 5.0% to 6.0% for the other three carriers.
- Was anything billed twice? Alder LTL billed 11 shipments a second time under a new pro number, 18 to 40 days after the first invoice, for $5,014.72; 11 of the second bills were already paid ($5,014.72). A pro-number match alone would miss all of them: they are caught by the same BOL, carrier and total inside a 60-day window. 3 more invoices repeat a pro number that was already billed (Dogwood Parcel), $110.83.
- Which carrier costs the most to check? By dollars, Birch Freight ($6,935.78 recoverable, 2.65% of its billing), then Alder LTL ($6,877.30, 2.20%). Cedar Truckload bills the most ($901,966.52) but its errors are rarer: 13 invoices, $5,270.07, mostly linehaul over the contract rate per mile ($2,837.45).
- Where is the money outside the story? Linehaul over contract (16 invoices, $2,968.43), invoices with no shipment record (6, $2,897.62), billed weight over the shipment weight (10, $646.08), accessorials not in the contract, not requested or over price (31 lines, $1,172.53), class higher than the shipment record (8, $258.20; one sits on a minimum charge and costs nothing), early-payment discounts not taken (9, $199.89) and totals that do not add up (7, $193.00).
- What should not be paid until it is fixed? 4 invoices are dated before their shipment, 4 are dated after the as-of day, 4 carry a negative charge line instead of a credit memo, and 5 arrived later than the contract's billing window.

- Stdlib only at runtime (Python 3.11+). No dependencies.
- 1,100+ tests (the suite collects at least 1,100), ruff clean. The count overstates the
  number of distinct behaviors tested: about 380 are repo hygiene, mostly one check repeated per
  file, and about 60 check the committed demo files byte for byte. The other 680 or so are
  hand-worked rating examples (weight breaks, deficit weight, minimums, fuel steps), a positive
  and a near-miss case for every rule, loader, contract and settings errors, accounting
  invariants per carrier, README claims checked against real output, and four more generator
  seeds whose planted errors must also be found exactly.
- Money is integer cents end to end. Rates are `Decimal` read from quoted strings (a float in a
  contract is an error), each charge is rounded half up once, and no sum ever goes through a
  float.
- Everything is deterministic: the generator is seeded with `random.Random(int)` and every check is plain code.
- Related: [wrvu-prod](https://github.com/chasebuilds/wrvu-prod), physician productivity, and
  [loss-triangle](https://github.com/chasebuilds/loss-triangle), insurance loss reserving,
  built the same way.

## Quickstart

```text
pip install -e ".[dev]"
freight-audit demo examples/demo
freight-audit check examples/demo
freight-audit check examples/demo --rule FA003
freight-audit report examples/demo
freight-audit report examples/demo --format html -o report.html
freight-audit report examples/demo --format json
freight-audit rerate examples/demo -o rerate.csv
freight-audit dispute examples/demo --carrier "Birch Freight" -o birch-dispute.csv
freight-audit settings -o audit.toml
freight-audit report my-folder --as-of 2026-10-15
freight-audit rules
```

`check` prints every finding as CSV and exits 1 when any error-level finding exists. `--as-of`
sets the day after which a ship or invoice date is in the future (`FA015`); without it the value
in `audit.toml` is used, and with neither `FA015` is skipped. `--settings` points at another
settings file.

## Input

One folder holds everything:

`invoices.csv`, one row per carrier invoice: `invoice_id, carrier, pro_number, bol, ship_date,
invoice_date, origin_zip3, dest_zip3, mode, weight_lb, freight_class, linehaul, fuel, total,
paid_date, paid_amount`. Mode is `LTL`, `FTL` or `parcel`; freight class is required for LTL
and blank otherwise. `paid_date` and `paid_amount` are blank until the invoice is paid.

`accessorials.csv`, the accessorial lines: `invoice_id, code, amount`.

`shipments.csv`, the shipper's own records: `pro_number, bol, weight_lb, pieces,
freight_class, delivery_date, accessorials`. The last column lists the accessorials that were
actually requested, separated by `;` (for example `LFTD;APPT`).

`diesel_index.csv`: `week_start, usd_per_gal, series`, one row per Monday.

`contracts/*.toml`, one per carrier: carrier, mode and effective date; `[terms]` with
`net_days`, `early_pay_pct`, `early_pay_days` and `invoice_window_days`; the rate section for
the mode (`[ltl]` with `discount_pct`, `minimum`, `breaks` and `[[ltl.lanes]]` with a rate row
per class, `[ftl]` lanes with `miles` and `per_mile` or `flat`, `[parcel]` lanes with a `zone`
and zone rates); one or more `[[fuel]]` tables, each with an `effective` date, a `basis`
(`percent` of linehaul, or `per_mile` for truckload) and steps keyed to the diesel price; and
`[accessorials.CODE]` with `price` and `requires_request`. The four demo contracts show every
field.

`audit.toml` (optional): `as_of`, `tolerance`, `weight_tolerance_pct` and
`duplicate_window_days`. Money is written with two decimals and no symbols; dates are
`YYYY-MM-DD`. A row that cannot be read stops the run with its file, line and column; the audit
does not guess at a value.

## Definitions

| Term | Meaning |
| --- | --- |
| re-rate | the charge the contract allows for the shipment: linehaul, fuel and allowed accessorials |
| weight break | the LTL rate per hundredweight (cwt, 100 lb) steps down as weight rises past each break |
| deficit weight | if billing at the next break's minimum weight is cheaper, that is the rate; the cheapest of all higher breaks wins |
| audited weight | the billed weight if it is within weight_tolerance_pct of the shipment record, else the shipment record |
| fuel surcharge | the step of the fuel table in effect on the ship date for the diesel price of the ship week (the Monday on or before it), as a percent of linehaul or a rate per mile |
| chain | linehaul variance is split in order: billed, contract at billed weight and class (FA002), at audited weight (FA007), at the shipment class (FA008); each step carries the fuel on its difference and starts no higher than the billed linehaul, so the chain never claims more than was billed |
| recoverable | the money to dispute for a finding: the overcharge plus the fuel on it, the whole invoice for a duplicate or a bill with no shipment record (a total-over-lines finding on that invoice then claims nothing more), the line for a disallowed accessorial, the early-pay discount on the part of the invoice not already in dispute |
| dispute line | a finding with recoverable money; the dispute file lists each one with the billed amount, the contract amount and the evidence |
| error rate | the share of a carrier's invoices with at least one finding |
| top issue | the rule with the most recoverable dollars for a carrier (by count when nothing is recoverable) |
| tolerance | money differences at or below this amount are not findings |
| duplicate window | a second bill with the same BOL, carrier and total within duplicate_window_days is a duplicate; the same pro is a duplicate at any distance |

Underbilled amounts show in the re-rate as a negative variance but are never netted against
overcharges. Fuel is not applied to accessorials. Money is held in integer cents, rates as
`Decimal`, and each charge is rounded half up once.

## Rules

| Rule | Severity | What it flags |
| --- | --- | --- |
| FA001 | error | Duplicate billing (same pro, or same BOL, carrier and total within the window) |
| FA002 | error | Linehaul over the contract rate |
| FA003 | error | Fuel surcharge over the contract table for the ship week |
| FA004 | error | Accessorial not in the contract |
| FA005 | error | Accessorial billed but not requested on the shipment |
| FA006 | error | Accessorial over the contract price |
| FA007 | error | Billed weight over shipment weight beyond tolerance |
| FA008 | warning | Freight class differs from the shipment record |
| FA009 | error | Invoice for a shipment not in the shipment records |
| FA010 | error | Ship date after the invoice date |
| FA011 | warning | Invoice later than the contract billing window |
| FA012 | warning | Early-payment discount missed |
| FA013 | error | Invoice lines do not sum to the total |
| FA014 | error | Negative amount on a charge line |
| FA015 | error | Ship or invoice date after the as-of date |

`FA001`, `FA009` and `FA015` stop the re-rate for that invoice, since there is nothing to rate
against. An invoice can carry several findings; the parts of the chain never count the same
dollar twice.

## Output

`freight-audit demo` writes the inputs and `out/` with `report.txt`, `report.json`,
`report.html`, `findings.csv` (every finding), `rerate.csv` (every invoice: billed against
expected linehaul, fuel, accessorials and total, the variance, the recoverable amount, the rules
and the rating basis) and `dispute.csv` (one row per finding with money to recover: carrier,
invoice, pro, BOL, dates, rule, billed, contract, overcharge, fuel on the overcharge, dispute
amount, evidence and the contract file). JSON keeps money in integer cents.

## Scope

This is an audit sketch built from general knowledge of how shippers check carrier freight
bills. It is modeled on that practice, but it is not a freight payment service, not a rating
engine for any real tariff and not legal or accounting advice. It does not read real carrier
tariffs, dimensional weight rules, reweigh or inspection certificates, or claims for loss and
damage. Do not use its numbers to short-pay a carrier without checking your contract.

## Development

```text
python -m venv .venv
.venv/bin/pip install -e ".[dev]"     # on Windows: .venv\Scripts\pip
ruff check .
python -m pytest
```

The demo is regenerated byte for byte by `freight-audit demo examples/demo`; a test compares
it with the committed files, and `docs/example-report.html` is the same file as
`examples/demo/out/report.html`.
