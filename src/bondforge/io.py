"""Strict parsing of JSON/CSV inputs into domain types. Numbers become exact Fractions.

Pricing inputs are accepted as decimal strings (preferred), ints, or finite JSON floats (taken via their
shortest decimal repr). Unknown fields are errors; NaN/Infinity are rejected.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import date
from fractions import Fraction
from pathlib import Path
from typing import Any

from bondforge.conventions.calendars import Calendar, PaymentConvention
from bondforge.conventions.dates import check_date_range
from bondforge.errors import BondforgeError, UnsupportedConventionError, ValidationError
from bondforge.models import (
    BondSpec,
    CurveSpec,
    InstrumentType,
    MarketSnapshot,
    QuoteType,
    RowFailure,
    validate_spec,
)

SCHEMA_VERSION = 1
_DECIMAL = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _reject_constant(name: str) -> Any:
    raise ValidationError(f"JSON constant {name} is not allowed")


def load_json(path: str | Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except json.JSONDecodeError as e:
        raise ValidationError(f"{path}: invalid JSON: {e}") from e
    except OSError as e:
        raise ValidationError(f"cannot read {path}: {e.strerror or e}") from e


def parse_fraction(v: Any, field: str) -> Fraction:
    if isinstance(v, bool):
        raise ValidationError(f"{field}: boolean is not a number", field=field)
    if isinstance(v, (int, float)):
        v = repr(v) if isinstance(v, float) else str(v)
    if not isinstance(v, str) or not _DECIMAL.match(v.strip()):
        raise ValidationError(f"{field}: expected a decimal number, got {v!r}", field=field)
    try:
        return Fraction(v.strip())
    except (ValueError, ZeroDivisionError):  # pragma: no cover - regex already guards this
        raise ValidationError(f"{field}: invalid number {v!r}", field=field) from None


def parse_date(v: Any, field: str) -> date:
    if not isinstance(v, str) or not _ISO_DATE.match(v):
        raise ValidationError(f"{field}: expected YYYY-MM-DD, got {v!r}", field=field)
    try:
        return check_date_range(date.fromisoformat(v), field)
    except ValueError:
        raise ValidationError(f"{field}: not a real calendar date: {v!r}", field=field) from None


def _int(v: Any, field: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValidationError(f"{field}: expected an integer, got {v!r}", field=field)
    return v


def _str(v: Any, field: str) -> str:
    if not isinstance(v, str) or not v.strip():
        raise ValidationError(f"{field}: expected a non-empty string, got {v!r}", field=field)
    return v


def _bool(v: Any, field: str) -> bool:
    if not isinstance(v, bool):
        raise ValidationError(f"{field}: expected true/false, got {v!r}", field=field)
    return v


def _check_schema(obj: Any, what: str) -> Mapping[str, Any]:
    if not isinstance(obj, dict):
        raise ValidationError(f"{what}: top level must be a JSON object")
    if obj.get("schema_version") != SCHEMA_VERSION:
        raise ValidationError(f"{what}: unsupported schema_version {obj.get('schema_version')!r}")
    return obj


_BOND_REQUIRED = {
    "bond_id",
    "instrument_type",
    "currency",
    "notional",
    "issue_date",
    "accrual_start_date",
    "maturity_date",
    "calendar_id",
    "payment_convention",
    "curve_id",
}
_BOND_COUPON_REQUIRED = {"coupon_rate", "coupon_frequency", "day_count"}
_BOND_OPTIONAL = {
    "end_of_month",
    "first_coupon_date",
    "settlement_lag_business_days",
    "redemption_percent",
    "ex_coupon_days",
    "coupon_rate",
    "coupon_frequency",
    "day_count",
}


def parse_bond(obj: Any) -> BondSpec:
    if not isinstance(obj, dict):
        raise ValidationError("bond entry must be a JSON object")
    bid = obj.get("bond_id") if isinstance(obj.get("bond_id"), str) else None

    def tag(e: BondforgeError) -> BondforgeError:
        if e.bond_id is None:
            e.bond_id = bid
        return e

    try:
        itype_raw = obj.get("instrument_type")
        try:
            itype = InstrumentType(itype_raw)
        except ValueError:
            raise UnsupportedConventionError(
                f"unsupported instrument_type {itype_raw!r}; supported: {[t.value for t in InstrumentType]}",
                field="instrument_type",
            ) from None
        missing = _BOND_REQUIRED - obj.keys()
        if itype is InstrumentType.FIXED_RATE_BULLET:
            missing |= _BOND_COUPON_REQUIRED - obj.keys()
        if missing:
            raise ValidationError(f"missing required fields: {sorted(missing)}")
        unknown = obj.keys() - _BOND_REQUIRED - _BOND_OPTIONAL
        if unknown:
            raise ValidationError(f"unknown fields (not silently ignored): {sorted(unknown)}")
        try:
            pconv = PaymentConvention(obj["payment_convention"])
        except ValueError:
            raise UnsupportedConventionError(
                f"unsupported payment_convention {obj['payment_convention']!r}", field="payment_convention"
            ) from None
        fc = obj.get("first_coupon_date")
        freq = obj.get("coupon_frequency")
        spec = BondSpec(
            bond_id=_str(obj["bond_id"], "bond_id"),
            instrument_type=itype,
            currency=_str(obj["currency"], "currency"),
            notional=parse_fraction(obj["notional"], "notional"),
            coupon_rate=parse_fraction(obj.get("coupon_rate", "0"), "coupon_rate"),
            issue_date=parse_date(obj["issue_date"], "issue_date"),
            accrual_start=parse_date(obj["accrual_start_date"], "accrual_start_date"),
            maturity=parse_date(obj["maturity_date"], "maturity_date"),
            frequency=None if freq is None else _int(freq, "coupon_frequency"),
            day_count=None if "day_count" not in obj else _str(obj["day_count"], "day_count"),
            calendar_id=_str(obj["calendar_id"], "calendar_id"),
            payment_convention=pconv,
            end_of_month=_bool(obj.get("end_of_month", False), "end_of_month"),
            first_coupon_date=None if fc is None else parse_date(fc, "first_coupon_date"),
            settlement_lag=_int(obj.get("settlement_lag_business_days", 1), "settlement_lag_business_days"),
            redemption_percent=parse_fraction(obj.get("redemption_percent", "100"), "redemption_percent"),
            curve_id=_str(obj["curve_id"], "curve_id"),
            ex_coupon_days=_int(obj.get("ex_coupon_days", 0), "ex_coupon_days"),
        )
        return validate_spec(spec)
    except BondforgeError as e:
        raise tag(e) from e


def parse_bonds(obj: Any) -> list[BondSpec | RowFailure]:
    """One entry per input row, in input order. Rows sharing a bond_id are all rejected."""
    top = _check_schema(obj, "bonds")
    rows = top.get("bonds")
    if not isinstance(rows, list):
        raise ValidationError("bonds: 'bonds' must be a list")
    counts: dict[str, int] = {}
    for r in rows:
        if isinstance(r, dict) and isinstance(r.get("bond_id"), str):
            counts[r["bond_id"]] = counts.get(r["bond_id"], 0) + 1
    out: list[BondSpec | RowFailure] = []
    for i, r in enumerate(rows):
        try:
            spec = parse_bond(r)
            if counts.get(spec.bond_id, 0) > 1:
                raise ValidationError(f"duplicate bond_id {spec.bond_id!r}", bond_id=spec.bond_id, field="bond_id")
            out.append(spec)
        except BondforgeError as e:
            bid = r.get("bond_id") if isinstance(r, dict) and isinstance(r.get("bond_id"), str) else None
            out.append(RowFailure(i, bid, e))
    return out


def parse_calendars(obj: Any) -> dict[str, Calendar]:
    top = _check_schema(obj, "calendars")
    out: dict[str, Calendar] = {}
    for c in top.get("calendars", []):
        cid = _str(c.get("calendar_id"), "calendar_id")
        if cid in out:
            raise ValidationError(f"duplicate calendar_id {cid!r}", field="calendar_id")
        weekend = [_int(w, "weekend_days") for w in c.get("weekend_days", [])]
        hols = [parse_date(h, "holidays") for h in c.get("holidays", [])]
        out[cid] = Calendar.make(cid, weekend, hols)
    return out


def parse_market(obj: Any) -> MarketSnapshot:
    top = _check_schema(obj, "market")
    curves: list[CurveSpec] = []
    for c in top.get("curves", []):
        if c.get("curve_day_count", "ACT_365F") != "ACT_365F":
            raise UnsupportedConventionError("only curve_day_count ACT_365F is supported", field="curve_day_count")
        if c.get("interpolation", "LOG_LINEAR_DF") != "LOG_LINEAR_DF":
            raise UnsupportedConventionError("only interpolation LOG_LINEAR_DF is supported", field="interpolation")
        if c.get("extrapolation", "ERROR") != "ERROR":
            raise UnsupportedConventionError("only extrapolation ERROR is supported", field="extrapolation")
        try:
            qt = QuoteType(c.get("quote_type"))
        except ValueError:
            raise UnsupportedConventionError(
                f"unsupported quote_type {c.get('quote_type')!r}", field="quote_type"
            ) from None
        nodes = tuple(
            (parse_date(n.get("date"), "nodes.date"), parse_fraction(n.get("value"), "nodes.value"))
            for n in c.get("nodes", [])
        )
        curves.append(CurveSpec(_str(c.get("curve_id"), "curve_id"), _str(c.get("currency"), "currency"), qt, nodes))
    return MarketSnapshot(
        _str(top.get("snapshot_id"), "snapshot_id"),
        parse_date(top.get("valuation_date"), "valuation_date"),
        tuple(curves),
    )
