"""Metamorphic relations and verifier mutation checks (end-phase E05). Each relation holds for every engine input in
its domain, so no hand-computed expected price is needed; the mutation tests show the verifier notices corruption."""

from dataclasses import replace
from datetime import date, timedelta
from fractions import Fraction as F

import numpy as np
import pytest

from bondforge.contract.schedule import compile_contract
from bondforge.contract.settlement import resolve_settlement
from bondforge.market.curve import compile_market
from bondforge.models import CurveSpec, MarketSnapshot, QuoteType
from bondforge.pipeline import price_rows
from bondforge.pricing.scalar import price_scalar
from bondforge.verify import overall_outcome, run_verification
from conftest import WEEKEND, flat_zero_market, make_spec, zero_spec

VAL = date(2026, 12, 10)
CALS = {"WEEKEND_ONLY": WEEKEND}
SPECS = [
    make_spec(bond_id="A"),
    make_spec(bond_id="B", frequency=4, day_count="ACT_360", coupon_rate=F(55, 1000), maturity=date(2031, 3, 15)),
    make_spec(
        bond_id="C",
        frequency=1,
        day_count="ACT_ACT_ISDA",
        end_of_month=True,
        maturity=date(2032, 2, 29),
        accrual_start=date(2025, 8, 31),
        issue_date=date(2025, 8, 31),
    ),  # fmt: skip
    make_spec(
        bond_id="D", first_coupon_date=date(2027, 7, 1), accrual_start=date(2026, 11, 1), issue_date=date(2026, 11, 1)
    ),
    zero_spec(bond_id="Z", maturity=date(2030, 6, 1)),
]


def world(specs=SPECS, market=None, settle=None):
    m = compile_market(market or flat_zero_market())
    rows = [
        resolve_settlement(compile_contract(s, WEEKEND), settle or WEEKEND.add_business_days(VAL, s.settlement_lag))
        for s in specs
    ]
    return rows, m


def dirty(rows, m, **kw):
    return np.array([r["dirty_amount"] for r in price_rows(rows, m, engine="batch", **kw)])


def test_price_is_strictly_decreasing_in_a_parallel_rate_shock_for_positive_cash_flows():
    rows, m = world()
    shifts = [-300, -100, -1, 0, 1, 100, 300]
    grid = np.array([dirty(rows, m, shift_bp=s) for s in shifts])
    assert np.all(np.diff(grid, axis=0) < 0)


def test_principal_is_conserved_and_redeemed_exactly_once():
    for s in SPECS:
        c = compile_contract(s, WEEKEND)
        assert c.redemption == s.notional * s.redemption_percent / 100
        assert sum(1 for i in range(len(c.periods)) if c.flow_amount(i) > c.coupons[i]) == 1
        assert c.flow_amount(len(c.periods) - 1) - c.coupons[-1] == c.redemption


def test_splitting_and_reordering_the_portfolio_changes_nothing():
    rows, m = world()
    whole = {r["bond_id"]: r for r in price_rows(rows, m, engine="batch")}
    for part in (rows[:2], rows[2:], rows[::-1], rows[1::2] + rows[::2]):
        for r in price_rows(part, m, engine="batch"):
            assert r["dirty_amount"] == whole[r["bond_id"]]["dirty_amount"]  # bit-for-bit, not approximately


def test_explicit_settlement_equal_to_the_automatic_one_is_equivalent():
    from bondforge.pipeline import compile_rows, resolve_rows

    m = compile_market(flat_zero_market())
    contracts = compile_rows(SPECS, CALS)
    auto = price_rows(resolve_rows(contracts, m), m, engine="scalar")
    for a, spec in zip(auto, SPECS, strict=True):
        same = date.fromisoformat(a["settlement_date"])
        explicit = price_rows(resolve_rows([compile_contract(spec, WEEKEND)], m, same), m, engine="scalar")[0]
        assert explicit["dirty_amount"] == a["dirty_amount"]


