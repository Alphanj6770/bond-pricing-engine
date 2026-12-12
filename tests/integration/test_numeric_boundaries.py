"""C6 numerical boundary audit: extreme but supported inputs, precision-independence of the Decimal reference,
finite JSON output, representable-vs-unrepresentable yield prices, analytic risk vs central differences."""

import json
import math
from decimal import Decimal

import pytest
from test_hardening import market_doc, sheet, world, zero_sheet

from bondforge.analytics.bridge import finite_shock_demand
from bondforge.analytics.yield_risk import price_from_yield, solve_ytm, yield_risk
from bondforge.errors import NumericalError
from bondforge.pipeline import price_rows
from bondforge.pricing.reference import price_reference
from bondforge.pricing.scalar import price_scalar


def long_market(rate, last="2126-12-01"):
    d = market_doc((("C", rate),))
    d["curves"][0]["nodes"][0]["date"] = last
    return d


LONG = {"maturity_date": "2126-06-01"}
EXTREMES = {
    "zero-100y-rate+1": (long_market("1"), zero_sheet("B", **LONG)),
    "zero-100y-rate-1": (long_market("-1"), zero_sheet("B", **LONG)),
    "zero-100y-7pct": (long_market("0.07"), zero_sheet("B", **LONG)),
    "coupon-0.99-100y-rate+1": (long_market("1"), sheet("B", coupon_rate="0.99", **LONG)),
    "tiny-coupon-rate+1": (long_market("1"), sheet("B", coupon_rate="0.00000001", **LONG)),
    "min-notional": (long_market("1"), sheet("B", notional="0.01", **LONG)),
    "max-notional-rate-1": (long_market("-1"), sheet("B", notional="1000000000000000", coupon_rate="0.99", **LONG)),
    "redemption-1pct": (long_market("1"), sheet("B", redemption_percent="1", coupon_rate="0.00000001", **LONG)),
    "accrued-dominates-clean": (
        long_market("1"),
        sheet("B", coupon_rate="0.99", redemption_percent="1", coupon_frequency=1, day_count="ACT_365F", **LONG),
    ),
    "one-day-to-go": (
        market_doc(),
        sheet("B", issue_date="2026-06-12", accrual_start_date="2026-06-12", maturity_date="2026-12-14"),
    ),
    "neg-rate": (market_doc((("C", "-0.5"),)), sheet("B")),
}


@pytest.fixture(params=sorted(EXTREMES))
def extreme(request):
    mk, sh = EXTREMES[request.param]
    rows, m = world([sh], mk)
    return rows[0], m.curve("C"), m


def test_decimal_reference_is_precision_independent_on_supported_extremes(extreme):
    rb, cv, _ = extreme
    p50, p80, p100 = (price_reference(rb, cv, prec=p) for p in (50, 80, 100))
    scale = abs(p100.dirty) + abs(p100.accrued)  # error budget of a recombination of large quantities
    for a in (p50, p80):
        assert abs(a.dirty - p100.dirty) <= scale * Decimal(10) ** -40
        assert abs(a.clean - p100.clean) <= scale * Decimal(10) ** -40


def test_float64_scalar_agrees_with_reference_under_the_declared_scale_aware_tolerance(extreme):
    rb, cv, _ = extreme
    ref, sc = price_reference(rb, cv, prec=100), price_scalar(rb, cv)
    scale = float(abs(ref.dirty_per_100) + abs(ref.accrued) * 100 / ref.notional)
    assert abs(sc.dirty_per_100 - float(ref.dirty_per_100)) <= 1e-9 + 1e-10 * scale
    assert abs(sc.clean_per_100 - float(ref.clean_per_100)) <= 1e-9 + 1e-10 * scale


def test_pricing_output_is_strict_json(extreme):
    rb, _, m = extreme
    for engine in ("scalar", "batch", "reference"):
        out = price_rows([rb], m, engine=engine)
        json.dumps(out, allow_nan=False)  # raises on NaN/Infinity
        assert out[0]["status"] == "OK", (engine, out[0])


# ---- yield analytics -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("m", [1, 2, 4, 12])
@pytest.mark.parametrize("y", [-0.5, -0.05, 0.0, 0.05, 0.5, 5.0])
def test_analytic_duration_and_convexity_match_central_differences(m, y):
    flows = [(0.25 * k, 3.0 if k < 20 else 103.0) for k in range(1, 21)]
    h = 1e-4 * (1 + abs(y))
    p = lambda yy: price_from_yield(flows, yy, m)  # noqa: E731
    p0 = p(y)
    dur = -(p(y + h) - p(y - h)) / (2 * h * p0)
    cvx = (p(y + h) - 2 * p0 + p(y - h)) / (h * h * p0)
    r = yield_risk(flows, y, m)
    assert r.modified_duration == pytest.approx(dur, rel=1e-6)
    assert r.convexity == pytest.approx(cvx, rel=2e-4)
    assert r.dirty == pytest.approx(p0, rel=1e-12)


