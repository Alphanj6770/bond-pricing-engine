"""Seeded generator of valid, heterogeneous bond portfolios and market snapshots (tests and benchmarks)."""

from __future__ import annotations

import random
from datetime import date, timedelta
from fractions import Fraction

from bondforge.conventions.calendars import Calendar, PaymentConvention
from bondforge.conventions.dates import add_months
from bondforge.models import BondSpec, CurveSpec, InstrumentType, MarketSnapshot, QuoteType

DAY_COUNTS = ["ACT_360", "ACT_365F", "E30_360", "ACT_ACT_ISDA", "ACT_ACT_ICMA"]
CONVENTIONS = list(PaymentConvention)
GENERATOR_VERSION = 1


def default_calendars() -> dict[str, Calendar]:
    hols = [date(y, m, d) for y in range(2026, 2060) for (m, d) in ((1, 26), (8, 15), (12, 25))]
    return {
        "WEEKEND_ONLY": Calendar.make("WEEKEND_ONLY", [5, 6]),
        "HOLIDAYS": Calendar.make("HOLIDAYS", [5, 6], hols),
    }


def generate_portfolio(
    n: int, seed: int, valuation: date = date(2026, 12, 10), curves: tuple[str, ...] = ("C1", "C2", "C3")
) -> list[BondSpec]:
    rng = random.Random(seed)
    out: list[BondSpec] = []
    for i in range(n):
        freq = rng.choice([1, 2, 4, 12])
        tenor = 12 // freq
        eom = rng.random() < 0.3
        maturity = valuation + timedelta(days=rng.randint(40, 30 * 365))
        if eom and rng.random() < 0.7:
            maturity = add_months(date(maturity.year, maturity.month, 1), 1) - timedelta(days=1)  # a month-end
        months = (maturity.year - valuation.year) * 12 + (maturity.month - valuation.month) + 2 + rng.randint(0, 60)
        start = add_months(maturity, -months, eom)
        fc = None
        zero = rng.random() < 0.06
        if not zero:
            roll = rng.random()
            if roll < 0.35:  # short stub: start strictly between grid points
                start = start - timedelta(days=rng.randint(1, max(1, tenor * 28 - 1)))
            elif roll < 0.45:  # explicit long front stub on the maturity grid
                grid = [add_months(maturity, -k * tenor, eom) for k in range(months // tenor + 4)]
                k2 = next(k for k, g in enumerate(grid) if g <= valuation - timedelta(days=90))
                if k2 >= 2:
                    lo2, lo1 = grid[k2], grid[k2 - 1]
                    start = lo2 + timedelta(days=rng.randint(0, min(60, (lo1 - lo2).days - 1)))
                    fc = grid[k2 - 2]
        if zero:
            start = valuation - timedelta(days=rng.randint(30, 3 * 365))
        pc = rng.choice(CONVENTIONS)
        out.append(
            BondSpec(
                bond_id=f"B{i:07d}",
                instrument_type=InstrumentType.ZERO_COUPON if zero else InstrumentType.FIXED_RATE_BULLET,
                currency="INR",
                notional=Fraction(rng.choice([100, 1000, 25_000, 1_000_000, 50_000_000])),
                coupon_rate=Fraction(0) if zero else Fraction(rng.randint(100, 1400), 10_000),
                issue_date=start,
                accrual_start=start,
                maturity=maturity,
                frequency=None if zero else freq,
                day_count=None if zero else rng.choice(DAY_COUNTS),
                calendar_id=rng.choice(["WEEKEND_ONLY", "HOLIDAYS"]),
                payment_convention=pc,
                end_of_month=False if zero else eom,
                first_coupon_date=fc,
                settlement_lag=rng.choice([0, 1, 1, 2]),
                redemption_percent=Fraction(105) if rng.random() < 0.05 else Fraction(100),
                curve_id=rng.choice(curves),
            )
        )
    return out


def generate_market(
    seed: int, valuation: date = date(2026, 12, 10), curves: tuple[str, ...] = ("C1", "C2", "C3"), level: float = 0.07
) -> MarketSnapshot:
    rng = random.Random(seed)
    out = []
    for cid in curves:
        base = level + rng.uniform(-0.01, 0.01)
        nodes = []
        for k, days in enumerate([90, 365, 3 * 365, 5 * 365, 10 * 365, 20 * 365, 32 * 365]):
            r = base + 0.002 * k - 0.0003 * k * k * 0.1 + rng.uniform(-0.0005, 0.0005)
            nodes.append((valuation + timedelta(days=days), Fraction(round(r, 6)).limit_denominator(10**6)))
        out.append(CurveSpec(cid, "INR", QuoteType.CONTINUOUS_ZERO_RATE, tuple(nodes)))
    return MarketSnapshot(f"synthetic-{seed}", valuation, tuple(out))