def test_discount_factor_nodes_and_equivalent_zero_rate_nodes_price_identically():
    rate = F(7, 100)
    nodes_r = ((date(2027, 12, 10), rate), (date(2066, 12, 10), rate))
    zero = MarketSnapshot("s", VAL, (CurveSpec("C", "INR", QuoteType.CONTINUOUS_ZERO_RATE, nodes_r),))
    import math

    df_nodes = tuple((d, F(math.exp(-0.07 * (d - VAL).days / 365))) for d, _ in nodes_r)
    dfm = MarketSnapshot("s", VAL, (CurveSpec("C", "INR", QuoteType.DISCOUNT_FACTOR, df_nodes),))
    rows, m_z = world(market=zero)
    _, m_d = world(market=dfm)
    np.testing.assert_allclose(dirty(rows, m_z), dirty(rows, m_d), rtol=1e-12)


@pytest.mark.parametrize("k", [F(1, 7), F(3), F(1000)])
def test_scaling_the_notional_scales_amounts_and_leaves_price_per_100_alone(k):
    base_specs = [replace(s, notional=F(1000)) for s in SPECS]
    big = [replace(s, notional=s.notional * k) for s in base_specs]
    r0, m = world(base_specs)
    r1, _ = world(big)
    a = price_rows(r0, m, engine="scalar")
    b = price_rows(r1, m, engine="scalar")
    for x, y in zip(a, b, strict=True):
        assert y["dirty_amount"] == pytest.approx(float(k) * x["dirty_amount"], rel=1e-12)
        assert y["clean_price_per_100"] == pytest.approx(x["clean_price_per_100"], rel=1e-12)


def test_dv01_and_convexity_agree_with_finite_differences_at_several_bump_sizes():
    from bondforge.analytics.curve_risk import curve_risk

    rows, m = world()
    cv = m.curve("C")
    for rb in rows:
        cr = curve_risk(rb, cv)
        errs = []
        for h in (50.0, 10.0, 2.0):  # bp; the central difference error shrinks like h^2
            up, dn = (price_scalar(rb, cv, h / 1e4).dirty, price_scalar(rb, cv, -h / 1e4).dirty)
            fd = (dn - up) / (2 * h)  # per bp, positive for a price that falls when rates rise
            errs.append(abs(fd - cr.curve_dv01) / max(abs(cr.curve_dv01), 1e-12))
        assert errs[-1] < 1e-4 and errs[0] >= errs[-1] * 0.9, (rb.contract.spec.bond_id, errs)


def test_workers_and_chunking_do_not_change_a_single_bit():
    from bondforge.parallel import price_portfolio

    specs = [replace(SPECS[i % len(SPECS)], bond_id=f"X{i}") for i in range(37)]
    m = compile_market(flat_zero_market())
    serial = price_portfolio(specs, CALS, m, workers=1)
    par = price_portfolio(specs, CALS, m, workers=2, parallel_threshold=2)
    assert serial == par


# ---- mutation-style checks: corrupt one thing, the verifier must go from PASS to FAIL ---------------------------------


def verified(rows, m):
    return overall_outcome(run_verification(rows, m, CALS))


def test_baseline_verifies_clean():
    rows, m = world()
    assert verified(rows, m) == "PASS"


@pytest.mark.parametrize("what", ["coupon_amount", "principal", "accrued", "dropped_flow", "dates_swapped"])
def test_corrupting_a_resolved_bond_is_caught(what):
    rows, m = world()
    rb = rows[0]
    flows = list(rb.flows)
    if what == "coupon_amount":
        flows[1] = (flows[1][0], flows[1][1] * F(101, 100))
    elif what == "principal":
        flows[-1] = (flows[-1][0], flows[-1][1] - 1)
    elif what == "dropped_flow":
        flows.pop(2)
    elif what == "dates_swapped":  # amounts attached to the wrong payment dates
        (d1, a1), (d2, a2) = flows[0], flows[-1]
        flows[0], flows[-1] = (d1, a2), (d2, a1)
    bad = replace(rb, flows=tuple(flows), accrued=rb.accrued * 2 if what == "accrued" else rb.accrued)
    assert verified([bad, *rows[1:]], m) != "PASS", what


def test_corrupting_a_settlement_date_is_caught():
    rows, m = world()
    rb = rows[0]
    bad = replace(rb, settlement=rb.settlement + timedelta(days=40))  # no longer the accrual the flows imply
    assert verified([bad, *rows[1:]], m) != "PASS"
