"""Key-rate (node) durations on the engine's own curve interpolation.

A key-rate bump of h at node k moves that node's continuous zero rate: log DF_k -> log DF_k - h * t_k. Because the
curve is log-linear in DF, log DF(d) = sum_k W_k(d) * log DF_k with the interpolation weights W_k, so

    dP/dh_k = -t_k * sum_i PV_i * (W_k(d_i) - W_k(s))          (s = settlement; PV_i at the base spread)
    KRD_k   = -(1/P) dP/dh_k,      KR-DV01_k = KRD_k * P * 1e-4 (currency per +1 bp at node k)

Invariant (exact, not approximate): sum_k t_k W_k(x) = t(x), because linear interpolation reproduces the identity, so
sum_k KRD_k = sum_i PV_i (t_i - t_s) / P = the parallel curve duration of `curve_risk`. The test suite checks this
identity and checks every KRD against a central finite difference on a genuinely bumped curve.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from bondforge.contract.settlement import ResolvedBond
from bondforge.market.curve import CompiledCurve
from bondforge.pricing.scalar import price_scalar


@dataclass(frozen=True)
class KeyRate:
    node_date: date
    tenor_years: float  # ACT/365F from the valuation date
    krd: float  # years
    kr_dv01: float  # currency amount per +1 bp at this node (positive = loses value when the rate rises)


@dataclass(frozen=True)
class KeyRateRisk:
    dirty: float
    base_shift: float
    curve_duration: float
    key_rates: tuple[KeyRate, ...]

    @property
    def krd_sum(self) -> float:
        return sum(k.krd for k in self.key_rates)


def _weights(curve: CompiledCurve, d: date) -> dict[int, float]:
    j, w = curve.interp_weights(d)
    return {j: 1.0} if w == 0.0 else {j: 1.0 - w, j + 1: w}


def key_rate_durations(rb: ResolvedBond, curve: CompiledCurve, base_shift: float = 0.0) -> KeyRateRisk:
    base = price_scalar(rb, curve, base_shift, audit=True)
    p = base.dirty
    ws = _weights(curve, rb.settlement)
    ts = curve.time(rb.settlement)
    acc = [0.0] * len(curve.node_days)
    for row in base.cashflows:
        for k, w in _weights(curve, row.payment_date).items():
            acc[k] += row.pv * w
        for k, w in ws.items():
            acc[k] -= row.pv * w
    dur = sum(row.pv * (curve.time(row.payment_date) - ts) for row in base.cashflows) / p
    rates = []
    for k in range(1, len(curve.node_days)):  # node 0 is the valuation-date anchor (t = 0): no rate to bump
        krd = curve.node_time(k) * acc[k] / p
        nd = date.fromordinal(curve.valuation_date.toordinal() + curve.node_days[k])
        rates.append(KeyRate(nd, curve.node_time(k), krd, krd * p * 1e-4))
    return KeyRateRisk(p, base_shift, dur, tuple(rates))
