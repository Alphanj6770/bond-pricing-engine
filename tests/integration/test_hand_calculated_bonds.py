"""Category-1 evidence (exact mathematical fixtures): two bonds worked out by hand, with every day count written down.

Nothing here comes from the engine's schedule or day-count code: the day counts below were counted on a calendar and the
discounting is `exp(-r t)`. They show the engine reproduces a transparent calculation. They are NOT market evidence (see
docs/VALIDATION_EVIDENCE.md for the three categories and what is not covered)."""

import math
from datetime import date
from fractions import Fraction as F

import pytest

from bondforge.contract.schedule import compile_contract
from bondforge.contract.settlement import resolve_settlement
from bondforge.market.curve import compile_market
from bondforge.models import CurveSpec, MarketSnapshot, QuoteType
from bondforge.pipeline import price_rows
from conftest import WEEKEND, make_spec

VAL = date(2026, 12, 10)
RATE = 0.06  # flat continuous zero rate; two nodes only so the curve is exactly flat in log DF


def market():
    nodes = ((date(2027, 12, 10), F(6, 100)), (date(2040, 12, 10), F(6, 100)))
    return compile_market(MarketSnapshot("hand", VAL, (CurveSpec("C", "INR", QuoteType.CONTINUOUS_ZERO_RATE, nodes),)))


def engines(spec, settle):
    rb = resolve_settlement(compile_contract(spec, WEEKEND), settle)
    m = market()
    return {e: price_rows([rb], m, engine=e)[0] for e in ("scalar", "batch", "reference")}


def df(days_from_valuation):
    return math.exp(-RATE * days_from_valuation / 365)


def test_regular_annual_bond_by_hand():
    """100 face, 5% annual, 2026-06-15 .. 2029-06-15, ACT/ACT ICMA, settled on the valuation date (T+0).

    accrued days 2026-06-15 -> 2026-12-10 = 15 + 31 + 31 + 30 + 31 + 30 + 10 = 178 of a 365-day period
    flow days from valuation: 2027-06-15 = 187; 2028-06-15 = 187 + 366 (29 Feb 2028) = 553; 2029-06-15 = 553 + 365 = 918
    """
    spec = make_spec(
        bond_id="HAND1", notional=F(100), coupon_rate=F(5, 100), frequency=1, day_count="ACT_ACT_ICMA",
        issue_date=date(2026, 6, 15), accrual_start=date(2026, 6, 15), maturity=date(2029, 6, 15), settlement_lag=0,
    )  # fmt: skip
    dirty = 5 * df(187) + 5 * df(553) + 105 * df(918)
    accrued = 5 * 178 / 365
    for name, out in engines(spec, VAL).items():
        assert out["status"] == "OK", name
        assert float(out["dirty_amount"]) == pytest.approx(dirty, rel=1e-13), name
        assert float(out["accrued_amount"]) == pytest.approx(accrued, rel=1e-13), name
        assert float(out["clean_amount"]) == pytest.approx(dirty - accrued, rel=1e-12), name
        assert float(out["clean_price_per_100"]) == pytest.approx(dirty - accrued, rel=1e-12), name  # face = 100


def test_irregular_long_first_coupon_semiannual_icma_bond_by_hand():
    """100 face, 8% semi-annual, accrual from 2026-10-01, first coupon 2027-06-15, maturity 2029-06-15 (15 Jun / 15 Dec grid),
    ACT/ACT ICMA, T+1 (valuation Thursday 2026-12-10 -> settlement Friday 2026-12-11), unadjusted payments.

    The first period is a LONG stub covering two quasi-coupon periods:
      [2026-06-15, 2026-12-15) = 183 days and [2026-12-15, 2027-06-15) = 182 days
      accrual factor = 75/(2*183) + 182/(2*182) = 75/366 + 1/2          (75 days = 2026-10-01 -> 2026-12-15)
    accrued to settlement = 8 * 71/366                                   (71 days = 2026-10-01 -> 2026-12-11, inside period 1)
    flow days from valuation: 187, 370, 553, 736, 918 for 2027-06-15, 2027-12-15, 2028-06-15, 2028-12-15, 2029-06-15
    each flow is discounted from SETTLEMENT: DF(d) / DF(1 day).
    """
    spec = make_spec(
        bond_id="HAND2", notional=F(100), coupon_rate=F(8, 100), frequency=2, day_count="ACT_ACT_ICMA",
        issue_date=date(2026, 10, 1), accrual_start=date(2026, 10, 1), first_coupon_date=date(2027, 6, 15),
        maturity=date(2029, 6, 15), settlement_lag=1,
    )  # fmt: skip
    stub = 8 * (75 / 366 + 0.5)
    flows = {187: stub, 370: 4.0, 553: 4.0, 736: 4.0, 918: 104.0}
    dirty = sum(a * df(d) / df(1) for d, a in flows.items())
    accrued = 8 * 71 / 366
    for name, out in engines(spec, date(2026, 12, 11)).items():
        assert out["status"] == "OK", name
        assert out["settlement_date"] == "2026-12-11", name
        assert float(out["accrued_amount"]) == pytest.approx(accrued, rel=1e-13), name
        assert float(out["dirty_amount"]) == pytest.approx(dirty, rel=1e-13), name
        assert float(out["clean_amount"]) == pytest.approx(dirty - accrued, rel=1e-12), name


def test_the_hand_flow_dates_are_the_engines_flow_dates():
    spec = make_spec(
        bond_id="HAND2", notional=F(100), coupon_rate=F(8, 100), frequency=2, day_count="ACT_ACT_ICMA",
        issue_date=date(2026, 10, 1), accrual_start=date(2026, 10, 1), first_coupon_date=date(2027, 6, 15),
        maturity=date(2029, 6, 15), settlement_lag=1,
    )  # fmt: skip
    rb = resolve_settlement(compile_contract(spec, WEEKEND), date(2026, 12, 11))
    assert [(d - VAL).days for d, _ in rb.flows] == [187, 370, 553, 736, 918]
    assert float(rb.flows[0][1]) == pytest.approx(8 * (75 / 366 + 0.5), rel=1e-14)
