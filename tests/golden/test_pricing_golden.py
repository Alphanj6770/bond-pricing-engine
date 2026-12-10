"""Pricing fixtures with hand-derived expectations (G1, G2, G9, G10, G10b) and engine parity."""

import decimal
import math
from datetime import date
from decimal import Decimal
from fractions import Fraction as F

import pytest

from bondforge.analytics.yield_risk import flow_times, price_from_yield
from bondforge.contract.schedule import compile_contract
from bondforge.contract.settlement import resolve_settlement
from bondforge.conventions.calendars import PaymentConvention
from bondforge.errors import CurveDomainError, SettlementError, ValidationError
from bondforge.market.curve import compile_market
from bondforge.models import CurveSpec, MarketSnapshot, QuoteType
from bondforge.pricing.reference import price_reference
from bondforge.pricing.scalar import price_scalar
from conftest import WEEKEND, flat_zero_market, make_spec, zero_spec

D = date


def test_g1_pure_discounting_flat_yield():
    got = price_from_yield([(1.0, 80.0), (2.0, 80.0), (3.0, 1080.0)], 0.10, 1)
    assert got == pytest.approx(950.2629601803155, abs=1e-10)
    exact = F(80) / F(11, 10) + F(80) / F(11, 10) ** 2 + F(1080) / F(11, 10) ** 3
    assert float(exact) == pytest.approx(got, abs=1e-10)


def _df_market(valuation, nodes, curve_id="C"):
    return compile_market(
        MarketSnapshot(
            "s", valuation, (CurveSpec(curve_id, "INR", QuoteType.DISCOUNT_FACTOR, tuple((d, F(v)) for d, v in nodes)),)
        )
    )


def test_g2_and_g9_settlement_normalisation_zero_coupon():
    # DF(v->s)=0.98, DF(v->pay)=0.90, redemption 1000 -> 1000*0.90/0.98, not 900
    val, s, pay = D(2026, 12, 10), D(2026, 12, 11), D(2027, 12, 10)
    m = _df_market(val, [(s, "0.98"), (pay, "0.90")])
    c = compile_contract(
        zero_spec(notional=F(1000), maturity=pay, accrual_start=D(2026, 1, 1), issue_date=D(2026, 1, 1)), WEEKEND
    )
    rb = resolve_settlement(c, s)
    expected = F(1000 * 90, 98)
    ref = price_reference(rb, m.curve("C"))
    with decimal.localcontext() as ctx:  # explicit precision: the ambient default is only 28 digits
        ctx.prec = 80
        want = Decimal(expected.numerator) / Decimal(expected.denominator)
        assert abs(ref.dirty - want) < Decimal("1e-45")
    assert ref.accrued == 0 and ref.clean == ref.dirty
    sc = price_scalar(rb, m.curve("C"))
    assert sc.dirty == pytest.approx(918.3673469387755, rel=1e-14)
    assert sc.dirty_per_100 == pytest.approx(91.83673469387755, rel=1e-14)


def test_settlement_normalised_df_is_the_ratio_of_valuation_dfs():
    val, s, pay = D(2026, 12, 10), D(2026, 12, 11), D(2027, 12, 10)
    cv = _df_market(val, [(s, "0.98"), (pay, "0.90")]).curve("C")
    rb = resolve_settlement(
        compile_contract(zero_spec(maturity=pay, accrual_start=D(2026, 1, 1), issue_date=D(2026, 1, 1)), WEEKEND), s
    )
    df = price_scalar(rb, cv, audit=True).cashflows[0].df
    assert df == pytest.approx(0.90 / 0.98, rel=1e-14)  # D_v(pay)/D_v(s); not D_v(pay) = 0.90
    assert abs(df - 0.90) > 0.01


def _par_flows(spec, settlement):
    rb = resolve_settlement(compile_contract(spec, WEEKEND), settlement)
    return rb, [(t, float(a)) for t, (_, a) in zip(flow_times(settlement, rb.flows), rb.flows, strict=True)]


