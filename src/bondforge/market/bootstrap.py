"""Curve construction from market instruments (a SEPARATE layer: pricing semantics are unchanged).

The output is an ordinary discount curve (`DISCOUNT_FACTOR` nodes, log-linear interpolation, no extrapolation) that the
existing engine consumes. Nothing here is inferred from units or labels: every instrument states its quote type and the
conventions that define its cash flows.

Supported instruments (all settle on the valuation date; dates are used as given, unadjusted):
    DEPOSIT      simple interest r over [valuation, end]:       DF(end) = 1 / (1 + r * yf(day_count))
    DISCOUNT     the discount factor itself (e.g. T-bill price / 100):  DF(end) = value
    ZERO_RATE    DF(end) = exp(-r t) (CONTINUOUS) or (1 + r)^-t (ANNUAL), t = ACT/365F years
    PAR_COUPON   a fixed-coupon instrument priced at par:       sum_i c yf_i DF(t_i) + DF(T) = 1,  coupons every 12/f months
                 back from `end` to the valuation date, accrual by the stated day count, redemption 1 at `end`

Solving is sequential in maturity. Direct quotes give a node at once; a par-coupon instrument needs DF(T) with the earlier
nodes fixed and log-linear interpolation in between, which is one monotone equation in log DF(T), solved by a bracketed
Brent search. Negative rates are allowed (DF may exceed 1); DF must stay positive and within the engine's range.

Identifiability is checked, not assumed: two instruments with the same maturity are refused (they would over-determine
one node and silently pick one), maturities must be after the valuation date, and a par-coupon equation with no root
inside the supported DF range is a typed `SolverError`. Each instrument is repriced from the finished curve and the
residual is reported. In-sample repricing is a consistency check of the solver, NOT independent validation of the curve
as a forecast of any market price.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction
from typing import Literal

from scipy.optimize import brentq

from bondforge.conventions.dates import add_months, check_date_range
from bondforge.conventions.daycount import DAY_COUNTS, VALID_FREQUENCIES, year_fraction
from bondforge.errors import SolverError, ValidationError
from bondforge.models import DF_RANGE, MAX_CURVE_YEARS, CurveSpec, QuoteType

Purpose = Literal["RISK_FREE_DISCOUNT", "CREDIT_ADJUSTED_DISCOUNT"]
LOG_DF_MIN, LOG_DF_MAX = math.log(float(DF_RANGE[0])), math.log(float(DF_RANGE[1]))
RESIDUAL_TOL = 1e-12


@dataclass(frozen=True)
class Deposit:
    end: date
    rate: float
    day_count: str = "ACT_360"

    kind = "DEPOSIT"


@dataclass(frozen=True)
class DiscountQuote:
    end: date
    value: float

    kind = "DISCOUNT"


@dataclass(frozen=True)
class ZeroRate:
    end: date
    rate: float
    compounding: Literal["CONTINUOUS", "ANNUAL"] = "CONTINUOUS"

    kind = "ZERO_RATE"


@dataclass(frozen=True)
class ParCoupon:
    end: date
    rate: float
    frequency: int
    day_count: str

    kind = "PAR_COUPON"


Instrument = Deposit | DiscountQuote | ZeroRate | ParCoupon


@dataclass(frozen=True)
class Residual:
    kind: str
    end: date
    quote: float
    target: float
    repriced: float
    error: float  # repriced - target, in the instrument's own pricing units (a DF, or a par PV of 1)


@dataclass(frozen=True)
class BootstrappedCurve:
    curve_id: str
    currency: str
    valuation_date: date
    as_of: str
    source: str
    purpose: Purpose
    nodes: tuple[tuple[date, float], ...]  # (date, discount factor), strictly increasing, all after valuation
    residuals: tuple[Residual, ...]
    solver_evaluations: int
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def max_abs_residual(self) -> float:
        return max((abs(r.error) for r in self.residuals), default=0.0)

    def to_curve_spec(self) -> CurveSpec:
        return CurveSpec(
            self.curve_id,
            self.currency,
            QuoteType.DISCOUNT_FACTOR,
            tuple((d, Fraction(df)) for d, df in self.nodes),
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "curve_id": self.curve_id,
            "currency": self.currency,
            "valuation_date": self.valuation_date.isoformat(),
            "as_of": self.as_of,
            "source": self.source,
            "purpose": self.purpose,
            "rate_units": "decimal (0.07 = 7%)",
            "interpolation": "LOG_LINEAR_DF",
            "extrapolation": "ERROR",
            "nodes": [{"date": d.isoformat(), "discount_factor": df} for d, df in self.nodes],
            "max_abs_repricing_residual": self.max_abs_residual,
            "solver_evaluations": self.solver_evaluations,
            "residuals": [
                {
                    "instrument": r.kind,
                    "end": r.end.isoformat(),
                    "quote": r.quote,
                    "target": r.target,
                    "repriced": r.repriced,
                    "error": r.error,
                }
                for r in self.residuals
            ],
            "warnings": list(self.warnings),
            "reading": "in-sample repricing checks the solver; it does not validate the curve against any market price",
        }

    def market_document(self, snapshot_id: str) -> dict[str, object]:
        """A `market.json`-compatible document (schema_version 1) holding this one curve."""
        return {
            "schema_version": 1,
            "snapshot_id": snapshot_id,
            "valuation_date": self.valuation_date.isoformat(),
            "curves": [
                {
                    "curve_id": self.curve_id,
                    "currency": self.currency,
                    "quote_type": "DISCOUNT_FACTOR",
                    "curve_day_count": "ACT_365F",
                    "interpolation": "LOG_LINEAR_DF",
                    "extrapolation": "ERROR",
                    "nodes": [{"date": d.isoformat(), "value": repr(df)} for d, df in self.nodes],
                }
            ],
        }


def _t(valuation: date, d: date) -> float:
    return (d - valuation).days / 365


def _validate(valuation: date, instruments: list[Instrument]) -> list[Instrument]:
    check_date_range(valuation, "valuation_date")
    if not instruments:
        raise ValidationError("no instruments to bootstrap from", field="instruments")
    for ins in instruments:
        check_date_range(ins.end, "end")
        if ins.end <= valuation:
            raise ValidationError(
                f"{ins.kind} maturity {ins.end} must be after the valuation date {valuation}", field="end"
            )
        if (ins.end - valuation).days / 365 > MAX_CURVE_YEARS:
            raise ValidationError(f"{ins.kind} maturity {ins.end} is beyond {MAX_CURVE_YEARS} years", field="end")
        quote = ins.value if isinstance(ins, DiscountQuote) else ins.rate
        if isinstance(quote, bool) or not isinstance(quote, (int, float)) or not math.isfinite(quote):
            raise ValidationError(f"{ins.kind} quote must be a finite number, got {quote!r}", field="quote")
        if isinstance(ins, Deposit) and ins.day_count not in DAY_COUNTS:
            raise ValidationError(f"unsupported deposit day count {ins.day_count!r}", field="day_count")
        if isinstance(ins, ParCoupon):
            if ins.frequency not in VALID_FREQUENCIES:
                raise ValidationError(f"par-coupon frequency must be one of {VALID_FREQUENCIES}", field="frequency")
            if ins.day_count not in DAY_COUNTS or ins.day_count == "ACT_ACT_ICMA":
                raise ValidationError(
                    "par-coupon day count must be one of ACT_360, ACT_365F, E30_360, ACT_ACT_ISDA", field="day_count"
                )
            if ins.rate < 0:
                raise ValidationError(
                    "par-coupon rate must be >= 0 (the coupon cash flows must be non-negative)", field="rate"
                )
        if isinstance(ins, DiscountQuote) and not ins.value > 0:
            raise ValidationError("discount factor must be positive", field="value")
        if isinstance(ins, ZeroRate) and ins.compounding not in ("CONTINUOUS", "ANNUAL"):
            raise ValidationError("zero-rate compounding must be CONTINUOUS or ANNUAL", field="compounding")
    ordered = sorted(instruments, key=lambda i: i.end)
    for a, b in zip(ordered, ordered[1:], strict=False):
        if a.end == b.end:
            raise ValidationError(
                f"two instruments mature on {a.end} ({a.kind}, {b.kind}): one node cannot be determined by both; "
                "keep one (conflicting or duplicate quotes are refused, never averaged)",
                field="end",
            )
    return ordered


class _Nodes:
    """Mutable (days, log DF) node list with log-linear interpolation, anchored at DF = 1 on the valuation date."""

    def __init__(self) -> None:
        self.days: list[int] = [0]
        self.logs: list[float] = [0.0]

    def interp(self, n: int, extra: tuple[int, float] | None = None) -> float:
        days, logs = self.days, self.logs
        if extra is not None:
            days, logs = [*days, extra[0]], [*logs, extra[1]]
        if n <= 0:
            return 0.0
        lo, hi = 0, len(days) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if days[mid] <= n:
                lo = mid
            else:
                hi = mid
        if days[hi] == n:
            return logs[hi]
        w = (n - days[lo]) / (days[hi] - days[lo])
        return (1 - w) * logs[lo] + w * logs[hi]


def _coupon_dates(valuation: date, end: date, frequency: int) -> list[date]:
    """Coupon/accrual boundary dates, anchored at `end` and stepping back 12/f months until the valuation date (a short
    first period is allowed). Returned ascending, ending at `end`."""
    tenor = 12 // frequency
    out: list[date] = []
    k = 0
    while True:
        d = add_months(end, -k * tenor)
        if d <= valuation:
            break
        out.append(d)
        k += 1
        if k > 12 * MAX_CURVE_YEARS:
            raise ValidationError("par-coupon schedule is too long", field="end")
    return sorted(out)


def _par_pv(valuation: date, ins: ParCoupon, df_at: Callable[[date], float]) -> float:
    dates = _coupon_dates(valuation, ins.end, ins.frequency)
    prev = valuation
    pv = 0.0
    for d in dates:
        yf = float(year_fraction(ins.day_count, prev, d))
        pv += ins.rate * yf * df_at(d)
        prev = d
    return pv + df_at(ins.end)


def bootstrap(
    valuation_date: date,
    instruments: list[Instrument],
    *,
    curve_id: str,
    currency: str,
    as_of: str,
    source: str,
    purpose: Purpose = "RISK_FREE_DISCOUNT",
) -> BootstrappedCurve:
    if not curve_id or not currency or not as_of or not source:
        raise ValidationError("curve_id, currency, as_of and source are required provenance fields", field="provenance")
    if purpose not in ("RISK_FREE_DISCOUNT", "CREDIT_ADJUSTED_DISCOUNT"):
        raise ValidationError(f"unknown curve purpose {purpose!r}", field="purpose")
    ordered = _validate(valuation_date, list(instruments))
    nodes = _Nodes()
    evaluations = 0
    warnings: list[str] = []
    for ins in ordered:
        n = (ins.end - valuation_date).days
        if isinstance(ins, Deposit):
            yf = float(year_fraction(ins.day_count, valuation_date, ins.end))
            denom = 1.0 + ins.rate * yf
            if not denom > 0:
                raise SolverError(f"deposit rate {ins.rate} gives a non-positive discount factor", field="rate")
            x = -math.log(denom)
        elif isinstance(ins, DiscountQuote):
            x = math.log(ins.value)
        elif isinstance(ins, ZeroRate):
            t = n / 365
            if ins.compounding == "CONTINUOUS":
                x = -ins.rate * t
            else:
                if not ins.rate > -1:
                    raise SolverError("annually compounded zero rate must be > -100%", field="rate")
                x = -t * math.log1p(ins.rate)
        else:
            lo_x, hi_x = LOG_DF_MIN, LOG_DF_MAX

            def f(x: float, ins: ParCoupon = ins, n: int = n) -> float:
                nonlocal evaluations
                evaluations += 1
                return (
                    _par_pv(
                        valuation_date,
                        ins,
                        lambda d: math.exp(nodes.interp((d - valuation_date).days, (n, x))),
                    )
                    - 1.0
                )

            if f(lo_x) > 0 or f(hi_x) < 0:
                raise SolverError(
                    f"no discount factor in [{DF_RANGE[0]}, {DF_RANGE[1]}] makes the {ins.end} par instrument price at par "
                    "(the earlier nodes and this coupon leave no solution)",
                    field="rate",
                )
            x = float(brentq(f, lo_x, hi_x, xtol=1e-15, rtol=4 * 2.220446049250313e-16, maxiter=500))
        if not (LOG_DF_MIN < x < LOG_DF_MAX):
            raise SolverError(f"{ins.kind} quote for {ins.end} implies a discount factor outside the supported range")
        if nodes.logs and x > nodes.logs[-1] + math.log(1.5):
            warnings.append(
                f"{ins.end}: discount factor rises by more than 50% over the previous node; check the quote"
            )
        nodes.days.append(n)
        nodes.logs.append(x)

    def df_at(d: date) -> float:
        return math.exp(nodes.interp((d - valuation_date).days))

    residuals = []
    for ins in ordered:
        if isinstance(ins, ParCoupon):
            repriced, target, quote = _par_pv(valuation_date, ins, df_at), 1.0, ins.rate
        else:
            repriced = df_at(ins.end)
            if isinstance(ins, Deposit):
                target = 1.0 / (1.0 + ins.rate * float(year_fraction(ins.day_count, valuation_date, ins.end)))
                quote = ins.rate
            elif isinstance(ins, DiscountQuote):
                target, quote = ins.value, ins.value
            else:
                t = (ins.end - valuation_date).days / 365
                target = math.exp(-ins.rate * t) if ins.compounding == "CONTINUOUS" else (1 + ins.rate) ** -t
                quote = ins.rate
        err = repriced - target
        if abs(err) > RESIDUAL_TOL:
            raise SolverError(f"{ins.kind} {ins.end} does not reprice (residual {err:.2e}); the solve failed")
        residuals.append(Residual(ins.kind, ins.end, float(quote), target, repriced, err))
    out_nodes = tuple(
        (date.fromordinal(valuation_date.toordinal() + d), math.exp(x))
        for d, x in zip(nodes.days[1:], nodes.logs[1:], strict=True)
    )
    return BootstrappedCurve(
        curve_id,
        currency,
        valuation_date,
        as_of,
        source,
        purpose,
        out_nodes,
        tuple(residuals),
        evaluations,
        tuple(warnings),
    )


_COMMON = {"type", "end_date"}
_FIELDS: dict[str, tuple[set[str], set[str]]] = {  # type -> (required, optional)
    "DEPOSIT": ({"rate"}, {"day_count"}),
    "DISCOUNT": ({"value"}, set()),
    "ZERO_RATE": ({"rate"}, {"compounding"}),
    "PAR_COUPON": ({"rate", "frequency", "day_count"}, set()),
}
_TOP = {"schema_version", "valuation_date", "curve_id", "currency", "as_of", "source", "purpose", "instruments"}


def parse_bootstrap_input(obj: object) -> tuple[date, list[Instrument], dict[str, str]]:
    """Strict parser for the bootstrap quotes file (unknown fields refused, numbers read as exact decimals then floated)."""
    from bondforge.io import parse_date, parse_fraction

    if not isinstance(obj, dict):
        raise ValidationError("bootstrap quotes: top level must be a JSON object")
    if obj.get("schema_version") != 1 or isinstance(obj.get("schema_version"), bool):
        raise ValidationError(f"bootstrap quotes: unsupported schema_version {obj.get('schema_version')!r}")
    unknown = obj.keys() - _TOP
    if unknown:
        raise ValidationError(f"bootstrap quotes: unknown top-level fields {sorted(unknown)}")
    meta = {}
    for k in ("curve_id", "currency", "as_of", "source"):
        v = obj.get(k)
        if not isinstance(v, str) or not v:
            raise ValidationError(f"bootstrap quotes: {k} is required and must be a non-empty string", field=k)
        meta[k] = v
    meta["purpose"] = str(obj.get("purpose", "RISK_FREE_DISCOUNT"))
    rows = obj.get("instruments")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValidationError("bootstrap quotes: 'instruments' must be a list of objects", field="instruments")
    out: list[Instrument] = []
    for i, r in enumerate(rows):
        kind = r.get("type")
        if kind not in _FIELDS:
            raise ValidationError(
                f"instruments[{i}]: type must be one of {sorted(_FIELDS)}, got {kind!r}", field="type"
            )
        req, opt = _FIELDS[kind]
        missing = (_COMMON | req) - r.keys()
        extra = r.keys() - _COMMON - req - opt
        if missing or extra:
            raise ValidationError(f"instruments[{i}] ({kind}): missing {sorted(missing)}, unknown {sorted(extra)}")
        end = parse_date(r["end_date"], "end_date")
        num = {k: float(parse_fraction(r[k], k)) for k in ("rate", "value") if k in r}
        if kind == "DEPOSIT":
            out.append(Deposit(end, num["rate"], r.get("day_count", "ACT_360")))
        elif kind == "DISCOUNT":
            out.append(DiscountQuote(end, num["value"]))
        elif kind == "ZERO_RATE":
            out.append(ZeroRate(end, num["rate"], r.get("compounding", "CONTINUOUS")))
        else:
            f = r["frequency"]
            if isinstance(f, bool) or not isinstance(f, int):
                raise ValidationError(f"instruments[{i}]: frequency must be an integer", field="frequency")
            out.append(ParCoupon(end, num["rate"], f, r["day_count"]))
    return parse_date(obj.get("valuation_date"), "valuation_date"), out, meta
