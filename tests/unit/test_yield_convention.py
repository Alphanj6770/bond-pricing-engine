"""Yield convention ACT365F_PERIODIC (end-phase E13): round trips, closed forms, solver evidence, duration kinds."""

import math
from datetime import date
from fractions import Fraction as F

import pytest

from bondforge.analytics.curve_risk import curve_risk
from bondforge.analytics.yield_risk import (
    YIELD_CONVENTION,
    flows_of,
    price_from_yield,
    solve_ytm_detailed,
    yield_risk,
    ytm_from_clean_price,
)
from bondforge.contract.schedule import compile_contract
from bondforge.contract.settlement import resolve_settlement
from bondforge.errors import YieldOutOfDomainError
from bondforge.market.curve import compile_market
from bondforge.pricing.scalar import price_scalar
from conftest import WEEKEND, flat_zero_market, make_spec, zero_spec

VAL = date(2026, 12, 10)
SPECS = [
    make_spec(bond_id="REG"),
    make_spec(bond_id="QTR", frequency=4, day_count="ACT_360", coupon_rate=F(55, 1000), maturity=date(2031, 3, 15)),
    make_spec(
        bond_id="IRR", first_coupon_date=date(2027, 7, 1), accrual_start=date(2026, 11, 1), issue_date=date(2026, 11, 1)
    ),
    make_spec(bond_id="LOWC", coupon_rate=F(1, 10_000), maturity=date(2036, 1, 1)),
    zero_spec(bond_id="ZERO", maturity=date(2030, 6, 1)),
]


def resolved(spec):
    return resolve_settlement(compile_contract(spec, WEEKEND), WEEKEND.add_business_days(VAL, spec.settlement_lag))


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.bond_id)
@pytest.mark.parametrize("clean", [5.0, 60.0, 95.0, 100.0, 108.0, 180.0])
def test_price_to_yield_to_price_round_trip(spec, clean):
    rb = resolved(spec)
    yr = ytm_from_clean_price(rb, clean)
    target = float(spec.notional) * clean / 100 + float(rb.accrued)
    m = spec.yield_frequency
    assert price_from_yield(flows_of(rb), yr.ytm, m) == pytest.approx(target, rel=1e-11)


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.bond_id)
def test_yield_to_price_to_yield_round_trip_including_negative_and_extreme_yields(spec):
    rb, m = resolved(spec), spec.yield_frequency
    for y in (-0.9 * m, -0.5, -0.01, 0.0, 0.02, 0.08, 0.5, 5.0):
        dirty = price_from_yield(flows_of(rb), y, m)
        if not (1e-300 < dirty < 1e300):
            continue
        sol = solve_ytm_detailed(flows_of(rb), dirty, m)
        assert sol.ytm == pytest.approx(y, abs=1e-9, rel=1e-9), (spec.bond_id, y)


def test_price_is_strictly_decreasing_in_yield_for_nonnegative_cash_flows():
    for spec in SPECS:
        rb, m = resolved(spec), spec.yield_frequency
        grid = [-0.5 * m + 0.05 * i for i in range(0, 80)]
        prices = [price_from_yield(flows_of(rb), y, m) for y in grid]
        assert all(a > b for a, b in zip(prices, prices[1:], strict=False)), spec.bond_id


def test_zero_coupon_matches_the_closed_form_exactly():
    spec = SPECS[-1]
    rb = resolved(spec)
    tau = (spec.maturity - rb.settlement).days / 365
    clean = 80.0
    y = ytm_from_clean_price(rb, clean).ytm
    assert 100.0 * (1 + y) ** (-tau) == pytest.approx(clean, rel=1e-12)  # m = 1, no accrual, redemption 100


def test_premium_discount_and_par_bond_yields_sit_on_the_right_side_of_the_coupon():
    spec = SPECS[0]  # semi-annual 8%, issued 2026-01-01: compare the yield with the coupon rate
    rb = resolved(spec)
    coupon = float(spec.coupon_rate)
    assert ytm_from_clean_price(rb, 90.0).ytm > coupon > ytm_from_clean_price(rb, 110.0).ytm
    assert ytm_from_clean_price(rb, 100.0).ytm == pytest.approx(coupon, abs=0.01)


def test_solver_reports_its_bracket_evaluations_and_residual():
    spec = SPECS[0]
    rb, m = resolved(spec), spec.yield_frequency
    sol = solve_ytm_detailed(
        flows_of(rb), float(price_scalar(rb, compile_market(flat_zero_market()).curve("C")).dirty), m
    )
    lo, hi = sol.bracket
    assert sol.convention == YIELD_CONVENTION == "ACT365F_PERIODIC"
    assert lo < sol.ytm < hi and lo >= -m and sol.evaluations >= 3 and sol.residual < 1e-12


@pytest.mark.parametrize("target,msg", [(1e-300, "above"), (1e300, "below")])
def test_out_of_domain_targets_are_typed_refusals(target, msg):
    spec = SPECS[0]
    rb = resolved(spec)
    with pytest.raises(YieldOutOfDomainError, match=msg):
        solve_ytm_detailed(flows_of(rb), target, spec.yield_frequency)


def test_macaulay_modified_and_curve_durations_obey_their_relations():
    spec = SPECS[0]
    rb, m = resolved(spec), spec.yield_frequency
    cv = compile_market(flat_zero_market()).curve("C")
    y_r = ytm_from_clean_price(rb, price_scalar(rb, cv).clean_per_100)
    assert y_r.macaulay_duration == pytest.approx(y_r.modified_duration * (1 + y_r.ytm / m), rel=1e-12)
    cr = curve_risk(rb, cv)
    # the curve duration is the PV-weighted mean time under continuous discounting; on a flat curve it is the continuous
    # analogue of the Macaulay duration, close to (not equal to) the periodic-yield Macaulay, and not the modified duration
    assert cr.curve_duration != pytest.approx(y_r.modified_duration, rel=1e-3)
    assert cr.curve_duration == pytest.approx(y_r.macaulay_duration, rel=0.05)
    assert y_r.modified_duration < y_r.macaulay_duration
    # DV01 sign and unit: a rate rise lowers the price; the amount is per +1 bp on the dirty price in currency units
    assert y_r.yield_dv01 > 0 and cr.curve_dv01 > 0
    up = price_from_yield(flows_of(rb), y_r.ytm + 1e-4, m)
    assert y_r.dirty - up == pytest.approx(y_r.yield_dv01, rel=2e-3)


def test_yield_and_curve_shocks_are_not_interchangeable():
    """Yield DV01 holds the cash flows' own yield; curve DV01 shifts every discount rate. They differ on a non-flat bond."""
    spec = SPECS[2]
    rb = resolved(spec)
    cv = compile_market(flat_zero_market(rate="0.07")).curve("C")
    y = ytm_from_clean_price(rb, price_scalar(rb, cv).clean_per_100)
    assert y.yield_dv01 != pytest.approx(curve_risk(rb, cv).curve_dv01, rel=1e-3)
    assert math.isfinite(yield_risk(flows_of(rb), y.ytm, spec.yield_frequency).convexity)
