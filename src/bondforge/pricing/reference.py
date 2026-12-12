"""High-precision Decimal reference. Rebuilt from exact Fractions inside an explicit context.

Nothing here depends on the ambient `decimal` context: every operation runs inside `decimal_context(prec)`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Context, Decimal, DivisionByZero, InvalidOperation, Overflow, localcontext
from fractions import Fraction

from bondforge.contract.settlement import ResolvedBond
from bondforge.market.curve import CompiledCurve
from bondforge.models import QuoteType
from bondforge.pricing.common import check_compatible

DEFAULT_PRECISION = 50


def decimal_context(prec: int) -> Context:
    """Explicit context for every Decimal operation; callers must not rely on the ambient one."""
    return Context(
        prec=prec,
        rounding=ROUND_HALF_EVEN,
        Emin=-999_999,
        Emax=999_999,
        traps=[InvalidOperation, DivisionByZero, Overflow],
    )


def _dec(x: Fraction) -> Decimal:
    """Exact-rational -> Decimal, rounded once in the current context."""
    return Decimal(x.numerator) / Decimal(x.denominator)


@dataclass(frozen=True)
class RefResult:
    bond_id: str
    precision: int
    settlement: date
    dirty: Decimal
    accrued: Decimal
    clean: Decimal
    notional: Decimal
    dirty_per_100: Decimal
    clean_per_100: Decimal
    dfs: tuple[Decimal, ...]  # settlement-normalised discount factors, per flow


def price_reference(
    rb: ResolvedBond,
    curve: CompiledCurve,
    shift: Fraction = Fraction(0),
    prec: int = DEFAULT_PRECISION,
    *,
    allow_curve_substitution: bool = False,
) -> RefResult:
    check_compatible(rb, curve, float(shift), allow_curve_substitution=allow_curve_substitution)
    with localcontext(decimal_context(prec)):
        days = curve.node_days
        logs: list[Decimal] = [Decimal(0)]
        for n, v in zip(days[1:], curve.node_values[1:], strict=True):
            assert v is not None
            if curve.quote_type is QuoteType.CONTINUOUS_ZERO_RATE:
                logs.append(_dec(-v * Fraction(n, 365)))
            else:
                logs.append(_dec(v).ln())

        def log_df(d: date) -> Decimal:
            n = curve.days(d)
            j = max(i for i, x in enumerate(days) if x <= n)
            if j == len(days) - 1:
                return logs[j]
            w = Decimal(n - days[j]) / Decimal(days[j + 1] - days[j])
            return (1 - w) * logs[j] + w * logs[j + 1]

        def t(d: date) -> Decimal:
            return Decimal(curve.days(d)) / Decimal(365)

        sh = _dec(shift)
        ls, ts = log_df(rb.settlement), t(rb.settlement)
        dfs = [(log_df(d) - ls - sh * (t(d) - ts)).exp() for d, _ in rb.flows]
        dirty = sum((_dec(a) * df for (_, a), df in zip(rb.flows, dfs, strict=True)), Decimal(0))
        accrued = _dec(rb.accrued)
        clean = dirty - accrued
        n_ = _dec(rb.contract.spec.notional)
        return RefResult(
            rb.contract.spec.bond_id,
            prec,
            rb.settlement,
            dirty,
            accrued,
            clean,
            n_,
            100 * dirty / n_,
            100 * clean / n_,
            tuple(dfs),
        )
