"""Business-day calendars as plain data: a weekend set plus a holiday list."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum

from bondforge.conventions.dates import check_date_range
from bondforge.errors import ValidationError

MAX_HOLIDAYS = 100_000
# Bound on the calendar-day search for one business day; makes every loop terminate.
MAX_SEARCH_DAYS = 366


class PaymentConvention(str, Enum):
    UNADJUSTED = "UNADJUSTED"
    FOLLOWING = "FOLLOWING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"
    PRECEDING = "PRECEDING"


@dataclass(frozen=True)
class Calendar:
    calendar_id: str
    weekend_days: frozenset[int]  # Python weekday numbers, Monday = 0
    holidays: frozenset[date]

    def __post_init__(self) -> None:
        if not self.calendar_id:
            raise ValidationError("calendar_id must be non-empty", field="calendar_id")
        if not all(isinstance(w, int) and 0 <= w <= 6 for w in self.weekend_days):
            raise ValidationError(
                f"calendar {self.calendar_id}: weekend_days must be integers 0..6", field="weekend_days"
            )
        if len(self.weekend_days) >= 7:
            raise ValidationError(f"calendar {self.calendar_id} has no working weekday", field="weekend_days")
        if len(self.holidays) > MAX_HOLIDAYS:
            raise ValidationError(f"calendar {self.calendar_id}: more than {MAX_HOLIDAYS} holidays", field="holidays")
        for h in self.holidays:
            check_date_range(h, "holidays")

    @classmethod
    def make(cls, calendar_id: str, weekend_days: object, holidays: object = ()) -> Calendar:
        return cls(calendar_id, frozenset(weekend_days), frozenset(holidays))  # type: ignore[call-overload]

    def is_business_day(self, d: date) -> bool:
        return d.weekday() not in self.weekend_days and d not in self.holidays

    def _step(self, d: date, direction: int) -> date:
        """Nearest business day strictly after (direction=+1) or before (-1) `d`."""
        cur = d
        for _ in range(MAX_SEARCH_DAYS):
            cur += timedelta(days=direction)
            if self.is_business_day(cur):
                return check_date_range(cur)
        raise ValidationError(f"calendar {self.calendar_id}: no business day within {MAX_SEARCH_DAYS} days of {d}")

    def following(self, d: date) -> date:
        return d if self.is_business_day(d) else self._step(d, +1)

    def preceding(self, d: date) -> date:
        return d if self.is_business_day(d) else self._step(d, -1)

    def adjust(self, d: date, rule: PaymentConvention) -> date:
        if rule is PaymentConvention.UNADJUSTED:
            return d
        if rule is PaymentConvention.FOLLOWING:
            return self.following(d)
        if rule is PaymentConvention.PRECEDING:
            return self.preceding(d)
        if rule is PaymentConvention.MODIFIED_FOLLOWING:
            f = self.following(d)
            return f if f.month == d.month else self.preceding(d)
        raise ValidationError(f"unknown payment convention {rule!r}")  # pragma: no cover

    def add_business_days(self, d: date, n: int) -> date:
        """`d` plus `n` business days. For n = 0 the date is rolled FOLLOWING (documented T+0 rule)."""
        if n < 0:
            raise ValidationError("business-day lag must be >= 0", field="settlement_lag_business_days")
        cur = self.following(d)
        for _ in range(n):
            cur = self._step(cur, +1)
        return cur
