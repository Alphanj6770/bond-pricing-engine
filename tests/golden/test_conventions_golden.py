"""Hand-derived golden values. Expected numbers are worked out on paper, not produced by the code."""

from datetime import date
from fractions import Fraction as F

import pytest

from bondforge.conventions.calendars import Calendar, PaymentConvention
from bondforge.conventions.dates import add_months
from bondforge.conventions.daycount import year_fraction
from bondforge.errors import UnsupportedConventionError, ValidationError

D = date


def test_g6_act360_act365f_90_days():
    s, e = D(2026, 1, 1), D(2026, 4, 1)  # 31+28+31 = 90 days
    assert year_fraction("ACT_360", s, e) == F(1, 4)
    assert year_fraction("ACT_365F", s, e) == F(90, 365)


def test_g5_e30_360():
    # D1=28, D2=min(31,30)=30; 30*6 + (30-28) = 182
    assert year_fraction("E30_360", D(2026, 2, 28), D(2026, 8, 31)) == F(182, 360)
    # the 30th to the 31st is a genuine zero-day period
    assert year_fraction("E30_360", D(2026, 4, 30), D(2026, 5, 31)) == F(30, 360)
    assert year_fraction("E30_360", D(2026, 3, 30), D(2026, 3, 31)) == 0


def test_g4_act_act_isda_leap_boundary():
    # 17 days in 2027 (Dec 15 -> Jan 1) over 365, 74 days in 2028 (31+29+14) over 366
    assert year_fraction("ACT_ACT_ISDA", D(2027, 12, 15), D(2028, 3, 15)) == F(17, 365) + F(74, 366)


def test_act_act_isda_whole_years_and_same_year():
    assert year_fraction("ACT_ACT_ISDA", D(2027, 1, 1), D(2029, 1, 1)) == 2
    assert year_fraction("ACT_ACT_ISDA", D(2028, 1, 1), D(2028, 7, 1)) == F(182, 366)


def test_icma_regular_period_is_exactly_one_over_f():
    for f, (u, v) in {
        2: (D(2026, 6, 15), D(2026, 12, 15)),
        1: (D(2026, 1, 1), D(2027, 1, 1)),
        4: (D(2026, 2, 28), D(2026, 5, 28)),
        12: (D(2026, 2, 28), D(2026, 3, 31)),
    }.items():
        assert year_fraction("ACT_ACT_ICMA", u, v, refs=((u, v),), freq=f) == F(1, f)


def test_g3_icma_long_stub_72_over_91():
    refs = ((D(2025, 12, 15), D(2026, 6, 15)), (D(2026, 6, 15), D(2026, 12, 15)))
    got = year_fraction("ACT_ACT_ICMA", D(2026, 3, 1), D(2026, 12, 15), refs=refs, freq=2)
    assert got == F(106, 2 * 182) + F(1, 2) == F(72, 91)
    assert 1000 * F(8, 100) * got == F(5760, 91)


def test_icma_accrued_clips_to_settlement():
    refs = ((D(2026, 6, 15), D(2026, 12, 15)),)
    got = year_fraction("ACT_ACT_ICMA", D(2026, 6, 15), D(2026, 9, 15), refs=refs, freq=2)
    assert got == F(92, 2 * 183)


def test_icma_rejects_bad_references():
    s, e = D(2026, 3, 1), D(2026, 12, 15)
    gap = ((D(2025, 12, 15), D(2026, 6, 15)),)  # does not reach the end
    overlap = ((D(2025, 12, 15), D(2026, 8, 1)), (D(2026, 6, 15), D(2026, 12, 15)))
    with pytest.raises(ValidationError):
        year_fraction("ACT_ACT_ICMA", s, e, refs=gap, freq=2)
    with pytest.raises(ValidationError):
        year_fraction("ACT_ACT_ICMA", s, e, refs=overlap, freq=2)
    with pytest.raises(ValidationError):
        year_fraction("ACT_ACT_ICMA", s, e, refs=gap)  # no frequency


