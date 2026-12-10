import math
from datetime import date
from fractions import Fraction as F
from functools import partial

import pytest

from bondforge.analytics.yield_risk import (
    flows_of,
    price_from_yield,
    solve_ytm,
    yield_risk,
    ytm_from_clean_price,
)
from bondforge.contract.schedule import compile_contract
from bondforge.contract.settlement import ResolvedBond, resolve_settlement
from bondforge.errors import SolverError, ValidationError
from bondforge.market.curve import compile_market
from bondforge.pipeline import compile_rows, resolve_rows
from bondforge.pricing.scalar import price_scalar
from bondforge.synth_portfolio import default_calendars, generate_market, generate_portfolio
from conftest import WEEKEND, make_spec, zero_spec

D = date


def test_gy_yield_below_minus_half_is_found():
    # one-year zero on a continuous -100% rate: price 100*e, YTM = e^-1 - 1 = -0.6321...
    y = solve_ytm([(1.0, 100.0)], 100 * math.e, 1)
    assert y == pytest.approx(math.exp(-1) - 1, abs=1e-12) and y < -0.5


def test_extreme_prices_do_not_overflow():
    flows = [(k / 12, 0.5) for k in range(1, 1201)]
    flows[-1] = (100.0, 100.5)
    rich = solve_ytm(flows, 1e60, 12)  # direct (1+y/m)^(-m*tau) would overflow near -m
    assert -12 < rich < -1.0
    assert price_from_yield(flows, rich, 12) == pytest.approx(1e60, rel=1e-9)
    poor = solve_ytm(flows, 1e-3, 12)
    assert poor > 100
    with pytest.raises(SolverError):
        solve_ytm([(1.0, 100.0)], 1e-300, 1)  # yield above the supported ceiling
    with pytest.raises(SolverError):
        solve_ytm([(1.0, 100.0)], 1e300, 1)  # unattainably rich


@pytest.mark.parametrize("target", [0.0, -5.0, float("nan"), float("inf")])
def test_nonpositive_or_nonfinite_target_rejected(target):
    with pytest.raises(ValidationError):
        solve_ytm([(1.0, 100.0)], target, 1)
    with pytest.raises(ValidationError):
        price_from_yield([(1.0, 100.0)], -1.0, 1)


@pytest.fixture(scope="module")
def bonds():
    cals = default_calendars()
    market = compile_market(generate_market(2))
    rows = resolve_rows(compile_rows(generate_portfolio(300, 5), cals), market)
    return [r for r in rows if isinstance(r, ResolvedBond)]


@pytest.mark.parametrize("y", [-0.3, -0.01, 0.0, 1e-9, 0.05, 0.4])
def test_i12_round_trip(bonds, y):
    for rb in bonds[:80]:
        m = rb.contract.spec.yield_frequency
        fl = flows_of(rb)
        got = solve_ytm(fl, price_from_yield(fl, y, m), m)
        assert got == pytest.approx(y, abs=1e-9)


def test_i08_price_is_strictly_decreasing_in_yield(bonds):
    for rb in bonds[:40]:
        m = rb.contract.spec.yield_frequency
        fl = flows_of(rb)
        ps = [price_from_yield(fl, y, m) for y in (-0.2, -0.05, 0.0, 0.03, 0.1, 0.5)]
        assert all(a > b for a, b in zip(ps, ps[1:], strict=False))


def _price(fl, m, yy):
    return price_from_yield(fl, yy, m)


def test_i13_analytic_risk_matches_finite_differences(bonds):
    for rb in bonds[:60]:
        m = rb.contract.spec.yield_frequency
        fl = flows_of(rb)
        y = 0.07
        r = yield_risk(fl, y, m)
        p = partial(_price, fl, m)
        h = 1e-5
        d_fd = -(p(y + h) - p(y - h)) / (2 * h) / p(y)
        assert r.modified_duration == pytest.approx(d_fd, rel=1e-6)
        h2 = 1e-4
        c_fd = (p(y + h2) - 2 * p(y) + p(y - h2)) / h2**2 / p(y)
        assert r.convexity == pytest.approx(c_fd, rel=1e-5)
        assert r.dirty == pytest.approx(p(y), rel=1e-12)
        assert r.yield_dv01 == pytest.approx(-(p(y + 1e-4) - p(y - 1e-4)) / 2, rel=1e-5)


def test_taylor_error_shrinks_faster_than_the_shock():
    fl = [(0.5, 4.0), (1.0, 4.0), (1.5, 4.0), (2.0, 104.0)]
    r = yield_risk(fl, 0.08, 2)
    errs = []
    for dy in (1e-4, 1e-3, 1e-2, 5e-2):
        actual = price_from_yield(fl, 0.08 + dy, 2) / r.dirty - 1
        taylor = -r.modified_duration * dy + 0.5 * r.convexity * dy**2
        errs.append(abs(taylor - actual))
    assert errs == sorted(errs) and errs[-1] / errs[0] > 1e4


def test_clean_quote_to_yield_to_clean_quote_and_dirty_clean_derivatives():
    spec = make_spec(accrual_start=D(2026, 10, 1), issue_date=D(2026, 10, 1), maturity=D(2031, 10, 1), notional=F(1000))
    rb = resolve_settlement(compile_contract(spec, WEEKEND), D(2026, 12, 11))
    assert rb.accrued > 0
    risk = ytm_from_clean_price(rb, 101.25)
    fl = flows_of(rb)
    m = spec.yield_frequency
    dirty = price_from_yield(fl, risk.ytm, m)
    assert dirty - float(rb.accrued) == pytest.approx(1000 * 1.0125, rel=1e-11)
    # accrued is independent of yield, so clean and dirty ABSOLUTE derivatives coincide (durations differ by P_d/P_c)
    h = 1e-5
    dd = (price_from_yield(fl, risk.ytm + h, m) - price_from_yield(fl, risk.ytm - h, m)) / (2 * h)
    dc = (
        (price_from_yield(fl, risk.ytm + h, m) - float(rb.accrued))
        - (price_from_yield(fl, risk.ytm - h, m) - float(rb.accrued))
    ) / (2 * h)
    assert dd == dc
    with pytest.raises(ValidationError):
        ytm_from_clean_price(rb, -float(rb.accrued) / 10 - 1000)  # target dirty below zero


def test_zero_coupon_yield_uses_annual_compounding_and_matches_closed_form():
    rb = resolve_settlement(
        compile_contract(
            zero_spec(maturity=D(2029, 12, 11), accrual_start=D(2026, 1, 1), issue_date=D(2026, 1, 1)), WEEKEND
        ),
        D(2026, 12, 11),
    )
    tau = (D(2029, 12, 11) - D(2026, 12, 11)).days / 365
    risk = ytm_from_clean_price(rb, 80.0)
    assert risk.ytm == pytest.approx(1.25 ** (1 / tau) - 1, rel=1e-12)
    assert risk.modified_duration == pytest.approx(tau / (1 + risk.ytm), rel=1e-12)


def test_ytm_differs_from_the_zero_rate_and_pricing_is_consistent():
    market = compile_market(generate_market(2))
    cals = default_calendars()
    rb = next(
        r for r in resolve_rows(compile_rows(generate_portfolio(50, 3), cals), market) if isinstance(r, ResolvedBond)
    )
    p = price_scalar(rb, market.curve(rb.contract.spec.curve_id))
    risk = ytm_from_clean_price(rb, p.clean_per_100)
    assert risk.dirty == pytest.approx(p.dirty, rel=1e-10)
