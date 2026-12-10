from datetime import date
from fractions import Fraction

import pytest

from bondforge.conventions.calendars import Calendar, PaymentConvention
from bondforge.models import BondSpec, CurveSpec, InstrumentType, MarketSnapshot, QuoteType

WEEKEND = Calendar.make("WEEKEND_ONLY", [5, 6])


def make_spec(**kw) -> BondSpec:
    base = dict(
        bond_id="T1",
        instrument_type=InstrumentType.FIXED_RATE_BULLET,
        currency="INR",
        notional=Fraction(1000),
        coupon_rate=Fraction(8, 100),
        issue_date=date(2026, 1, 1),
        accrual_start=date(2026, 1, 1),
        maturity=date(2029, 1, 1),
        frequency=2,
        day_count="ACT_ACT_ICMA",
        calendar_id="WEEKEND_ONLY",
        payment_convention=PaymentConvention.UNADJUSTED,
        end_of_month=False,
        first_coupon_date=None,
        settlement_lag=1,
        redemption_percent=Fraction(100),
        curve_id="C",
        ex_coupon_days=0,
    )
    base.update(kw)
    return BondSpec(**base)


def zero_spec(**kw) -> BondSpec:
    kw.setdefault("instrument_type", InstrumentType.ZERO_COUPON)
    kw.setdefault("coupon_rate", Fraction(0))
    kw.setdefault("frequency", None)
    kw.setdefault("day_count", None)
    return make_spec(**kw)


def flat_zero_market(valuation=date(2026, 12, 10), rate="0.07", curve_id="C", years=40) -> MarketSnapshot:
    nodes = tuple((date(valuation.year + y, valuation.month, valuation.day), Fraction(rate)) for y in (1, years))
    return MarketSnapshot("snap", valuation, (CurveSpec(curve_id, "INR", QuoteType.CONTINUOUS_ZERO_RATE, nodes),))


@pytest.fixture
def weekend():
    return WEEKEND