def test_g10_par_bond_annual_exact_times():
    spec = make_spec(
        notional=F(100), frequency=1, accrual_start=D(2025, 1, 1), issue_date=D(2025, 1, 1), maturity=D(2027, 1, 1)
    )
    rb, flows = _par_flows(spec, D(2025, 1, 1))
    assert [t for t, _ in flows] == [1.0, 2.0]
    assert price_from_yield(flows, 0.08, 1) == pytest.approx(100.0, abs=1e-12)
    assert rb.accrued == 0


def test_g10b_semiannual_is_not_exactly_par_under_act365f_periodic():
    spec = make_spec(
        notional=F(100), frequency=2, accrual_start=D(2027, 1, 1), issue_date=D(2027, 1, 1), maturity=D(2028, 1, 1)
    )
    _, flows = _par_flows(spec, D(2027, 1, 1))
    p = price_from_yield(flows, 0.08, 2)
    assert p == pytest.approx(100.00124005380822, abs=1e-10) and abs(p - 100) > 1e-3


def test_yield_price_domain_error():
    with pytest.raises(ValidationError):
        price_from_yield([(1.0, 100.0)], -1.0, 1)


# ---- engine parity and context independence -------------------------------------------------


def _portfolio():
    mk = []
    for i, (df, freq, pc, eom, mat) in enumerate(
        [
            ("ACT_ACT_ICMA", 2, PaymentConvention.FOLLOWING, False, D(2031, 3, 15)),
            ("ACT_360", 4, PaymentConvention.MODIFIED_FOLLOWING, True, D(2030, 11, 30)),
            ("E30_360", 12, PaymentConvention.PRECEDING, True, D(2028, 2, 29)),
            ("ACT_ACT_ISDA", 1, PaymentConvention.UNADJUSTED, False, D(2035, 6, 30)),
            ("ACT_365F", 2, PaymentConvention.FOLLOWING, False, D(2029, 9, 1)),
        ]
    ):
        mk.append(
            make_spec(
                bond_id=f"B{i}",
                day_count=df,
                frequency=freq,
                payment_convention=pc,
                end_of_month=eom,
                maturity=mat,
                accrual_start=D(2026, 2, 3),
                issue_date=D(2026, 2, 3),
            )
        )
    return mk


def test_scalar_matches_reference_within_policy_tolerance():
    market = compile_market(flat_zero_market(rate="0.065"))
    curve = market.curve("C")
    for spec in _portfolio():
        rb = resolve_settlement(compile_contract(spec, WEEKEND), D(2026, 12, 11))
        ref = price_reference(rb, curve)
        sc = price_scalar(rb, curve)
        for got, want in ((sc.dirty_per_100, ref.dirty_per_100), (sc.clean_per_100, ref.clean_per_100)):
            assert abs(got - float(want)) <= 1e-9 + 1e-10 * abs(float(want)), spec.bond_id
        assert sc.accrued == float(ref.accrued)
        assert sc.dirty == pytest.approx(math.fsum(r.pv for r in price_scalar(rb, curve, audit=True).cashflows))


def test_reference_ignores_ambient_decimal_context_and_is_stable_at_80_digits():
    curve = compile_market(flat_zero_market()).curve("C")
    rb = resolve_settlement(compile_contract(_portfolio()[0], WEEKEND), D(2026, 12, 11))
    base = price_reference(rb, curve)
    with decimal.localcontext() as ctx:
        ctx.prec = 5
        ctx.rounding = decimal.ROUND_DOWN
        again = price_reference(rb, curve)
    assert again.dirty == base.dirty and again.clean == base.clean
    hi = price_reference(rb, curve, prec=80)
    assert abs(hi.dirty - base.dirty) / base.dirty < Decimal("1e-40")


