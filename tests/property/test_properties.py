"""Property-based tests (Hypothesis): random contracts either price with invariants intact or fail with a TYPED error."""

from datetime import date, timedelta
from fractions import Fraction as F

import numpy as np
import pytest
from hypothesis import HealthCheck, assume, event, given, settings
from hypothesis import strategies as st

from bondforge.analytics.yield_risk import price_from_yield, solve_ytm
from bondforge.contract.schedule import compile_contract
from bondforge.contract.settlement import resolve_settlement
from bondforge.conventions.calendars import Calendar, PaymentConvention
from bondforge.conventions.dates import add_months
from bondforge.errors import BondforgeError
from bondforge.market.curve import compile_market
from bondforge.models import CurveSpec, MarketSnapshot, QuoteType
from bondforge.pricing.batch import compile_portfolio, price_batch
from bondforge.pricing.scalar import price_scalar
from conftest import WEEKEND, make_spec, zero_spec

PROFILE = settings(
    max_examples=150,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
)
VAL = date(2026, 12, 10)
HOLIDAY_CAL = Calendar.make("WEEKEND_ONLY", [5, 6], [date(2027, 1, 26), date(2027, 8, 15), date(2028, 12, 25)])

days = st.dates(min_value=date(2015, 1, 1), max_value=date(2060, 12, 31))
specs = st.builds(
    lambda start, term_months, freq, dc, pc, eom, coupon, red, notional: make_spec(
        accrual_start=start,
        issue_date=start,
        maturity=add_months(start, term_months, eom),
        frequency=freq,
        day_count=dc,
        payment_convention=pc,
        end_of_month=eom,
        coupon_rate=F(coupon, 10_000),
        redemption_percent=F(red),
        notional=F(notional),
    ),
    days,
    st.integers(1, 480),
    st.sampled_from([1, 2, 4, 12]),
    st.sampled_from(["ACT_360", "ACT_365F", "E30_360", "ACT_ACT_ISDA", "ACT_ACT_ICMA"]),
    st.sampled_from(list(PaymentConvention)),
    st.booleans(),
    st.one_of(st.just(0), st.integers(1, 3000)),
    st.sampled_from([100, 100, 105, 90, 1000]),
    st.sampled_from([1, 100, 1_000_000, 10**12]),
)


def _live(mo, extra, short, freq, dc, pc, eom, coupon, red, notional):
    """A contract that is live at the valuation date: accrual start before it, maturity after it."""
    maturity = VAL + timedelta(days=mo)
    months = (maturity.year - VAL.year) * 12 + (maturity.month - VAL.month) + 2 + extra
    start = add_months(maturity, -months, eom) - timedelta(days=short)
    return make_spec(
        accrual_start=start,
        issue_date=start,
        maturity=maturity,
        frequency=freq,
        day_count=dc,
        payment_convention=pc,
        end_of_month=eom,
        coupon_rate=F(coupon, 10_000),
        redemption_percent=F(red),
        notional=F(notional),
    )


live_specs = st.builds(
    _live,
    st.integers(40, 12_000),
    st.integers(0, 120),
    st.integers(0, 60),
    st.sampled_from([1, 2, 4, 12]),
    st.sampled_from(["ACT_360", "ACT_365F", "E30_360", "ACT_ACT_ISDA", "ACT_ACT_ICMA"]),
    st.sampled_from(list(PaymentConvention)),
    st.booleans(),
    st.one_of(st.just(0), st.integers(1, 3000)),
    st.sampled_from([100, 100, 105, 90, 1000]),
    st.sampled_from([1, 100, 1_000_000, 10**12]),
)


def market(rate="0.07"):
    nodes = ((VAL + timedelta(days=366), F(rate)), (VAL + timedelta(days=36_800), F(rate) + F(1, 100)))
    return compile_market(MarketSnapshot("m", VAL, (CurveSpec("C", "INR", QuoteType.CONTINUOUS_ZERO_RATE, nodes),)))


@PROFILE
@given(spec=specs, offset=st.integers(0, 20_000))
def test_random_contracts_are_valid_or_fail_with_a_typed_error(spec, offset):
    """Out-of-sample / adversarial inputs must never produce an untyped exception or a silently wrong price."""
    cal = HOLIDAY_CAL
    try:
        c = compile_contract(spec, cal)
        # I01 partition, strictly increasing accrual boundaries, ordered payments, exact factors
        for a, b in zip(c.periods, c.periods[1:], strict=False):
            assert a.accrual_end == b.accrual_start and a.payment_date <= b.payment_date
        assert c.periods[0].accrual_start == spec.accrual_start and c.periods[-1].accrual_end == spec.maturity
        if spec.day_count == "ACT_ACT_ICMA":
            for p in c.periods:
                if p.kind == "REGULAR":
                    assert p.factor == F(1, spec.frequency)
                assert F(0) < p.factor <= F(2, spec.frequency)  # at most a two-tenor long stub
        for p in c.periods:
            if spec.payment_convention is not PaymentConvention.UNADJUSTED:
                assert cal.is_business_day(p.payment_date)
        # I02 principal conservation: redemption paid exactly once
        assert sum(c.flow_amount(i) - c.coupons[i] for i in range(len(c.periods))) == c.redemption
        settle = spec.accrual_start + timedelta(days=offset)
        rb = resolve_settlement(c, settle)
    except BondforgeError as e:
        event(f"typed rejection: {type(e).__name__}")
        return  # explicit, typed rejection is an acceptable outcome
    event("priced and checked")
    # accrued interest is bounded by the current period's coupon and non-negative; flows are strictly after settlement
    cur = c.periods[rb.first_live]
    assert 0 <= rb.accrued <= c.coupons[rb.first_live]
    assert all(d > rb.settlement for d, _ in rb.flows)
    assert cur.accrual_start <= rb.settlement < cur.accrual_end