def test_yield_price_unrepresentable_is_a_typed_error_not_an_overflow():
    huge = [(1.0, 1e308), (1.0, 1e308)]
    with pytest.raises(NumericalError):
        yield_risk(huge, 0.0, 1)
    with pytest.raises(NumericalError):
        price_from_yield(huge, 0.0, 1)
    with pytest.raises(NumericalError):
        price_from_yield([(1000.0, 1.0)], -0.999999, 1)  # (1e-6)^-1000 overflows float64


def test_representable_extreme_yield_price_is_returned():
    assert price_from_yield([(1.0, 1e300)], 0.0, 1) == 1e300
    assert yield_risk([(1.0, 1e300), (2.0, 1e300)], 0.0, 1).dirty == pytest.approx(2e300)


def test_solver_round_trip_near_both_ends_of_the_supported_domain():
    flows = [(1.0, 5.0), (2.0, 105.0)]
    for y in (-0.999, -0.5, 0.0, 100.0, 9999.0):
        target = price_from_yield(flows, y, 1)
        assert abs(price_from_yield(flows, solve_ytm(flows, target, 1), 1) / target - 1) < 1e-11


# ---- demand bridge at tiny clean prices -----------------------------------------------------------------------------


def test_bridge_at_tiny_positive_clean_price_is_finite():
    rows, m = world([sheet("B", coupon_rate="0.00000001", redemption_percent="1", **LONG)], long_market("1"))
    cv = m.curve("C")
    old, new = price_scalar(rows[0], cv).clean_per_100, price_scalar(rows[0], cv, -0.01).clean_per_100
    assert 0 < old < 1e-5
    out = finite_shock_demand(-1.5, old, new)
    assert all(math.isfinite(v) for v in out.values())


@pytest.mark.parametrize(
    "beta,old,new", [(-3.0, 1.0, 1e-300), (-3.0, 1e-300, 1.0), (3.0, 1e-300, 1e300), (-1.5, 1.0, 1e-200)]
)
def test_bridge_overflow_is_a_typed_error_not_an_overflow_error(beta, old, new):
    try:
        out = finite_shock_demand(beta, old, new)
    except NumericalError:
        return
    assert all(math.isfinite(v) for v in out.values())


# ---- end-phase E14: finite-shock uncertainty, endpoints sorted whatever the sign of ln r -------------------------------


@pytest.mark.parametrize("old,new", [(100.0, 98.0), (100.0, 103.0), (100.0, 100.0), (7.0, 0.01)])
def test_finite_shock_interval_is_sorted_and_contains_the_point_estimate(old, new):
    from bondforge.analytics.bridge import finite_shock_demand, finite_shock_demand_interval

    beta, ci = -1.5, (-2.2, -0.8)
    out = finite_shock_demand_interval(ci, old, new)
    lo, hi = out["demand_ratio_ci_95"]
    point = finite_shock_demand(beta, old, new)["demand_ratio"]
    assert lo <= point <= hi and lo <= hi
    assert out["demand_change_pct_ci_95"] == pytest.approx([100 * (lo - 1), 100 * (hi - 1)])
    assert "not a prediction interval" in out["ci_scope"]
    r = new / old  # direct check of the monotone map in beta
    assert lo == pytest.approx(min(r**b for b in ci), rel=1e-12) and hi == pytest.approx(
        max(r**b for b in ci), rel=1e-12
    )


def test_finite_shock_interval_order_flips_with_the_sign_of_the_log_ratio():
    from bondforge.analytics.bridge import finite_shock_demand_interval

    ci = (-2.0, -1.0)
    down = finite_shock_demand_interval(ci, 100.0, 90.0)[
        "demand_ratio_ci_95"
    ]  # price falls: more negative beta => more demand
    up = finite_shock_demand_interval(ci, 100.0, 110.0)["demand_ratio_ci_95"]
    assert down[0] == pytest.approx(0.9**-1.0) and down[1] == pytest.approx(0.9**-2.0)
    assert up[0] == pytest.approx(1.1**-2.0) and up[1] == pytest.approx(1.1**-1.0)


@pytest.mark.parametrize("ci", [(float("nan"), 1.0), (1.0, float("inf")), (0.0, -1.0)])
def test_finite_shock_interval_refuses_bad_intervals(ci):
    from bondforge.analytics.bridge import finite_shock_demand_interval

    with pytest.raises(NumericalError):
        finite_shock_demand_interval(ci, 100.0, 99.0)


def test_scenario_rows_carry_sorted_intervals_and_a_one_bp_fraction_percent_conversion():
    from bondforge.demand.elasticity import ElasticityResult, demand_scenarios

    res = ElasticityResult(-1.5, 0.3, (-2.1, -0.9), None, None, 50, 60, {}, 4, 0.5, 5.0, 0.1, (), "x", {}, ())
    for row in demand_scenarios(res, "B", 100.0):
        lo, hi = row["demand_ratio_ci_95"]
        assert lo <= row["demand_ratio"] <= hi
    # a 1 bp rate move is 1e-4 in decimal rates: the linear bridge reports percent (x100) of d ln Q
    from bondforge.analytics.bridge import demand_bridge

    b = demand_bridge(-1.5, 101.0, 100.0, 4.0, "curve", 1.0)
    assert b["demand_change_pct_linear"] == pytest.approx(100 * (1.5 * 4.0 * 1.01) * 1e-4)
