"""days_in_month replaced calendar.monthrange in the schedule hot path (end-phase E16): it must be identical everywhere."""

import calendar

from bondforge.conventions.dates import days_in_month


def test_days_in_month_equals_the_standard_library_for_every_month_of_years_1_to_9999():
    bad = [
        (y, m) for y in range(1, 10_000) for m in range(1, 13) if days_in_month(y, m) != calendar.monthrange(y, m)[1]
    ]
    assert bad == []


def test_century_leap_rules():
    assert [days_in_month(y, 2) for y in (1900, 2000, 2100, 2024, 2023)] == [28, 29, 28, 29, 28]
