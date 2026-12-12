"""Month arithmetic on dates. Roll dates are always computed from a fixed anchor, never iteratively."""

from __future__ import annotations

from datetime import date

from bondforge.errors import ValidationError

MIN_DATE = date(1900, 1, 1)
MAX_DATE = date(2200, 12, 31)


def check_date_range(d: date, field: str = "date") -> date:
    if not (MIN_DATE <= d <= MAX_DATE):
        raise ValidationError(f"{field} {d} outside supported range {MIN_DATE}..{MAX_DATE}", field=field)
    return d


_DIM = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def days_in_month(year: int, month: int) -> int:
    """Same values as calendar.monthrange(year, month)[1] (checked exhaustively for years 1..9999 in the tests), without
    its per-call weekday arithmetic: this sits in the innermost loop of schedule generation."""
    if month == 2 and (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)):
        return 29
    return _DIM[month - 1]


def is_month_end(d: date) -> bool:
    return d.day == days_in_month(d.year, d.month)


def add_months(anchor: date, n: int, eom: bool = False) -> date:
    """`anchor` shifted by `n` months, from the anchor itself (so Jan 31 -> Feb 28 -> Mar 31, no drift).

    The day is clamped to the target month's length. With `eom` and a month-end anchor, the result
    is the target month's last day.
    """
    total = anchor.year * 12 + (anchor.month - 1) + n
    year, month0 = divmod(total, 12)
    month = month0 + 1
    if not (1 <= year <= 9999):
        raise ValidationError(f"date out of range after adding {n} months to {anchor}")
    last = days_in_month(year, month)
    if eom and is_month_end(anchor):
        return date(year, month, last)
    return date(year, month, min(anchor.day, last))
