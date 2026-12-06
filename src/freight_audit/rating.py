"""Re-rate a shipment against its contract: weight breaks, class, discount, minimum, fuel."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from freight_audit.contract import Contract, FuelTable
from freight_audit.money import HUNDRED, dollars_to_cents, pct_of, round_cents


@dataclass(frozen=True)
class Rated:
    linehaul: int
    basis: str


def _net(contract: Contract, gross: Decimal) -> tuple[int, bool]:
    """Apply the discount, round to the cent, then the minimum charge. True if the minimum won."""
    net = dollars_to_cents(gross * (HUNDRED - contract.discount_pct) / HUNDRED)
    return (contract.minimum, True) if net < contract.minimum else (net, False)


def ltl_gross(breaks: tuple[int, ...], rates: tuple[Decimal, ...], weight: int
              ) -> tuple[Decimal, int, int]:
    """Gross charge before discount, rated as the cheaper of the actual weight at its break or
    any higher break's minimum weight at that break's rate (deficit weight rating).
    Returns (gross dollars, break index used, weight charged)."""
    idx = max(i for i, b in enumerate(breaks) if b <= weight)
    best = rates[idx] * weight / HUNDRED
    used, charged = idx, weight
    for j in range(idx + 1, len(breaks)):
        c = rates[j] * breaks[j] / HUNDRED
        if c < best:
            best, used, charged = c, j, breaks[j]
    return best, used, charged


def rate_ltl(contract: Contract, origin: str, dest: str, weight: int, cls: str) -> Rated | None:
    lane = contract.ltl_lanes.get((origin, dest))
    if lane is None or cls not in lane.rates:
        return None
    rates = lane.rates[cls]
    gross, used, charged = ltl_gross(contract.breaks, rates, weight)
    cents, minimum = _net(contract, gross)
    brk = contract.breaks[used]
    how = (f"class {cls}, {weight:,} lb at {rates[used]}/cwt"
           if charged == weight else
           f"class {cls}, {weight:,} lb rated as {charged:,} lb at {rates[used]}/cwt (deficit)")
    tail = f" ({brk:,} lb break), {contract.discount_pct}% discount"
    return Rated(cents, how + tail + (", minimum charge" if minimum else ""))


def rate_ftl(contract: Contract, origin: str, dest: str) -> Rated | None:
    lane = contract.ftl_lanes.get((origin, dest))
    if lane is None:
        return None
    if lane.flat is not None:
        gross = Decimal(lane.flat) / HUNDRED
        how = f"flat lane rate {lane.flat // 100:,}.{lane.flat % 100:02d}"
    else:
        assert lane.per_mile is not None
        gross = lane.per_mile * lane.miles
        how = f"{lane.miles:,} mi at {lane.per_mile}/mi"
    cents, minimum = _net(contract, gross)
    if contract.discount_pct:
        how += f", {contract.discount_pct}% discount"
    return Rated(cents, how + (", minimum charge" if minimum else ""))


def rate_parcel(contract: Contract, origin: str, dest: str, weight: int, pieces: int
                ) -> Rated | None:
    zone = contract.parcel_zones.get((origin, dest))
    if zone is None:
        return None
    zr = contract.zone_rates[zone]
    gross = zr.per_piece * pieces + zr.per_lb * weight
    cents, minimum = _net(contract, gross)
    return Rated(cents, f"zone {zone}, {pieces} pc at {zr.per_piece} + {weight:,} lb at "
                        f"{zr.per_lb}, {contract.discount_pct}% discount"
                        + (", minimum charge" if minimum else ""))


def rate(contract: Contract, origin: str, dest: str, weight: int, cls: str, pieces: int
         ) -> Rated | None:
    if contract.mode == "LTL":
        return rate_ltl(contract, origin, dest, weight, cls)
    if contract.mode == "FTL":
        return rate_ftl(contract, origin, dest)
    return rate_parcel(contract, origin, dest, weight, pieces)


def fuel_charge(contract: Contract, table: FuelTable, price: Decimal, linehaul: int,
                origin: str, dest: str) -> int:
    """Fuel for one shipment: a percent of linehaul, or a rate per mile for truckload."""
    value = table.value_for(price)
    if table.basis == "percent":
        return pct_of(linehaul, value)
    lane = contract.ftl_lanes[(origin, dest)]
    return round_cents(value * lane.miles * HUNDRED)


def fuel_basis(table: FuelTable, price: Decimal) -> str:
    v = table.value_for(price)
    unit = "%" if table.basis == "percent" else "/mi"
    return f"diesel {price} -> {v}{unit} (table effective {table.effective})"


def superseded_match(contract: Contract, ship: date, price: Decimal, linehaul: int,
                     billed_fuel: int, origin: str, dest: str) -> FuelTable | None:
    """An older fuel table that reproduces the billed fuel exactly, if the carrier used one."""
    current = contract.fuel_table(ship)
    for t in reversed(contract.fuel):
        if t is current or (current and t.effective > current.effective):
            continue
        if fuel_charge(contract, t, price, linehaul, origin, dest) == billed_fuel:
            return t
    return None
