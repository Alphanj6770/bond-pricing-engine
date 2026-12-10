"""Day-count conventions. Each returns an exact `Fraction` computed from integer day counts."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from fractions import Fraction

from bondforge.errors import UnsupportedConventionError, ValidationError

Ref = tuple[date, date]  # a nominal (quasi-)coupon period [u, v)
VALID_FREQUENCIES = (1, 2, 4, 12)


def _days(a: date, b: date) -> int:
    return (b - a).days


def _check_order(start: date, end: date) -> None:
    if end < start:
        raise ValidationError(f"day count: end {end} before start {start}")


def act_360(start: date, end: date, *, refs: Sequence[Ref] = (), freq: int | None = None) -> Fraction:
    _check_order(start, end)
    return Fraction(_days(start, end), 360)


def act_365f(start: date, end: date, *, refs: Sequence[Ref] = (), freq: int | None = None) -> Fraction:
    _check_order(start, end)
    return Fraction(_days(start, end), 365)


def e30_360(start: date, end: date, *, refs: Sequence[Ref] = (), freq: int | None = None) -> Fraction:
    """30E/360 (Eurobond): both day-of-month values capped at 30."""
    _check_order(start, end)
    d1, d2 = min(start.day, 30), min(end.day, 30)
    num = 360 * (end.year - start.year) + 30 * (end.month - start.month) + (d2 - d1)
    return Fraction(num, 360)


def _is_leap(y: int) -> bool:
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)


def act_act_isda(start: date, end: date, *, refs: Sequence[Ref] = (), freq: int | None = None) -> Fraction:
    """Actual days in each calendar year divided by that year's length (365 or 366)."""
    _check_order(start, end)
    total = Fraction(0)
    for year in range(start.year, end.year + 1):
        lo = max(start, date(year, 1, 1))
        hi = min(end, date(year + 1, 1, 1)) if year < 9999 else end
        n = _days(lo, hi)
        if n > 0:
            total += Fraction(n, 366 if _is_leap(year) else 365)
    return total


def validate_refs(refs: Sequence[Ref], start: date, end: date) -> None:
    """Reference periods must be ordered, non-overlapping and cover [start, end) exactly once."""
    prev_end: date | None = None
    covered = 0
    for u, v in refs:
        if not u < v:
            raise ValidationError(f"reference period {u}..{v} is empty or reversed")
        if prev_end is not None and u < prev_end:
            raise ValidationError(f"reference periods overlap or are unordered at {u}")
        prev_end = v
        covered += max(0, _days(max(u, start), min(v, end)))
    if covered != _days(start, end):
        raise ValidationError(f"reference periods cover {covered} of {_days(start, end)} days in {start}..{end}")


def act_act_icma(start: date, end: date, *, refs: Sequence[Ref] = (), freq: int | None = None) -> Fraction:
    """Sum over reference periods of overlap_days / (freq * period_days). Needs `refs` and `freq`."""
    _check_order(start, end)
    if start == end:
        return Fraction(0)
    if freq not in VALID_FREQUENCIES:
        raise ValidationError(f"ACT/ACT ICMA needs coupon frequency in {VALID_FREQUENCIES}, got {freq}")
    validate_refs(refs, start, end)
    total = Fraction(0)
    for u, v in refs:
        overlap = _days(max(u, start), min(v, end))
        if overlap > 0:
            total += Fraction(overlap, freq * _days(u, v))
    return total


DayCountFn = Callable[..., Fraction]

# Registry: adding a convention is one function plus one entry here. No aliases for ambiguous names.
DAY_COUNTS: dict[str, DayCountFn] = {
    "ACT_360": act_360,
    "ACT_365F": act_365f,
    "E30_360": e30_360,
    "ACT_ACT_ISDA": act_act_isda,
    "ACT_ACT_ICMA": act_act_icma,
}


def year_fraction(name: str, start: date, end: date, *, refs: Sequence[Ref] = (), freq: int | None = None) -> Fraction:
    try:
        fn = DAY_COUNTS[name]
    except KeyError:
        raise UnsupportedConventionError(
            f"unsupported day count {name!r}; supported: {sorted(DAY_COUNTS)} "
            "(ambiguous names such as '30/360' or 'ACT/ACT' are not accepted)",
            field="day_count",
        ) from None
    return fn(start, end, refs=refs, freq=freq)