def test_shift_parallel_curve_matches_analytic_ratio():
    curve = compile_market(flat_zero_market()).curve("C")
    rb = resolve_settlement(compile_contract(_portfolio()[0], WEEKEND), D(2026, 12, 11))
    up = price_scalar(rb, curve, 1e-4).dirty
    dn = price_scalar(rb, curve, -1e-4).dirty
    base = price_scalar(rb, curve).dirty
    assert dn > base > up  # I09: a parallel rate increase lowers price
    ref_up = price_reference(rb, curve, F(1, 10_000)).dirty
    assert float(ref_up) == pytest.approx(up, rel=1e-13)
    with pytest.raises(ValidationError):
        price_scalar(rb, curve, 1.5)


def test_compatibility_errors():
    rb = resolve_settlement(compile_contract(_portfolio()[0], WEEKEND), D(2026, 12, 11))
    short = compile_market(
        MarketSnapshot(
            "s",
            D(2026, 12, 10),
            (CurveSpec("C", "INR", QuoteType.CONTINUOUS_ZERO_RATE, ((D(2028, 12, 10), F(7, 100)),)),),
        )
    ).curve("C")
    with pytest.raises(CurveDomainError):
        price_scalar(rb, short)  # curve ends before last payment
    usd = compile_market(
        MarketSnapshot(
            "s",
            D(2026, 12, 10),
            (CurveSpec("C", "USD", QuoteType.CONTINUOUS_ZERO_RATE, ((D(2040, 12, 10), F(7, 100)),)),),
        )
    ).curve("C")
    with pytest.raises(CurveDomainError):
        price_reference(rb, usd)
    stale = compile_market(flat_zero_market(valuation=D(2026, 12, 20))).curve("C")
    with pytest.raises(SettlementError):
        price_scalar(rb, stale)  # portfolio resolved for an earlier settlement than this market


def test_log_linear_interpolation_midpoint_and_domain():
    m = _df_market(D(2026, 1, 1), [(D(2027, 1, 1), "0.95"), (D(2028, 1, 1), "0.90")])
    c = m.curve("C")
    assert c.log_df(D(2027, 1, 1)) == pytest.approx(math.log(0.95))
    mid = D(2027, 7, 2)  # 182 of 365 days between the two nodes
    w = 182 / 365
    assert c.log_df(mid) == pytest.approx((1 - w) * math.log(0.95) + w * math.log(0.90), abs=1e-15)
    with pytest.raises(CurveDomainError):
        c.log_df(D(2028, 1, 2))  # beyond last node: no extrapolation
    with pytest.raises(CurveDomainError):
        c.log_df(D(2025, 12, 31))


def test_negative_rates_give_df_above_one():
    m = compile_market(flat_zero_market(rate="-0.01"))
    assert m.curve("C").log_df(D(2030, 1, 1)) > 0


def test_curve_validation():
    def build(nodes, qt=QuoteType.CONTINUOUS_ZERO_RATE):
        return compile_market(MarketSnapshot("s", D(2026, 12, 10), (CurveSpec("C", "INR", qt, tuple(nodes)),)))

    bad = [
        [(D(2027, 12, 10), F(7, 100)), (D(2027, 12, 10), F(7, 100))],  # duplicate
        [(D(2028, 12, 10), F(7, 100)), (D(2027, 12, 10), F(7, 100))],  # unsorted
        [(D(2026, 1, 1), F(7, 100))],  # before valuation
        [(D(2027, 12, 10), F(2))],  # |rate| > 1
        [],  # empty
        [(D(2200, 1, 1), F(1, 100))],  # beyond 101 years
    ]
    for nodes in bad:
        with pytest.raises(CurveDomainError):
            build(nodes)
    for v in (F(0), F(-1), F(10_000), F(1, 10**13)):
        with pytest.raises(CurveDomainError):
            build([(D(2027, 12, 10), v)], QuoteType.DISCOUNT_FACTOR)
    with pytest.raises(CurveDomainError):  # node on valuation date implying DF != 1
        build([(D(2026, 12, 10), F(1, 2)), (D(2027, 12, 10), F(1, 2))], QuoteType.DISCOUNT_FACTOR)
    build([(D(2027, 12, 10), F(7, 100))])  # a single future node is a valid curve
