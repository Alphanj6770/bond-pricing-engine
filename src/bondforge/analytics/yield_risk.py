"""Periodic-yield analytics under the explicit convention ACT365F_PERIODIC.

    P(y) = sum_i CF_i * (1 + y/m)^(-m * tau_i),   tau_i = ACT/365F(settlement, payment_i),   domain y > -m

m is the coupon frequency (1 for zero coupons). The solver works on log P so that nothing overflows near y -> -m,
brackets both towards -m and upwards, and accepts a root only if the relative price residual is tiny.

Supported yield domain (what the solver can actually represent, not the whole open interval):
    -m * (1 - 1e-12) <= y <= MAX_YIELD (= 1e4, inclusive).
A target needing a yield outside it raises `YieldOutOfDomainError`; a root that is found but fails the residual test
raises plain `SolverError` (a genuine solver failure, which `verify` treats as a failure, not as "unsupported").
Public helpers reject negative, non-finite or non-positive-time flows instead of silently dropping them; flows with a
cash amount of exactly zero are ignored on purpose (a zero coupon contributes nothing to the price).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
from scipy.optimize import brentq

from bondforge.contract.settlement import ResolvedBond
from bondforge.conventions.daycount import VALID_FREQUENCIES
from bondforge.errors import NumericalError, SolverError, ValidationError, YieldOutOfDomainError

MAX_YIELD = 1e4
RESIDUAL_TOL = 1e-12
YIELD_CONVENTION = "ACT365F_PERIODIC"  # the only yield convention implemented; every output names it
Flows = Sequence[tuple[float, float]]  # (tau_years, cash_flow)


def price_from_yield(flows: Flows, y: float, m: int) -> float:
    """Dirty price at yield `y` (stable form exp(-m*tau*log1p(y/m)))."""
    if not (math.isfinite(y) and y > -m):
        raise ValidationError(f"yield {y} outside domain y > -{m}")
    k = math.log1p(y / m)
    try:
        return math.fsum(cf * math.exp(-m * tau * k) for tau, cf in flows)
    except (OverflowError, ValueError) as e:  # exp overflow, or fsum of an infinite partial sum
        raise NumericalError(f"price at yield {y} is not representable in float64") from e


def flow_times(settlement: date, flows: Sequence[tuple[date, object]]) -> list[float]:
    """tau_i = ACT/365F years from settlement to each payment."""
    return [(d - settlement).days / 365 for d, _ in flows]


def _terms(flows: Flows, y: float, m: int, ln_cf: np.ndarray, taus: np.ndarray) -> np.ndarray:
    return ln_cf - m * taus * math.log1p(y / m)


def _logsumexp(x: np.ndarray) -> float:
    mx = float(x.max())
    return mx + math.log(float(np.exp(x - mx).sum()))


def _check_frequency(m: int) -> None:
    if isinstance(m, bool) or not isinstance(m, int) or m not in VALID_FREQUENCIES:
        raise ValidationError(f"yield compounding frequency must be one of {sorted(VALID_FREQUENCIES)}, got {m!r}")


def _prepare(flows: Flows) -> tuple[np.ndarray, np.ndarray]:
    for tau, cf in flows:
        if not (math.isfinite(tau) and math.isfinite(cf)):
            raise ValidationError(f"non-finite flow (tau={tau}, cash flow={cf})")
        if cf < 0:
            raise ValidationError(f"negative cash flow {cf} is outside the positive-cash-flow model")
        if cf > 0 and not tau > 0:
            raise ValidationError("cash flows must be strictly after settlement")
    pos = [(tau, cf) for tau, cf in flows if cf > 0]  # exact zeros contribute nothing and are ignored explicitly
    if not pos:
        raise ValidationError("no positive cash flows to solve a yield against")
    taus = np.array([t for t, _ in pos], dtype=np.float64)
    return np.log(np.array([c for _, c in pos], dtype=np.float64)), taus


@dataclass(frozen=True)
class YieldSolution:
    """A solved yield with the evidence a reviewer can check: the bracket the root-finder started from, how many function
    evaluations it took, and the relative price residual |P(y)/target - 1| at the returned yield."""

    ytm: float
    bracket: tuple[float, float]
    evaluations: int
    residual: float
    convention: str = YIELD_CONVENTION


def solve_ytm_detailed(flows: Flows, target_dirty: float, m: int) -> YieldSolution:
    if not (math.isfinite(target_dirty) and target_dirty > 0):
        raise ValidationError(f"target dirty price must be positive and finite, got {target_dirty}")
    _check_frequency(m)
    ln_cf, taus = _prepare(flows)
    ln_t = math.log(target_dirty)
    calls = 0

    def g(y: float) -> float:
        nonlocal calls
        calls += 1
        return _logsumexp(_terms(flows, y, m, ln_cf, taus)) - ln_t

    lo, hi = -0.5 * m, 1.0
    while g(lo) < 0:  # price at `lo` is below target: need a lower yield, i.e. move towards -m
        lo = -m + (lo + m) / 2
        if lo + m < 1e-12 * m:
            raise YieldOutOfDomainError("yield below the supported domain: the target price is unattainably high")
    while g(hi) > 0:
        if hi >= MAX_YIELD:  # MAX_YIELD itself is tested: the doubling sequence must not jump over it
            raise YieldOutOfDomainError(f"yield above {MAX_YIELD:g}: the target price is unattainably low")
        hi = min(hi * 2, MAX_YIELD)
    y = float(brentq(g, lo, hi, xtol=1e-15, rtol=4 * np.finfo(float).eps, maxiter=500))
    residual = abs(math.expm1(g(y)))
    if residual > RESIDUAL_TOL:
        raise SolverError(f"yield solver did not converge (relative residual {residual:.2e})")
    return YieldSolution(y, (lo, hi), calls, residual)


def solve_ytm(flows: Flows, target_dirty: float, m: int) -> float:
    return solve_ytm_detailed(flows, target_dirty, m).ytm


@dataclass(frozen=True)
class YieldRisk:
    ytm: float
    dirty: float
    modified_duration: float  # years, on the dirty price
    convexity: float
    yield_dv01: float  # currency amount per +1 bp of yield
    macaulay_duration: float = 0.0  # years: PV-weighted mean time of the flows = modified duration x (1 + y/m)


def yield_risk(flows: Flows, y: float, m: int) -> YieldRisk:
    """Closed-form duration/convexity at yield `y`, computed with softmax weights (overflow-free)."""
    _check_frequency(m)
    if not (math.isfinite(y) and y > -m):
        raise ValidationError(f"yield {y} outside domain y > -{m}")
    ln_cf, taus = _prepare(flows)
    x = _terms(flows, y, m, ln_cf, taus)
    mx = float(x.max())
    e = np.exp(x - mx)
    w = e / e.sum()
    a = 1.0 + y / m
    try:
        p = math.exp(mx) * float(e.sum())
    except OverflowError:
        p = math.inf
    if not math.isfinite(p):  # weights are overflow-free, the absolute price may not be representable
        raise NumericalError("dirty price at this yield is not representable in float64")
    dur = float((w * taus).sum() / a)
    cvx = float((w * taus * (taus + 1.0 / m)).sum() / (a * a))
    return YieldRisk(y, p, dur, cvx, dur * p * 1e-4, float((w * taus).sum()))


def flows_of(rb: ResolvedBond) -> list[tuple[float, float]]:
    return [(t, float(a)) for t, (_, a) in zip(flow_times(rb.settlement, rb.flows), rb.flows, strict=True)]


def ytm_from_clean_price(rb: ResolvedBond, clean_per_100: float) -> YieldRisk:
    """Clean quote -> dirty target (`N*clean/100 + accrued`) -> YTM and risk at that yield."""
    spec = rb.contract.spec
    target = float(spec.notional) * clean_per_100 / 100 + float(rb.accrued)
    m = spec.yield_frequency
    y = solve_ytm(flows_of(rb), target, m)
    return yield_risk(flows_of(rb), y, m)
