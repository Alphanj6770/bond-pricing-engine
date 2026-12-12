"""Plain-Python float64 baseline: same resolved inputs as the batch engine, one flow at a time."""

from __future__ import annotations

import math

from bondforge.contract.settlement import ResolvedBond
from bondforge.errors import NumericalError
from bondforge.market.curve import CompiledCurve
from bondforge.pricing.common import CashflowRow, PriceResult, check_compatible


def price_scalar(
    rb: ResolvedBond,
    curve: CompiledCurve,
    shift: float = 0.0,
    audit: bool = False,
    *,
    allow_curve_substitution: bool = False,
) -> PriceResult:
    check_compatible(rb, curve, shift, allow_curve_substitution=allow_curve_substitution)
    spec = rb.contract.spec
    ls, ts = curve.log_df(rb.settlement), curve.time(rb.settlement)
    pvs: list[float] = []
    rows: list[CashflowRow] = []
    for d, amt in rb.flows:
        a = float(amt)
        if amt > 0 and not a > 0.0:
            raise NumericalError("positive amount underflowed in float64", bond_id=spec.bond_id)
        df = math.exp(curve.log_df(d) - ls - shift * (curve.time(d) - ts))
        pv = a * df
        if not math.isfinite(pv) or (a > 0 and not pv > 0.0):
            raise NumericalError(f"non-finite or underflowed PV on {d}", bond_id=spec.bond_id)
        pvs.append(pv)
        if audit:
            rows.append(CashflowRow(d, a, df, pv))
    dirty = math.fsum(pvs)
    accrued = float(rb.accrued)
    clean = dirty - accrued
    n = float(spec.notional)
    if not (math.isfinite(dirty) and math.isfinite(clean)):
        raise NumericalError("non-finite price", bond_id=spec.bond_id)
    return PriceResult(
        spec.bond_id,
        "float64_scalar",
        rb.settlement,
        dirty,
        accrued,
        clean,
        n,
        100 * dirty / n,
        100 * clean / n,
        tuple(rows),
    )
