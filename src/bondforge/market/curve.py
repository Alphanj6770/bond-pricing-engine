"""Discount-curve compilation. Log-linear interpolation of discount factors, ACT/365F curve time."""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from bondforge.errors import CurveDomainError, ValidationError
from bondforge.models import (
    DF_RANGE,
    MAX_CURVE_YEARS,
    ZERO_RATE_ABS_MAX,
    CurveSpec,
    MarketSnapshot,
    QuoteType,
)


@dataclass(frozen=True)
class CompiledCurve:
    curve_id: str
    currency: str
    valuation_date: date
    quote_type: QuoteType
    node_days: tuple[int, ...]  # days from valuation date, starting with the anchor 0
    node_values: tuple[Fraction | None, ...]  # exact quotes; None for the implicit anchor
    node_logdf: tuple[float, ...]  # float64 log discount factors; anchor is exactly 0.0

    @property
    def last_date(self) -> date:
        return date.fromordinal(self.valuation_date.toordinal() + self.node_days[-1])

    def days(self, d: date) -> int:
        n = d.toordinal() - self.valuation_date.toordinal()
        if n < 0 or n > self.node_days[-1]:
            raise CurveDomainError(
                f"curve {self.curve_id}: {d} outside [{self.valuation_date}, {self.last_date}] "
                "(extrapolation is not supported)",
                field="curve",
            )
        return n

    def time(self, d: date) -> float:
        """ACT/365F years from the valuation date."""
        return self.days(d) / 365

    def log_df(self, d: date) -> float:
        j, w = self.interp_weights(d)
        if w == 0.0:
            return self.node_logdf[j]
        return (1 - w) * self.node_logdf[j] + w * self.node_logdf[j + 1]

    def interp_weights(self, d: date) -> tuple[int, float]:
        """(j, w) with log DF(d) = (1 - w) * node_logdf[j] + w * node_logdf[j + 1]; w == 0.0 on a node and at the end.
        Exposed so that node sensitivities (key-rate durations) use exactly the pricing interpolation."""
        n = self.days(d)
        days = self.node_days
        j = bisect.bisect_right(days, n) - 1
        if j == len(days) - 1:
            return j, 0.0
        return j, (n - days[j]) / (days[j + 1] - days[j])

    def node_time(self, k: int) -> float:
        """ACT/365F years from the valuation date to node k (node 0 is the valuation-date anchor)."""
        return self.node_days[k] / 365


def compile_curve(spec: CurveSpec, valuation_date: date) -> CompiledCurve:
    if not spec.curve_id or not spec.currency:
        raise ValidationError("curve_id and currency must be non-empty", field="curve_id")
    if not spec.nodes:
        raise CurveDomainError(f"curve {spec.curve_id} has no nodes", field="nodes")
    days: list[int] = [0]
    vals: list[Fraction | None] = [None]
    logs: list[float] = [0.0]
    prev = valuation_date.toordinal() - 1
    for d, v in spec.nodes:
        n = d.toordinal() - valuation_date.toordinal()
        if d.toordinal() <= prev:
            raise CurveDomainError(f"curve {spec.curve_id}: nodes must be strictly increasing ({d})", field="nodes")
        prev = d.toordinal()
        if n < 0:
            raise CurveDomainError(f"curve {spec.curve_id}: node {d} is before valuation date", field="nodes")
        if Fraction(n, 365) > MAX_CURVE_YEARS:
            raise CurveDomainError(f"curve {spec.curve_id}: node {d} is beyond {MAX_CURVE_YEARS} years", field="nodes")
        if spec.quote_type is QuoteType.CONTINUOUS_ZERO_RATE:
            if abs(v) > ZERO_RATE_ABS_MAX:
                raise CurveDomainError(f"curve {spec.curve_id}: |zero rate| must be <= 1 at {d}", field="nodes")
            lg = float(-v * Fraction(n, 365))
        else:
            lo, hi = DF_RANGE
            if not (lo < v < hi):
                raise CurveDomainError(f"curve {spec.curve_id}: discount factor out of range at {d}", field="nodes")
            lg = math.log(float(v))
        if n == 0:
            # exact test on the input rational: a DF of 1.00000000000000000001 rounds to 1.0 in float64 and must still fail
            exact_one = v == 1 if spec.quote_type is QuoteType.DISCOUNT_FACTOR else True
            if not exact_one or lg != 0.0:
                raise CurveDomainError(
                    f"curve {spec.curve_id}: node on valuation date must imply DF = 1", field="nodes"
                )
            continue  # replaces the implicit anchor
        days.append(n)
        vals.append(v)
        logs.append(lg)
    if len(days) < 2:
        raise CurveDomainError(f"curve {spec.curve_id} needs at least one node after the valuation date")
    return CompiledCurve(
        spec.curve_id, spec.currency, valuation_date, spec.quote_type, tuple(days), tuple(vals), tuple(logs)
    )


@dataclass(frozen=True)
class CompiledMarket:
    snapshot_id: str
    valuation_date: date
    curves: tuple[CompiledCurve, ...]

    def curve(self, curve_id: str) -> CompiledCurve:
        for c in self.curves:
            if c.curve_id == curve_id:
                return c
        raise CurveDomainError(f"curve {curve_id!r} not found in snapshot {self.snapshot_id}", field="curve_id")


def compile_market(snap: MarketSnapshot) -> CompiledMarket:
    ids = [c.curve_id for c in snap.curves]
    if len(set(ids)) != len(ids):
        raise ValidationError("duplicate curve_id in market snapshot", field="curves")
    return CompiledMarket(
        snap.snapshot_id, snap.valuation_date, tuple(compile_curve(c, snap.valuation_date) for c in snap.curves)
    )
