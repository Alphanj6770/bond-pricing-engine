"""Curve (parallel continuous zero-rate) risk. Distinct from periodic-yield risk (R3).

PV_i = CF_i * D_s(d_i);   P(delta) = sum PV_i * exp(-delta * tau_i);   tau_i = ACT/365F(settlement, d_i)
D_curve = sum(tau_i PV_i)/P;   C_curve = sum(tau_i^2 PV_i)/P;   dP/P ~ -D delta + C delta^2 / 2
"""

from __future__ import annotations

from dataclasses import dataclass

from bondforge.contract.settlement import ResolvedBond
from bondforge.market.curve import CompiledCurve
from bondforge.pricing.scalar import price_scalar

SCENARIO_BP = (-200, -100, -25, -1, 0, 1, 25, 100, 200)


@dataclass(frozen=True)
class CurveRisk:
    dirty: float
    curve_duration: float  # years, on the dirty price
    curve_convexity: float
    curve_dv01: float  # currency amount: (P(-1bp) - P(+1bp)) / 2
    scenarios: tuple[dict[str, float], ...]


def curve_risk(rb: ResolvedBond, curve: CompiledCurve, base_shift: float = 0.0) -> CurveRisk:
    base = price_scalar(rb, curve, base_shift, audit=True)
    taus = [(row.payment_date - rb.settlement).days / 365 for row in base.cashflows]
    p = base.dirty
    d = sum(t * r.pv for t, r in zip(taus, base.cashflows, strict=True)) / p
    c = sum(t * t * r.pv for t, r in zip(taus, base.cashflows, strict=True)) / p
    rows = []
    prices: dict[int, float] = {}
    for bp in SCENARIO_BP:
        delta = bp / 10_000
        prices[bp] = price_scalar(rb, curve, base_shift + delta).dirty
        actual = prices[bp] / p - 1
        taylor = -d * delta + 0.5 * c * delta**2
        rows.append(
            {
                "shift_bp": float(bp),
                "dirty": prices[bp],
                "actual_pct_change": 100 * actual,
                "taylor_pct_change": 100 * taylor,
                "taylor_error_pct": 100 * (taylor - actual),
            }
        )
    return CurveRisk(p, d, c, (prices[-1] - prices[1]) / 2, tuple(rows))
