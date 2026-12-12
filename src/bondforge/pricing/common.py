"""Checks shared by every pricing engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from bondforge.contract.settlement import ResolvedBond
from bondforge.errors import CurveDomainError, SettlementError, ValidationError
from bondforge.market.curve import CompiledCurve
from bondforge.models import MAX_TOTAL_SHIFT


def check_compatible(
    rb: ResolvedBond, curve: CompiledCurve, shift: float, *, allow_curve_substitution: bool = False
) -> None:
    """Shared by every engine. A bond is priced on the curve it names (`spec.curve_id`); passing a different curve is
    an error unless the caller says so explicitly (`allow_curve_substitution=True`, e.g. "what if this corporate bond
    were discounted on the sovereign curve"). Scenario curves keep their identity, so shocks never need the override."""
    spec = rb.contract.spec
    if curve.curve_id != spec.curve_id and not allow_curve_substitution:
        raise CurveDomainError(
            f"bond names curve {spec.curve_id!r} but was given curve {curve.curve_id!r}; "
            "pass allow_curve_substitution=True to price on a different curve deliberately",
            bond_id=spec.bond_id,
            field="curve_id",
        )
    if curve.currency != spec.currency:
        raise CurveDomainError(
            f"bond currency {spec.currency} != curve {curve.curve_id} currency {curve.currency}",
            bond_id=spec.bond_id,
            field="currency",
        )
    if rb.settlement < curve.valuation_date:
        raise SettlementError(
            f"settlement {rb.settlement} is before the market valuation date {curve.valuation_date}; "
            "re-resolve the portfolio for this market",
            bond_id=spec.bond_id,
            field="settlement_date",
        )
    last = rb.flows[-1][0]
    if last > curve.last_date:
        raise CurveDomainError(
            f"curve {curve.curve_id} ends {curve.last_date}, before the last payment {last}",
            bond_id=spec.bond_id,
            field="curve_id",
        )
    if not abs(shift) <= MAX_TOTAL_SHIFT:
        raise ValidationError(f"total curve shift {shift} exceeds {MAX_TOTAL_SHIFT}", field="shift")


@dataclass(frozen=True)
class CashflowRow:
    payment_date: date
    amount: float
    df: float
    pv: float


@dataclass(frozen=True)
class PriceResult:
    bond_id: str
    engine: str
    settlement: date
    dirty: float
    accrued: float
    clean: float
    notional: float
    dirty_per_100: float
    clean_per_100: float
    cashflows: tuple[CashflowRow, ...] = ()


def to_fraction_shift(bp: int | Fraction) -> Fraction:
    return Fraction(bp) / 10_000
