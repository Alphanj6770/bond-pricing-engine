"""30U/360 and ACT/ACT AFB against QuantLib on every date pair of a deterministic sweep (end-phase E10), plus golden hand
examples. Kept apart from test_quantlib_parity.py so the committed 289-row oracle matrix is untouched."""

import os
import random
from datetime import date, timedelta
from fractions import Fraction as F

import pytest

from bondforge.conventions.daycount import DAY_COUNTS, year_fraction

try:
    import QuantLib as ql
except ImportError:  # pragma: no cover
    ql = None

pytestmark = pytest.mark.oracle


@pytest.fixture(autouse=True)
def _need_ql():
    if ql is None:
        if os.environ.get("ORACLE_REQUIRED") == "1":
            pytest.fail("QuantLib missing but ORACLE_REQUIRED=1")
        pytest.skip("QuantLib not installed")


def qd(d):
    return ql.Date(d.day, d.month, d.year)


def pairs(n=6000):
    rng = random.Random(7)
    base = date(1998, 1, 1)
    edge = [date(y, m, d) for y in (2023, 2024, 2025, 2028, 2100, 2000, 1904) for m, d in
            ((1, 1), (1, 30), (1, 31), (2, 1), (2, 27), (2, 28), (2, 29), (3, 1), (3, 30), (3, 31), (12, 31)) if not (m, d) == (2, 29) or y in (2024, 2028, 2000, 1904)]  # fmt: skip
    out = [(a, b) for a in edge for b in edge if a < b]
    for _ in range(n):
        a = base + timedelta(days=rng.randrange(0, 365 * 40))
        out.append((a, a + timedelta(days=rng.randrange(1, 365 * 12))))
    return out


@pytest.mark.parametrize(
    "name,counter",
    [
        ("US_30_360", lambda: ql.Thirty360(ql.Thirty360.BondBasis)),
        ("ACT_ACT_AFB", lambda: ql.ActualActual(ql.ActualActual.AFB)),
    ],
)
def test_matches_quantlib_on_edge_dates_and_a_random_sweep(name, counter):
    dc = counter()
    bad = []
    for a, b in pairs():
        ours, theirs = float(year_fraction(name, a, b)), dc.yearFraction(qd(a), qd(b))
        if abs(ours - theirs) > 1e-14:
            bad.append((a, b, ours, theirs))
    assert not bad, f"{len(bad)} mismatches, e.g. {bad[:3]}"


def test_registered_and_ambiguous_names_still_rejected():
    assert {"US_30_360", "ACT_ACT_AFB"} <= set(DAY_COUNTS)
    for ambiguous in ("30/360", "ACT/ACT", "THIRTY_360", "ACT_ACT"):
        assert ambiguous not in DAY_COUNTS


@pytest.mark.parametrize(
    "a,b,expected",
    [
        (date(2026, 1, 31), date(2026, 3, 31), F(60, 360)),  # D1=31->30 so D2=31->30: two months
        (date(2026, 1, 29), date(2026, 3, 31), F(62, 360)),  # D1=29 stays, D2=31 is NOT capped under 30U (30E gives 61)
        (date(2026, 2, 28), date(2026, 3, 31), F(33, 360)),  # no end-of-February rule in this convention
        (date(2026, 1, 15), date(2026, 7, 15), F(180, 360)),
    ],
)
def test_us_30_360_golden(a, b, expected):
    assert year_fraction("US_30_360", a, b) == expected


def test_30u_and_30e_differ_exactly_when_d1_below_30_and_d2_is_31():
    a, b = date(2026, 1, 29), date(2026, 3, 31)
    assert year_fraction("US_30_360", a, b) - year_fraction("E30_360", a, b) == F(1, 360)
    a2 = date(2026, 1, 30)
    assert year_fraction("US_30_360", a2, b) == year_fraction("E30_360", a2, b)


@pytest.mark.parametrize(
    "a,b,expected",
    [
        (date(2025, 3, 1), date(2026, 3, 1), F(1)),  # whole year
        (date(2026, 3, 1), date(2026, 9, 1), F(184, 365)),
        (date(2023, 12, 1), date(2024, 12, 1), F(1)),
        (date(2027, 1, 1), date(2027, 1, 1), F(0)),
        (date(2023, 6, 1), date(2025, 6, 1), F(2)),
    ],
)
def test_act_act_afb_golden(a, b, expected):
    assert year_fraction("ACT_ACT_AFB", a, b) == expected


def test_the_new_conventions_price_through_the_whole_engine():
    """A bond using each new day count compiles, prices in every engine and agrees across them."""
    from bondforge.contract.schedule import compile_contract
    from bondforge.contract.settlement import resolve_settlement
    from bondforge.market.curve import compile_market
    from bondforge.pipeline import price_rows
    from conftest import WEEKEND, flat_zero_market, make_spec

    m = compile_market(flat_zero_market())
    for dc in ("US_30_360", "ACT_ACT_AFB"):
        spec = make_spec(
            bond_id=dc,
            day_count=dc,
            frequency=4,
            maturity=date(2031, 3, 31),
            accrual_start=date(2026, 1, 31),
            issue_date=date(2026, 1, 31),
        )
        rb = resolve_settlement(compile_contract(spec, WEEKEND), date(2026, 12, 11))
        s, b, r = (price_rows([rb], m, engine=e)[0] for e in ("scalar", "batch", "reference"))
        assert s["status"] == b["status"] == r["status"] == "OK"
        assert b["dirty_amount"] == pytest.approx(s["dirty_amount"], rel=1e-12)
        assert float(r["dirty_amount"]) == pytest.approx(s["dirty_amount"], rel=1e-12)
