"""The fifteen audit rules, FA001 to FA015."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    id: str
    severity: str
    short: str
    title: str
    recovers: str


RULES: dict[str, Rule] = {r.id: r for r in (
    Rule("FA001", "error", "Duplicate billing",
         "Duplicate billing (same pro, or same BOL, carrier and total within "
         "the window)", "the whole invoice"),
    Rule("FA002", "error", "Linehaul over contract",
         "Linehaul over the contract rate", "overcharge plus fuel on it"),
    Rule("FA003", "error", "Fuel over contract",
         "Fuel surcharge over the contract table for the ship week",
         "fuel overcharge"),
    Rule("FA004", "error", "Accessorial not in contract",
         "Accessorial not in the contract", "the line"),
    Rule("FA005", "error", "Accessorial not requested",
         "Accessorial billed but not requested on the shipment", "the line"),
    Rule("FA006", "error", "Accessorial over price",
         "Accessorial over the contract price", "amount over the price"),
    Rule("FA007", "error", "Billed weight over",
         "Billed weight over shipment weight beyond tolerance",
         "re-rate difference plus fuel on it"),
    Rule("FA008", "warning", "Class mismatch",
         "Freight class differs from the shipment record",
         "re-rate difference plus fuel on it, when positive"),
    Rule("FA009", "error", "Unknown shipment",
         "Invoice for a shipment not in the shipment records",
         "the whole invoice"),
    Rule("FA010", "error", "Ship after invoice",
         "Ship date after the invoice date", "nothing (data fix)"),
    Rule("FA011", "warning", "Late invoice",
         "Invoice later than the contract billing window",
         "nothing (contract question)"),
    Rule("FA012", "warning", "Early-pay discount missed",
         "Early-payment discount missed", "the discount"),
    Rule("FA013", "error", "Lines do not sum",
         "Invoice lines do not sum to the total", "total over the lines"),
    Rule("FA014", "error", "Negative amount",
         "Negative amount on a charge line", "nothing (needs a credit memo)"),
    Rule("FA015", "error", "Future date",
         "Ship or invoice date after the as-of date", "nothing (data fix)"),
)}

STOPS_RATING = ("FA001", "FA009", "FA015")
