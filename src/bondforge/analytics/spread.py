"""Z-spread: the constant continuously-compounded spread over the bond's own curve that reprices a market quote.

    P_dirty(z) = sum_i CF_i * DF(d_i) / DF(s) * exp(-z * tau_i),   tau_i = ACT/365F(settlement, d_i)

This is exactly the engine's parallel `shift` (the same term pricing uses for `--shift-bp`), so a Z-spread can be fed
back into `price --shift-bp` and reprices the quote. P is strictly decreasing in z because every eligible cash flow is
positive and strictly after settlement, so the root is unique. The solver works on log P (overflow-free) and the
result is accepted only if the *engine's own* float64 scalar price at z matches the target to 1e-12 relative.

Supported domain: |z| <= MAX_TOTAL_SHIFT (105%), the bound every pricing path enforces. A quote that needs a spread
outside it raises `SpreadOutOfDomainError`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq

from bondforge.contract.settlement import ResolvedBond
from bondforge.errors import SolverError, SpreadOutOfDomainError, ValidationError
from bondforge.market.curve import CompiledCurve
from bondforge.models import MAX_TOTAL_SHIFT
from bondforge.pricing.common import check_compatible
from bondforge.pricing.scalar import price_scalar

CONVENTION = "CONTINUOUS_ACT365F_OVER_CURVE"
RESIDUAL_TOL = 1e-12


@dataclass(frozen=True)
class ZSpreadResult:
    z_spread: float  # decimal, continuously compounded (0.0125 = 125 bp)
    target_dirty: float
    model_dirty_at_zero_spread: float
    repriced_dirty: float  # the engine's scalar price at z_spread (the acceptance check)
    convention: str = CONVENTION

    @property
    def z_spread_bp(self) -> float:
        return self.z_spread * 1e4


def z_spread(rb: ResolvedBond, curve: CompiledCurve, target_dirty: float) -> ZSpreadResult:
    spec = rb.contract.spec
    if not (math.isfinite(target_dirty) and target_dirty > 0):
        raise ValidationError(
            f"target dirty amount must be positive and finite, got {target_dirty}", bond_id=spec.bond_id
        )
    check_compatible(rb, curve, 0.0)
    ls, ts = curve.log_df(rb.settlement), curve.time(rb.settlement)
    x, tau = [], []
    for d, amt in rb.flows:
        if amt > 0:
            x.append(math.log(float(amt)) + curve.log_df(d) - ls)
            tau.append(curve.time(d) - ts)
    xs, taus = np.array(x), np.array(tau)
    ln_t = math.log(target_dirty)

    def g(z: float) -> float:
        e = xs - z * taus
        mx = float(e.max())
        return mx + math.log(float(np.exp(e - mx).sum())) - ln_t

    lo, hi = -MAX_TOTAL_SHIFT, MAX_TOTAL_SHIFT
    if g(lo) < 0:
        raise SpreadOutOfDomainError(
            f"quote is above the price at a {lo:.0%} spread: Z-spread below the supported domain", bond_id=spec.bond_id
        )
    if g(hi) > 0:
        raise SpreadOutOfDomainError(
            f"quote is below the price at a {hi:.0%} spread: Z-spread above the supported domain", bond_id=spec.bond_id
        )
    z = float(brentq(g, lo, hi, xtol=1e-15, rtol=4 * np.finfo(float).eps, maxiter=500))
    repriced = price_scalar(rb, curve, z).dirty
    if abs(repriced / target_dirty - 1.0) > RESIDUAL_TOL:
        raise SolverError(
            f"Z-spread did not reprice the quote (relative residual {abs(repriced / target_dirty - 1):.2e})",
            bond_id=spec.bond_id,
        )
    return ZSpreadResult(z, target_dirty, price_scalar(rb, curve, 0.0).dirty, repriced)


def z_spread_from_clean(rb: ResolvedBond, curve: CompiledCurve, clean_per_100: float) -> ZSpreadResult:
    """Clean quote per 100 -> dirty target (`N * clean / 100 + accrued`) -> Z-spread."""
    if not (math.isfinite(clean_per_100) and clean_per_100 > 0):
        raise ValidationError(
            f"clean price per 100 must be positive and finite, got {clean_per_100}", bond_id=rb.contract.spec.bond_id
        )
    target = float(rb.contract.spec.notional) * clean_per_100 / 100 + float(rb.accrued)
    return z_spread(rb, curve, target)
