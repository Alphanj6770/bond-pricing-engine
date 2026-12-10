"""Immutable domain types and domain-bound validation. Money/rates are exact `Fraction`s."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
from fractions import Fraction

from bondforge.conventions.calendars import PaymentConvention
from bondforge.conventions.dates import add_months
from bondforge.conventions.daycount import DAY_COUNTS, VALID_FREQUENCIES
from bondforge.errors import BondforgeError, UnsupportedConventionError, ValidationError

# Documented input-domain bounds (FINAL_PLAN section 2). They keep float64 finite and nonzero.
NOTIONAL_RANGE = (Fraction(1, 100), Fraction(10**15))
COUPON_MIN = Fraction(1, 10**8)
REDEMPTION_RANGE = (Fraction(1), Fraction(1000))
MAX_TERM_MONTHS = 1200  # 100 years
MAX_CURVE_YEARS = 101
ZERO_RATE_ABS_MAX = Fraction(1)
DF_RANGE = (Fraction(1, 10**12), Fraction(1000))
MAX_TOTAL_SHIFT = 1.05  # |spread + scenario + key-rate bump|


class InstrumentType(str, Enum):
    FIXED_RATE_BULLET = "FIXED_RATE_BULLET"
    ZERO_COUPON = "ZERO_COUPON"


class QuoteType(str, Enum):
    CONTINUOUS_ZERO_RATE = "CONTINUOUS_ZERO_RATE"
    DISCOUNT_FACTOR = "DISCOUNT_FACTOR"


@dataclass(frozen=True)
class BondSpec:
    bond_id: str
    instrument_type: InstrumentType
    currency: str
    notional: Fraction
    coupon_rate: Fraction
    issue_date: date
    accrual_start: date
    maturity: date
    frequency: int | None  # None only for zero coupon
    day_count: str | None  # None only for zero coupon
    calendar_id: str
    payment_convention: PaymentConvention
    end_of_month: bool
    first_coupon_date: date | None
    settlement_lag: int
    redemption_percent: Fraction
    curve_id: str
    ex_coupon_days: int = 0

    @property
    def is_zero(self) -> bool:
        return self.instrument_type is InstrumentType.ZERO_COUPON

    @property
    def yield_frequency(self) -> int:
        """Compounding frequency m used for periodic yield (1 for zero coupons)."""
        return 1 if self.frequency is None else self.frequency


def validate_spec(s: BondSpec) -> BondSpec:
    """Domain validation of an already-typed spec. Raises typed errors carrying bond_id/field."""

    def bad(msg: str, field: str) -> ValidationError:
        return ValidationError(msg, bond_id=s.bond_id, field=field)

    if not s.bond_id:
        raise ValidationError("bond_id must be non-empty", field="bond_id")
    if s.ex_coupon_days != 0:
        raise UnsupportedConventionError(
            "ex-coupon trading (ex_coupon_days != 0) is not supported", bond_id=s.bond_id, field="ex_coupon_days"
        )
    lo, hi = NOTIONAL_RANGE
    if not (lo <= s.notional <= hi):
        raise bad(f"notional must be in [{float(lo)}, {float(hi):.0e}]", "notional")
    rlo, rhi = REDEMPTION_RANGE
    if not (rlo <= s.redemption_percent <= rhi):
        raise bad(f"redemption_percent must be in [{rlo}, {rhi}]", "redemption_percent")
    if not (s.issue_date <= s.accrual_start < s.maturity):
        raise bad("require issue_date <= accrual_start_date < maturity_date", "accrual_start_date")
    if s.maturity > add_months(s.accrual_start, MAX_TERM_MONTHS):
        raise bad("term from accrual_start_date to maturity_date exceeds 100 years", "maturity_date")
    if s.settlement_lag < 0 or s.settlement_lag > 30:
        raise bad("settlement_lag_business_days must be in 0..30", "settlement_lag_business_days")
    if s.is_zero:
        if s.coupon_rate != 0:
            raise bad("zero-coupon instruments must have coupon_rate 0", "coupon_rate")
        if s.first_coupon_date is not None:
            raise bad("zero-coupon instruments have no first_coupon_date", "first_coupon_date")
        return s
    if s.coupon_rate != 0 and not (COUPON_MIN <= s.coupon_rate < 1):
        raise bad("coupon_rate must be 0 or in [1e-8, 1). Rates are decimals: 0.08 means 8%", "coupon_rate")
    if s.frequency not in VALID_FREQUENCIES:
        raise bad(f"coupon_frequency must be one of {VALID_FREQUENCIES}", "coupon_frequency")
    if s.day_count not in DAY_COUNTS:
        raise UnsupportedConventionError(
            f"unsupported day count {s.day_count!r}; supported: {sorted(DAY_COUNTS)}",
            bond_id=s.bond_id,
            field="day_count",
        )
    if s.first_coupon_date is not None and not (s.accrual_start < s.first_coupon_date <= s.maturity):
        raise bad("first_coupon_date must satisfy accrual_start < first_coupon_date <= maturity", "first_coupon_date")
    return s


@dataclass(frozen=True)
class CurveSpec:
    curve_id: str
    currency: str
    quote_type: QuoteType
    nodes: tuple[tuple[date, Fraction], ...]


@dataclass(frozen=True)
class MarketSnapshot:
    snapshot_id: str
    valuation_date: date
    curves: tuple[CurveSpec, ...]


@dataclass(frozen=True)
class RowFailure:
    """A bond row that failed parsing/validation/compilation; carried through in input order."""

    index: int
    bond_id: str | None
    error: BondforgeError
