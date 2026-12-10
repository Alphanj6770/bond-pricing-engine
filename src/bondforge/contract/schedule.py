"""Contract compilation: periods, exact coupon amounts. Market-independent.

Schedule rule (R1): every reference date comes from ONE grid anchored at maturity,
`grid[k] = add_months(maturity, -k * tenor, eom)`; it is never regenerated from a clamped date.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Literal

from bondforge.conventions.calendars import Calendar
from bondforge.conventions.dates import add_months
from bondforge.conventions.daycount import Ref, year_fraction
from bondforge.errors import UnsupportedConventionError, ValidationError
from bondforge.models import MAX_TERM_MONTHS, BondSpec, validate_spec

PeriodKind = Literal["REGULAR", "SHORT_STUB", "LONG_STUB", "ZERO"]


@dataclass(frozen=True)
class Period:
    accrual_start: date  # unadjusted
    accrual_end: date  # unadjusted
    payment_date: date  # adjusted by calendar / convention
    refs: tuple[Ref, ...]  # ICMA reference intervals; () for other day counts
    factor: Fraction  # exact accrual fraction
    kind: PeriodKind


@dataclass(frozen=True)
class CompiledContract:
    spec: BondSpec
    calendar: Calendar
    periods: tuple[Period, ...]
    coupons: tuple[Fraction, ...]  # N * c * factor, exact, one per period
    redemption: Fraction  # N * redemption% / 100, paid with the final period

    def flow_amount(self, i: int) -> Fraction:
        extra = self.redemption if i == len(self.periods) - 1 else Fraction(0)
        return self.coupons[i] + extra


def _grid_to_start(spec: BondSpec, tenor: int) -> tuple[list[date], int]:
    """Grid dates grid[0..] (descending) and k* (index of the first regular coupon date)."""
    grid: list[date] = []
    k = 0
    while True:
        g = add_months(spec.maturity, -k * tenor, spec.end_of_month)
        grid.append(g)
        if k * tenor > MAX_TERM_MONTHS + 2 * tenor:
            raise ValidationError("term exceeds 100 years", bond_id=spec.bond_id, field="maturity_date")
        if g <= spec.accrual_start and (spec.first_coupon_date is None or g < spec.first_coupon_date):
            break
        k += 1
    if spec.first_coupon_date is not None:
        try:
            kstar = grid.index(spec.first_coupon_date)
        except ValueError:
            raise UnsupportedConventionError(
                f"first_coupon_date {spec.first_coupon_date} is not on the maturity-anchored roll grid",
                bond_id=spec.bond_id,
                field="first_coupon_date",
            ) from None
    else:
        kstar = max(i for i, g in enumerate(grid) if g > spec.accrual_start)
    # ensure grid has two more points behind k* for stub classification
    while len(grid) < kstar + 3:
        grid.append(add_months(spec.maturity, -len(grid) * tenor, spec.end_of_month))
    return grid, kstar


def compile_contract(spec: BondSpec, calendar: Calendar) -> CompiledContract:
    validate_spec(spec)
    if calendar.calendar_id != spec.calendar_id:
        raise ValidationError(
            f"calendar {calendar.calendar_id!r} supplied for bond using {spec.calendar_id!r}",
            bond_id=spec.bond_id,
            field="calendar_id",
        )
    n = spec.notional
    redemption = n * spec.redemption_percent / 100

    if spec.is_zero:
        pay = calendar.adjust(spec.maturity, spec.payment_convention)
        period = Period(spec.accrual_start, spec.maturity, pay, (), Fraction(0), "ZERO")
        _check_payment_order(spec, (period,))
        return CompiledContract(spec, calendar, (period,), (Fraction(0),), redemption)

    assert spec.frequency is not None and spec.day_count is not None
    f = spec.frequency
    tenor = 12 // f
    grid, kstar = _grid_to_start(spec, tenor)
    periods: list[Period] = []

    def make(start: date, end: date, refs: tuple[Ref, ...], kind: PeriodKind) -> Period:
        assert spec.day_count is not None
        use_refs = refs if spec.day_count == "ACT_ACT_ICMA" else ()
        factor = year_fraction(spec.day_count, start, end, refs=use_refs, freq=f)
        pay = calendar.adjust(end, spec.payment_convention)
        return Period(start, end, pay, use_refs, factor, kind)

    # front period [accrual_start, grid[k*])
    first_end, lo1, lo2 = grid[kstar], grid[kstar + 1], grid[kstar + 2]
    s = spec.accrual_start
    if s == lo1:
        periods.append(make(s, first_end, ((lo1, first_end),), "REGULAR"))
    elif lo1 < s:
        periods.append(make(s, first_end, ((lo1, first_end),), "SHORT_STUB"))
    elif lo2 <= s:
        periods.append(make(s, first_end, ((lo2, lo1), (lo1, first_end)), "LONG_STUB"))
    else:
        raise UnsupportedConventionError(
            "front stub longer than two coupon tenors is not supported", bond_id=spec.bond_id, field="first_coupon_date"
        )
    for j in range(kstar - 1, -1, -1):
        periods.append(make(grid[j + 1], grid[j], ((grid[j + 1], grid[j]),), "REGULAR"))

    periods_t = tuple(periods)
    _check_partition(spec, periods_t)
    _check_payment_order(spec, periods_t)
    coupons = tuple(n * spec.coupon_rate * p.factor for p in periods_t)
    return CompiledContract(spec, calendar, periods_t, coupons, redemption)


def _check_partition(spec: BondSpec, periods: tuple[Period, ...]) -> None:
    """I01: periods tile [accrual_start, maturity) with no gaps or overlaps."""
    if periods[0].accrual_start != spec.accrual_start or periods[-1].accrual_end != spec.maturity:
        raise ValidationError("schedule does not span accrual start to maturity", bond_id=spec.bond_id)
    for a, b in zip(periods, periods[1:], strict=False):
        if a.accrual_end != b.accrual_start:
            raise ValidationError("schedule has a gap or overlap", bond_id=spec.bond_id)
    for p in periods:
        if not p.accrual_start < p.accrual_end:
            raise ValidationError("empty accrual period", bond_id=spec.bond_id)


def _check_payment_order(spec: BondSpec, periods: tuple[Period, ...]) -> None:
    prev: date | None = None
    for p in periods:
        if p.payment_date < p.accrual_start:
            raise ValidationError(
                f"adjusted payment {p.payment_date} precedes accrual start {p.accrual_start}",
                bond_id=spec.bond_id,
                field="payment_convention",
            )
        if prev is not None and p.payment_date < prev:
            raise ValidationError("adjusted payment dates are not ordered", bond_id=spec.bond_id)
        prev = p.payment_date