@PROFILE
@given(spec=live_specs, scale=st.sampled_from([2, 7, 1000]), bump=st.integers(1, 150))
def test_price_invariants_on_random_contracts(spec, scale, bump):
    cal = HOLIDAY_CAL
    m = market()
    cv = m.curve("C")
    try:
        rb = resolve_settlement(compile_contract(spec, cal), cal.add_business_days(VAL, spec.settlement_lag))
        base = price_scalar(rb, cv)
        big = price_scalar(resolve_settlement(compile_contract(make_spec_like(spec, scale), cal), rb.settlement), cv)
        up = price_scalar(rb, cv, bump / 1e4)
    except BondforgeError as e:
        event(f"typed rejection: {type(e).__name__}")
        assume(False)
        return
    event("priced and checked")
    assert base.dirty > 0 and np.isfinite(base.dirty)  # I03: positive finite value
    assert base.clean == pytest.approx(base.dirty - base.accrued)  # I05
    assert big.clean_per_100 == pytest.approx(base.clean_per_100, rel=1e-12)  # I07: linear in notional
    assert big.dirty == pytest.approx(scale * base.dirty, rel=1e-12)
    assert up.dirty < base.dirty  # I09: a parallel rate increase lowers the price


def make_spec_like(spec, scale):
    import dataclasses

    return dataclasses.replace(spec, notional=spec.notional * scale)


@PROFILE
@given(st.lists(live_specs, min_size=1, max_size=12), st.integers(1, 40), st.randoms(use_true_random=False))
def test_batch_equals_scalar_is_permutation_and_chunk_invariant(spec_list, cells, rnd):
    from bondforge.pipeline import compile_rows, resolve_rows

    spec_list = [s.__class__(**{**s.__dict__, "bond_id": f"P{i}"}) for i, s in enumerate(spec_list)]
    m = market()
    rows = resolve_rows(compile_rows(spec_list, {"WEEKEND_ONLY": HOLIDAY_CAL}), m)
    port = compile_portfolio(rows, valuation_date=VAL)
    ref = price_batch(port, m)
    for i, r in enumerate(rows):
        if hasattr(r, "flows"):
            sc = price_scalar(r, m.curve("C"))
            assert ref.status[i] == "OK"
            assert abs(ref.dirty_per_100(0)[i] - sc.dirty_per_100) <= 1e-9 + 1e-10 * abs(sc.dirty_per_100)
        else:
            assert ref.status[i] in ("ERROR", "MATURED") and np.isnan(ref.dirty[0, i])
    # chunk independence (bit-for-bit)
    assert np.array_equal(price_batch(port, m, chunk_cells=cells).dirty, ref.dirty, equal_nan=True)
    # permutation equivariance
    perm = list(range(len(rows)))
    rnd.shuffle(perm)
    shuffled = price_batch(compile_portfolio([rows[j] for j in perm], valuation_date=VAL), m).dirty[0]
    back = np.empty_like(shuffled)
    back[perm] = shuffled
    assert np.array_equal(back, ref.dirty[0], equal_nan=True)


@PROFILE
@given(
    flows=st.lists(st.tuples(st.floats(0.01, 60.0), st.floats(0.01, 1e6)), min_size=1, max_size=40),
    y=st.floats(-0.6, 3.0),
    m=st.sampled_from([1, 2, 4, 12]),
)
def test_i12_ytm_round_trip_and_i08_monotonicity(flows, y, m):
    assume(y > -m + 1e-6)
    p = price_from_yield(flows, y, m)
    assume(np.isfinite(p) and 1e-12 < p < 1e150)
    assert solve_ytm(flows, p, m) == pytest.approx(y, abs=1e-8, rel=1e-8)
    assert price_from_yield(flows, y + 1e-3, m) < p  # I08


@PROFILE
@given(st.integers(0, 3000), st.sampled_from(["0.07", "-0.02", "0", "0.15"]))
def test_dated_zero_coupon_equals_redemption_times_normalised_df(offset, rate):
    spec = zero_spec(
        accrual_start=VAL - timedelta(days=30),
        issue_date=VAL - timedelta(days=30),
        maturity=VAL + timedelta(days=60 + offset),
        notional=F(1000),
        payment_convention=PaymentConvention.UNADJUSTED,
    )
    m = market(rate)
    cv = m.curve("C")
    rb = resolve_settlement(compile_contract(spec, WEEKEND), VAL + timedelta(days=1))
    p = price_scalar(rb, cv, audit=True)
    d = rb.flows[0][0]
    expect = 1000 * np.exp(cv.log_df(d) - cv.log_df(rb.settlement))  # I11
    assert p.dirty == pytest.approx(expect, rel=1e-13)