def test_equal_dates_zero_and_reversed_rejected():
    d = D(2026, 5, 5)
    for name in ("ACT_360", "ACT_365F", "E30_360", "ACT_ACT_ISDA", "ACT_ACT_ICMA"):
        assert year_fraction(name, d, d, refs=((d, D(2026, 11, 5)),), freq=2) == 0
        with pytest.raises(ValidationError):
            year_fraction(name, D(2026, 6, 1), d, freq=2)


@pytest.mark.parametrize("name", ["30/360", "ACT/ACT", "act_365f", "ACT_ACT", ""])
def test_ambiguous_or_unknown_day_counts_rejected(name):
    with pytest.raises(UnsupportedConventionError):
        year_fraction(name, D(2026, 1, 1), D(2026, 2, 1))


def test_g7_eom_roll_has_no_drift():
    anchor = D(2027, 1, 31)
    assert [add_months(anchor, k, eom=True) for k in (1, 2, 3)] == [D(2027, 2, 28), D(2027, 3, 31), D(2027, 4, 30)]
    # without EOM the day is still clamped from the anchor, not from the previous month
    assert add_months(anchor, 1) == D(2027, 2, 28)
    assert add_months(anchor, 2) == D(2027, 3, 31)
    # Jan 30 is not a month-end: EOM flag has no effect, Feb clamps, March returns to the 30th
    a30 = D(2027, 1, 30)
    assert [add_months(a30, k, eom=True) for k in (1, 2)] == [D(2027, 2, 28), D(2027, 3, 30)]
    assert add_months(D(2028, 1, 31), 1, eom=True) == D(2028, 2, 29)  # leap year
    assert add_months(D(2027, 4, 30), -2, eom=True) == D(2027, 2, 28)
    assert add_months(D(2027, 4, 30), -1, eom=True) == D(2027, 3, 31)


WEEKEND = Calendar.make("WEEKEND_ONLY", [5, 6])


def test_g8_modified_following_rolls_back_over_month_end():
    sat = D(2030, 8, 31)
    assert sat.weekday() == 5
    assert WEEKEND.adjust(sat, PaymentConvention.FOLLOWING) == D(2030, 9, 2)
    assert WEEKEND.adjust(sat, PaymentConvention.MODIFIED_FOLLOWING) == D(2030, 8, 30)
    assert WEEKEND.adjust(sat, PaymentConvention.PRECEDING) == D(2030, 8, 30)
    assert WEEKEND.adjust(sat, PaymentConvention.UNADJUSTED) == sat
    # mid-month Saturday: modified following behaves as following
    assert WEEKEND.adjust(D(2030, 8, 10), PaymentConvention.MODIFIED_FOLLOWING) == D(2030, 8, 12)


def test_holidays_and_t_plus_n():
    cal = Calendar.make("X", [5, 6], [D(2026, 12, 25), D(2026, 12, 28)])  # Fri + Mon
    assert cal.adjust(D(2026, 12, 25), PaymentConvention.FOLLOWING) == D(2026, 12, 29)
    assert cal.adjust(D(2026, 12, 28), PaymentConvention.PRECEDING) == D(2026, 12, 24)
    # T+2 from Wed 23 Dec: Thu 24, then (Fri 25 / Mon 28 holidays) Tue 29
    assert cal.add_business_days(D(2026, 12, 23), 2) == D(2026, 12, 29)
    # T+0 on a weekend rolls following
    assert cal.add_business_days(D(2026, 12, 26), 0) == D(2026, 12, 29)
    assert cal.add_business_days(D(2026, 12, 10), 1) == D(2026, 12, 11)


def test_calendar_validation_and_bounded_search():
    with pytest.raises(ValidationError):
        Calendar.make("ALL_OFF", range(7))
    with pytest.raises(ValidationError):
        Calendar.make("BAD", [7])
    # a year-and-a-bit of consecutive holidays exhausts the bounded search instead of hanging
    start = D(2026, 1, 1)
    from datetime import timedelta

    blocked = Calendar.make("BLOCK", [], [start + timedelta(days=i) for i in range(500)])
    with pytest.raises(ValidationError):
        blocked.following(start)
    with pytest.raises(ValidationError):
        WEEKEND.add_business_days(D(2026, 1, 1), -1)
