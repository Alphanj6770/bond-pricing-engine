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


def us_30_360(start: date, end: date, *, refs: Sequence[Ref] = (), freq: int | None = None) -> Fraction:
    """30U/360 (US "bond basis", ISDA 2006 3.4(b) "30/360"): D1 = min(D1, 30); D2 = 30 only if D2 is 31 and D1 (after the
    cap) is 30. It differs from 30E/360 when D1 < 30 and D2 = 31 (30E caps D2 at 30, 30U keeps 31). No end-of-February rule
    (that belongs to the NASD variant, which is a different convention and is not offered)."""
    _check_order(start, end)
    d1 = min(start.day, 30)
    d2 = 30 if (end.day == 31 and d1 == 30) else end.day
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


def _minus_one_year(d: date) -> date:
    """Same day one year earlier; 29 February maps to 28 February, and 28 February after a leap year maps back to 29."""
    try:
        t = d.replace(year=d.year - 1)
    except ValueError:  # 29 Feb -> non-leap year
        t = date(d.year - 1, 2, 28)
    if t.day == 28 and t.month == 2 and _is_leap(t.year):
        t = date(t.year, 2, 29)
    return t


def act_act_afb(start: date, end: date, *, refs: Sequence[Ref] = (), freq: int | None = None) -> Fraction:
    """ACT/ACT AFB (the French "Euro" basis): count whole years backwards from `end` while the date stays >= `start`; the
    remaining days are over 365, or 366 when the remainder spans a 29 February. Exact rational, no floating point."""
    _check_order(start, end)
    if start == end:
        return Fraction(0)
    whole, new_end = 0, end
    while True:
        t = _minus_one_year(new_end)
        if t < start:
            break
        whole += 1
        new_end = t
    den = 365
    probe = new_end.year if _is_leap(new_end.year) else (start.year if _is_leap(start.year) else None)
    if probe is not None:
        feb29 = date(probe, 2, 29)
        if new_end > feb29 and start <= feb29:
            den = 366
    return Fraction(whole) + Fraction(_days(start, new_end), den)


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
    "US_30_360": us_30_360,
    "ACT_ACT_ISDA": act_act_isda,
    "ACT_ACT_ICMA": act_act_icma,
    "ACT_ACT_AFB": act_act_afb,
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
