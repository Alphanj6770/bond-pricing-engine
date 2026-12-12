"""Z-spread solver and key-rate durations: round trips, exact identities and finite-difference parity."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import date

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from bondforge.analytics.curve_risk import curve_risk
from bondforge.analytics.key_rate import key_rate_durations
from bondforge.analytics.spread import z_spread, z_spread_from_clean
from bondforge.contract.schedule import compile_contract
from bondforge.contract.settlement import resolve_settlement
from bondforge.demo import load_inputs
from bondforge.errors import SpreadOutOfDomainError, ValidationError
from bondforge.market.curve import CompiledCurve
from bondforge.pipeline import compile_rows, resolve_rows
from bondforge.pricing.scalar import price_scalar
from conftest import WEEKEND, make_spec, zero_spec

SAMPLE = ("sample_data/bonds.json", "sample_data/calendars.json", "sample_data/market.json")


@pytest.fixture(scope="module")
def sample():
    specs, cals, market = load_inputs(*SAMPLE)
    rows = [r for r in resolve_rows(compile_rows(specs, cals), market) if hasattr(r, "contract")]
    return rows, market


def _bumped(curve: CompiledCurve, k: int, h: float) -> CompiledCurve:
    logs = list(curve.node_logdf)
    logs[k] -= h * curve.node_time(k)
    return replace(curve, node_logdf=tuple(logs))


def test_sample_has_bonds(sample):
    rows, _ = sample
    assert len(rows) >= 15


# ---------------------------------------------------------------- Z-spread


@pytest.mark.parametrize("z_bp", [-300, -25, 0, 1, 137, 950])
def test_z_spread_round_trip_on_every_sample_bond(sample, z_bp):
    rows, market = sample
    for rb in rows:
        curve = market.curve(rb.contract.spec.curve_id)
        target = price_scalar(rb, curve, z_bp / 1e4).dirty
        res = z_spread(rb, curve, target)
        assert abs(res.z_spread_bp - z_bp) < 1e-7, rb.contract.spec.bond_id
        assert abs(res.repriced_dirty / target - 1) <= 1e-12


def test_z_spread_from_clean_quote_matches_dirty_target(sample):
    rows, market = sample
    rb = next(r for r in rows if r.accrued > 0)
    curve = market.curve(rb.contract.spec.curve_id)
    p = price_scalar(rb, curve, 0.0042)
    res = z_spread_from_clean(rb, curve, p.clean_per_100)
    assert res.z_spread_bp == pytest.approx(42, abs=1e-7)
    assert res.model_dirty_at_zero_spread == pytest.approx(price_scalar(rb, curve).dirty, rel=1e-15)


def test_richer_quote_means_lower_spread(sample):
    rows, market = sample
    rb = rows[0]
    curve = market.curve(rb.contract.spec.curve_id)
    p = price_scalar(rb, curve).clean_per_100
    lo, hi = z_spread_from_clean(rb, curve, p + 1), z_spread_from_clean(rb, curve, p - 1)
    assert lo.z_spread < 0 < hi.z_spread


@pytest.mark.parametrize("clean", [1e-9, 1e18])
def test_unattainable_quote_is_a_typed_refusal(sample, clean):
    rows, market = sample
    rb = next(r for r in rows if r.contract.spec.bond_id == "LONG-30Y")
    with pytest.raises(SpreadOutOfDomainError):
        z_spread_from_clean(rb, market.curve(rb.contract.spec.curve_id), clean)


@pytest.mark.parametrize("bad", [0.0, -5.0, math.nan, math.inf])
def test_bad_quote_is_validation_error(sample, bad):
    rows, market = sample
    rb = rows[0]
    with pytest.raises(ValidationError):
        z_spread_from_clean(rb, market.curve(rb.contract.spec.curve_id), bad)


@settings(max_examples=80, deadline=None, derandomize=True)
@given(
    z_bp=st.floats(min_value=-500, max_value=2000),
    coupon=st.sampled_from(["0", "0.01", "0.08", "0.25"]),
    years=st.integers(min_value=1, max_value=30),
)
def test_z_spread_round_trip_property(z_bp, coupon, years):
    from fractions import Fraction

    from bondforge.market.curve import compile_market
    from conftest import flat_zero_market

    spec = make_spec(coupon_rate=Fraction(coupon), maturity=date(2026 + years, 1, 1))
    curve = compile_market(flat_zero_market()).curves[0]
    rb = resolve_settlement(compile_contract(spec, WEEKEND), date(2026, 12, 11))
    target = price_scalar(rb, curve, z_bp / 1e4).dirty
    assert abs(z_spread(rb, curve, target).z_spread_bp - z_bp) < 1e-6


# ---------------------------------------------------------------- key-rate durations


def test_krd_sum_equals_parallel_curve_duration(sample):
    rows, market = sample
    for rb in rows:
        curve = market.curve(rb.contract.spec.curve_id)
        kr = key_rate_durations(rb, curve)
        cr = curve_risk(rb, curve)
        assert kr.krd_sum == pytest.approx(cr.curve_duration, rel=1e-12, abs=1e-12), rb.contract.spec.bond_id
        assert kr.curve_duration == pytest.approx(cr.curve_duration, rel=1e-12)


@pytest.mark.parametrize("base_bp", [0, 150])
def test_krd_matches_finite_difference_on_bumped_curve(sample, base_bp):
    rows, market = sample
    h = 1e-5
    for rb in rows:
        curve = market.curve(rb.contract.spec.curve_id)
        kr = key_rate_durations(rb, curve, base_bp / 1e4)
        for k, key in enumerate(kr.key_rates, start=1):
            up = price_scalar(rb, _bumped(curve, k, h), base_bp / 1e4).dirty
            dn = price_scalar(rb, _bumped(curve, k, -h), base_bp / 1e4).dirty
            fd = -(up - dn) / (2 * h) / kr.dirty
            assert key.krd == pytest.approx(fd, rel=1e-6, abs=1e-8), (rb.contract.spec.bond_id, k)


def test_zero_coupon_between_nodes_loads_only_neighbouring_nodes():
    from fractions import Fraction

    from bondforge.market.curve import compile_market
    from bondforge.models import CurveSpec, MarketSnapshot, QuoteType

    val = date(2026, 12, 10)
    nodes = tuple((date(2026 + y, 12, 10), Fraction("0.07")) for y in (1, 2, 5, 10, 30))
    curve = compile_market(
        MarketSnapshot("s", val, (CurveSpec("C", "INR", QuoteType.CONTINUOUS_ZERO_RATE, nodes),))
    ).curves[0]
    spec = zero_spec(accrual_start=date(2026, 6, 1), issue_date=date(2026, 6, 1), maturity=date(2030, 6, 10))
    rb = resolve_settlement(compile_contract(spec, WEEKEND), val)
    kr = key_rate_durations(rb, curve)
    loaded = [k.tenor_years for k in kr.key_rates if abs(k.krd) > 0]
    assert len(loaded) == 2 and loaded[0] < 3.5 < loaded[1]  # the 2y and 5y nodes bracket the 3.5y maturity
    assert all(k.krd >= 0 for k in kr.key_rates)
    assert kr.krd_sum == pytest.approx((rb.flows[-1][0] - val).days / 365, rel=1e-12)
