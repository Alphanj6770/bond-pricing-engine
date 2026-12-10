"""Periodic-yield analytics under the explicit convention ACT365F_PERIODIC.

    P(y) = sum_i CF_i * (1 + y/m)^(-m * tau_i),   tau_i = ACT/365F(settlement, payment_i),   domain y > -m

m is the coupon frequency (1 for zero coupons). The solver works on log P so that nothing overflows near y -> -m,
brackets both towards -m and upwards, and accepts a root only if the relative price residual is tiny.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
from scipy.optimize import brentq

from bondforge.contract.settlement import ResolvedBond
from bondforge.errors import SolverError, ValidationError

MAX_YIELD = 1e4
RESIDUAL_TOL = 1e-12
Flows = Sequence[tuple[float, float]]  # (tau_years, cash_flow)


def price_from_yield(flows: Flows, y: float, m: int) -> float:
    """Dirty price at yield `y` (stable form exp(-m*tau*log1p(y/m)))."""
    if not y > -m:
        raise ValidationError(f"yield {y} outside domain y > -{m}")
    k = math.log1p(y / m)
    return math.fsum(cf * math.exp(-m * tau * k) for tau, cf in flows)


def flow_times(settlement: date, flows: Sequence[tuple[date, object]]) -> list[float]:
    """tau_i = ACT/365F years from settlement to each payment."""
    return [(d - settlement).days / 365 for d, _ in flows]


def _terms(flows: Flows, y: float, m: int, ln_cf: np.ndarray, taus: np.ndarray) -> np.ndarray:
    return ln_cf - m * taus * math.log1p(y / m)


def _logsumexp(x: np.ndarray) -> float:
    mx = float(x.max())
    return mx + math.log(float(np.exp(x - mx).sum()))


def _prepare(flows: Flows) -> tuple[np.ndarray, np.ndarray]:
    pos = [(tau, cf) for tau, cf in flows if cf > 0]
    if not pos:
        raise ValidationError("no positive cash flows to solve a yield against")
    taus = np.array([t for t, _ in pos], dtype=np.float64)
    if not np.all(taus > 0):
        raise ValidationError("cash flows must be strictly after settlement")
    return np.log(np.array([c for _, c in pos], dtype=np.float64)), taus


def solve_ytm(flows: Flows, target_dirty: float, m: int) -> float:
    if not (math.isfinite(target_dirty) and target_dirty > 0):
        raise ValidationError(f"target dirty price must be positive and finite, got {target_dirty}")
    ln_cf, taus = _prepare(flows)
    ln_t = math.log(target_dirty)

    def g(y: float) -> float:
        return _logsumexp(_terms(flows, y, m, ln_cf, taus)) - ln_t

    lo, hi = -0.5 * m, 1.0
    while g(lo) < 0:  # price at `lo` is below target: need a lower yield, i.e. move towards -m
        lo = -m + (lo + m) / 2
        if lo + m < 1e-12 * m:
            raise SolverError("yield below the supported domain: the target price is unattainably high")
    while g(hi) > 0:
        hi *= 2
        if hi > MAX_YIELD:
            raise SolverError(f"yield above {MAX_YIELD:g}: the target price is unattainably low")
    y = float(brentq(g, lo, hi, xtol=1e-15, rtol=4 * np.finfo(float).eps, maxiter=500))
    if abs(math.expm1(g(y))) > RESIDUAL_TOL:
        raise SolverError(f"yield solver did not converge (relative residual {abs(math.expm1(g(y))):.2e})")
    return y


@dataclass(frozen=True)
class YieldRisk:
    ytm: float
    dirty: float
    modified_duration: float  # years, on the dirty price
    convexity: float
    yield_dv01: float  # currency amount per +1 bp of yield


def yield_risk(flows: Flows, y: float, m: int) -> YieldRisk:
    """Closed-form duration/convexity at yield `y`, computed with softmax weights (overflow-free)."""
    ln_cf, taus = _prepare(flows)
    x = _terms(flows, y, m, ln_cf, taus)
    mx = float(x.max())
    e = np.exp(x - mx)
    w = e / e.sum()
    a = 1.0 + y / m
    p = math.exp(mx) * float(e.sum())
    dur = float((w * taus).sum() / a)
    cvx = float((w * taus * (taus + 1.0 / m)).sum() / (a * a))
    return YieldRisk(y, p, dur, cvx, dur * p * 1e-4)


def flows_of(rb: ResolvedBond) -> list[tuple[float, float]]:
    return [(t, float(a)) for t, (_, a) in zip(flow_times(rb.settlement, rb.flows), rb.flows, strict=True)]


def ytm_from_clean_price(rb: ResolvedBond, clean_per_100: float) -> YieldRisk:
    """Clean quote -> dirty target (`N*clean/100 + accrued`) -> YTM and risk at that yield."""
    spec = rb.contract.spec
    target = float(spec.notional) * clean_per_100 / 100 + float(rb.accrued)
    m = spec.yield_frequency
    y = solve_ytm(flows_of(rb), target, m)
    return yield_risk(flows_of(rb), y, m)
