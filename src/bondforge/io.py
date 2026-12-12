"""Strict parsing of JSON/CSV inputs into domain types. Numbers become exact Fractions.

Pricing inputs are accepted as decimal strings (preferred), ints, or JSON number literals. JSON literals are read
with their exact lexeme (as `Decimal`), so `0.1234567890123456789012345` is NOT rounded through float64; only a Python
`float` handed to `parse_fraction` directly goes through its shortest repr. Unknown fields are errors; NaN/Infinity are
rejected.

Resource limits (engineering limits, not financial standards): a numeric token is checked for length, significant
digits and exponent BEFORE any exact conversion, so a hostile `1e999999999` never reaches `Fraction`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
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
MAX_INPUT_BYTES = 64 * 1024 * 1024  # same cap as the HTTP API upload limit
MAX_TOKEN_CHARS = 512  # longest accepted numeric token
MAX_MANTISSA_DIGITS = 128
MAX_EXPONENT = 256
MAX_INT_CHARS = 128  # JSON integer literals
_DECIMAL = re.compile(r"^([+-]?)(\d+\.?\d*|\.\d+)(?:[eE]([+-]?\d+))?$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _reject_constant(name: str) -> Any:
    raise ValidationError(f"JSON constant {name} is not allowed")


def _parse_float_lexeme(token: str) -> Decimal:
    """JSON number literal -> exact Decimal (no float64 rounding). Bounded before conversion."""
    if len(token) > MAX_TOKEN_CHARS:
        raise ValidationError(f"numeric literal of {len(token)} characters exceeds the {MAX_TOKEN_CHARS} limit")
    return Decimal(token)  # Decimal construction is O(len) and never expands the exponent


def _parse_int_literal(token: str) -> int:
    if len(token) > MAX_INT_CHARS:
        raise ValidationError(f"integer literal of {len(token)} characters exceeds the {MAX_INT_CHARS} limit")
    return int(token)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValidationError(f"duplicate JSON key {k!r}")
        out[k] = v
    return out


def loads_strict(raw: bytes | str) -> Any:
    """Strict JSON decoding shared by the CLI and the API: no NaN/Infinity, no duplicate keys, bounded numbers,
    exact number lexemes, typed errors for every malformed input."""
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ValidationError(f"input is not valid UTF-8: {e.reason}") from e
    try:
        return json.loads(
            raw,
            parse_constant=_reject_constant,
            parse_float=_parse_float_lexeme,
            parse_int=_parse_int_literal,
            object_pairs_hook=_reject_duplicate_keys,
        )
    except json.JSONDecodeError as e:
        raise ValidationError(f"invalid JSON: {e}") from e
    except RecursionError:
        raise ValidationError("JSON is nested too deeply") from None


def load_json(path: str | Path) -> Any:
    try:
        p = Path(path)
        if p.stat().st_size > MAX_INPUT_BYTES:
            raise ValidationError(f"{path}: file too large ({p.stat().st_size} bytes > {MAX_INPUT_BYTES})")
        raw = p.read_bytes()
    except OSError as e:
        raise ValidationError(f"cannot read {path}: {e.strerror or e}") from e
    try:
        return loads_strict(raw)
    except ValidationError as e:
        raise ValidationError(f"{path}: {e.message}") from e


def parse_fraction(v: Any, field: str) -> Fraction:
    if isinstance(v, bool):
        raise ValidationError(f"{field}: boolean is not a number", field=field)
    if isinstance(v, float):
        v = repr(v)
    elif isinstance(v, (int, Decimal)):
        if isinstance(v, int) and len(str(abs(v))) > MAX_INT_CHARS:  # only reachable for ints built outside JSON
            raise ValidationError(f"{field}: integer has too many digits", field=field)
        v = str(v)
    if not isinstance(v, str):
        raise ValidationError(f"{field}: expected a decimal number, got {type(v).__name__}", field=field)
    token = v.strip()
    if len(token) > MAX_TOKEN_CHARS:
        raise ValidationError(f"{field}: numeric token longer than {MAX_TOKEN_CHARS} characters", field=field)
    m = _DECIMAL.match(token)
    if not m:
        raise ValidationError(f"{field}: expected a decimal number, got {token[:40]!r}", field=field)
    mantissa = m.group(2).replace(".", "").lstrip("0")
    if len(mantissa) > MAX_MANTISSA_DIGITS:
        raise ValidationError(f"{field}: more than {MAX_MANTISSA_DIGITS} significant digits", field=field)
    if m.group(3) is not None and len(m.group(3).lstrip("+-").lstrip("0")) > 4:
        raise ValidationError(f"{field}: exponent out of range", field=field)  # cheap guard before int()
    if m.group(3) is not None and abs(int(m.group(3))) > MAX_EXPONENT:
        raise ValidationError(f"{field}: exponent magnitude exceeds {MAX_EXPONENT}", field=field)
    try:
        return Fraction(token)
    except (ValueError, ZeroDivisionError):  # pragma: no cover - regex already guards this
        raise ValidationError(f"{field}: invalid number {token[:40]!r}", field=field) from None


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


def _check_schema(obj: Any, what: str, allowed: set[str]) -> Mapping[str, Any]:
    if not isinstance(obj, dict):
        raise ValidationError(f"{what}: top level must be a JSON object")
    sv = obj.get("schema_version")
    if isinstance(sv, bool) or sv != SCHEMA_VERSION:
        raise ValidationError(f"{what}: unsupported schema_version {sv!r}")
    unknown = obj.keys() - allowed - {"schema_version"}
    if unknown:
        raise ValidationError(f"{what}: unknown top-level fields (not silently ignored): {sorted(unknown)}")
    return obj


def _entries(top: Mapping[str, Any], key: str, what: str) -> list[dict[str, Any]]:
    """A required list of JSON objects; anything else is a typed error rather than an AttributeError."""
    rows = top.get(key)
    if not isinstance(rows, list):
        raise ValidationError(f"{what}: '{key}' must be a list")
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            raise ValidationError(f"{what}: {key}[{i}] must be a JSON object, got {type(r).__name__}")
    return rows


def _fields(obj: dict[str, Any], what: str, required: set[str], optional: set[str] = frozenset()) -> None:  # type: ignore[assignment]
    missing = required - obj.keys()
    if missing:
        raise ValidationError(f"{what}: missing required fields {sorted(missing)}")
    unknown = obj.keys() - required - optional
    if unknown:
        raise ValidationError(f"{what}: unknown fields (not silently ignored): {sorted(unknown)}")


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
    top = _check_schema(obj, "bonds", {"bonds"})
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
    top = _check_schema(obj, "calendars", {"calendars"})
    out: dict[str, Calendar] = {}
    for c in _entries(top, "calendars", "calendars"):
        _fields(c, "calendar", {"calendar_id"}, {"weekend_days", "holidays"})
        cid = _str(c["calendar_id"], "calendar_id")
        if cid in out:
            raise ValidationError(f"duplicate calendar_id {cid!r}", field="calendar_id")
        weekend_raw, hol_raw = c.get("weekend_days", []), c.get("holidays", [])
        if not isinstance(weekend_raw, list) or not isinstance(hol_raw, list):
            raise ValidationError(f"calendar {cid}: weekend_days and holidays must be lists", field="calendar_id")
        weekend = [_int(w, "weekend_days") for w in weekend_raw]
        hols = [parse_date(h, "holidays") for h in hol_raw]
        out[cid] = Calendar.make(cid, weekend, hols)
    return out


_CURVE_FIELDS = {"curve_id", "currency", "quote_type", "nodes"}
_CURVE_OPTIONAL = {"curve_day_count", "interpolation", "extrapolation"}


def parse_market(obj: Any) -> MarketSnapshot:
    top = _check_schema(obj, "market", {"snapshot_id", "valuation_date", "curves"})
    curves: list[CurveSpec] = []
    seen: set[str] = set()
    for c in _entries(top, "curves", "market"):
        _fields(c, "curve", _CURVE_FIELDS, _CURVE_OPTIONAL)
        if c.get("curve_day_count", "ACT_365F") != "ACT_365F":
            raise UnsupportedConventionError("only curve_day_count ACT_365F is supported", field="curve_day_count")
        if c.get("interpolation", "LOG_LINEAR_DF") != "LOG_LINEAR_DF":
            raise UnsupportedConventionError("only interpolation LOG_LINEAR_DF is supported", field="interpolation")
        if c.get("extrapolation", "ERROR") != "ERROR":
            raise UnsupportedConventionError("only extrapolation ERROR is supported", field="extrapolation")
        try:
            qt = QuoteType(c["quote_type"])
        except ValueError:
            raise UnsupportedConventionError(
                f"unsupported quote_type {c['quote_type']!r}", field="quote_type"
            ) from None
        cid = _str(c["curve_id"], "curve_id")
        if cid in seen:
            raise ValidationError(f"duplicate curve_id {cid!r}", field="curve_id")
        seen.add(cid)
        nodes_out = []
        for n in _entries(c, "nodes", f"curve {cid}"):
            _fields(n, f"curve {cid} node", {"date", "value"})
            nodes_out.append((parse_date(n["date"], "nodes.date"), parse_fraction(n["value"], "nodes.value")))
        curves.append(CurveSpec(cid, _str(c["currency"], "currency"), qt, tuple(nodes_out)))
    return MarketSnapshot(
        _str(top.get("snapshot_id"), "snapshot_id"),
        parse_date(top.get("valuation_date"), "valuation_date"),
        tuple(curves),
    )
