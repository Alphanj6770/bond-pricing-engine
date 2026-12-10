"""Settlement resolution: eligibility, accrued interest, entitlement-gap rule."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from bondforge.contract.schedule import CompiledContract
from bondforge.conventions.daycount import year_fraction
from bondforge.errors import MaturedError, SettlementError


@dataclass(frozen=True)
class ResolvedBond:
    contract: CompiledContract
    settlement: date
    first_live: int  # index of the first period whose payment is strictly after settlement
    accrued: Fraction  # exact
    flows: tuple[tuple[date, Fraction], ...]  # eligible (payment_date, amount), one per period

    @property
    def spec_id(self) -> str:
        return self.contract.spec.bond_id


def default_settlement(contract: CompiledContract, valuation_date: date) -> date:
    """T+n business days from the valuation date (T+0 rolls FOLLOWING)."""
    return contract.calendar.add_business_days(valuation_date, contract.spec.settlement_lag)


def resolve_settlement(contract: CompiledContract, settlement: date) -> ResolvedBond:
    spec = contract.spec
    periods = contract.periods

    def err(msg: str, cls: type[SettlementError] = SettlementError) -> SettlementError:
        return cls(msg, bond_id=spec.bond_id, field="settlement_date")

    if settlement < spec.accrual_start:
        raise err(f"settlement {settlement} is before accrual start {spec.accrual_start}")
    if settlement >= periods[-1].payment_date:
        raise err(f"settlement {settlement} is on/after final payment {periods[-1].payment_date}", MaturedError)
    # Entitlement gap: between an adjusted payment date and its unadjusted accrual end.
    for p in periods:
        lo, hi = sorted((p.payment_date, p.accrual_end))
        if lo != hi and lo <= settlement < hi:
            raise err(
                f"settlement {settlement} falls in the payment/accrual gap [{lo}, {hi}); "
                "entitlement in that window is not supported"
            )
    first_live = next(i for i, p in enumerate(periods) if p.payment_date > settlement)
    cur = periods[first_live]
    assert cur.accrual_start <= settlement < cur.accrual_end, "gap rule should guarantee this"

    if spec.is_zero:
        accrued = Fraction(0)
    else:
        assert spec.day_count is not None
        yf = year_fraction(spec.day_count, cur.accrual_start, settlement, refs=cur.refs, freq=spec.frequency)
        accrued = spec.notional * spec.coupon_rate * yf

    flows = tuple((periods[i].payment_date, contract.flow_amount(i)) for i in range(first_live, len(periods)))
    return ResolvedBond(contract, settlement, first_live, accrued, flows)
