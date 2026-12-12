"""JSON schemas and examples stay in step with the parser (end-phase E06). The parser is the authority; the schemas
document it. A tiny validator for the schema subset used here avoids adding a dependency."""

import json
import re
from pathlib import Path

import pytest

from bondforge import io
from bondforge.cli import main
from bondforge.conventions.calendars import PaymentConvention
from bondforge.conventions.daycount import DAY_COUNTS, VALID_FREQUENCIES
from bondforge.errors import BondforgeError
from bondforge.models import InstrumentType, QuoteType

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = {n: json.loads((ROOT / "schemas" / f"{n}.schema.json").read_text()) for n in ("bonds", "calendars", "market")}


def validate(value, schema, path="$"):
    """Returns a list of violations for the subset of JSON Schema used by schemas/*.json."""
    errs: list[str] = []
    if "const" in schema and value != schema["const"]:
        errs.append(f"{path}: expected {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} not in enum")
    if "oneOf" in schema and sum(1 for s in schema["oneOf"] if not validate(value, s, path)) != 1:
        errs.append(f"{path}: oneOf failed")
    t = schema.get("type")
    py = {"string": str, "object": dict, "array": list, "boolean": bool, "null": type(None), "integer": int}
    if t:
        ok = isinstance(value, py[t]) and not (t == "integer" and isinstance(value, bool))
        if not ok:
            return errs + [f"{path}: expected {t}"]
    if isinstance(value, str):
        if "pattern" in schema and not re.match(schema["pattern"], value):
            errs.append(f"{path}: pattern mismatch")
        if len(value) < schema.get("minLength", 0):
            errs.append(f"{path}: too short")
    if isinstance(value, int) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errs.append(f"{path}: below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            errs.append(f"{path}: above maximum")
    if isinstance(value, dict):
        for k in schema.get("required", []):
            if k not in value:
                errs.append(f"{path}: missing {k}")
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            errs += [f"{path}: unknown field {k}" for k in value if k not in props]
        for k, sub in props.items():
            if k in value:
                errs += validate(value[k], sub, f"{path}.{k}")
        if "if" in schema and not validate(value, schema["if"], path):
            errs += validate(value, schema.get("then", {}), path)
    if isinstance(value, list) and "items" in schema:
        for i, x in enumerate(value):
            errs += validate(x, schema["items"], f"{path}[{i}]")
    return errs


def test_schema_field_sets_equal_the_parser_field_sets():
    item = SCHEMAS["bonds"]["properties"]["bonds"]["items"]
    assert set(item["properties"]) == io._BOND_REQUIRED | io._BOND_OPTIONAL
    assert set(item["required"]) == io._BOND_REQUIRED
    assert set(item["then"]["required"]) == io._BOND_COUPON_REQUIRED
    assert set(item["properties"]["day_count"]["enum"]) == set(DAY_COUNTS)
    assert item["properties"]["coupon_frequency"]["enum"] == list(VALID_FREQUENCIES)
    assert set(item["properties"]["payment_convention"]["enum"]) == {p.value for p in PaymentConvention}
    assert set(item["properties"]["instrument_type"]["enum"]) == {t.value for t in InstrumentType}
    curve = SCHEMAS["market"]["properties"]["curves"]["items"]
    assert (
        set(curve["properties"]) == io._CURVE_FIELDS | io._CURVE_OPTIONAL and set(curve["required"]) == io._CURVE_FIELDS
    )
    assert set(curve["properties"]["quote_type"]["enum"]) == {q.value for q in QuoteType}
    assert set(SCHEMAS["market"]["properties"]) == {"schema_version", "snapshot_id", "valuation_date", "curves"}
    assert set(SCHEMAS["bonds"]["properties"]) == {"schema_version", "bonds"}


@pytest.mark.parametrize("name", ["zero_coupon", "irregular_coupon"])
def test_valid_examples_pass_schema_and_parser_and_price(name, tmp_path):
    d = ROOT / "examples" / "valid" / name
    for kind in ("bonds", "calendars", "market"):
        assert validate(json.loads((d / f"{kind}.json").read_text()), SCHEMAS[kind]) == [], kind
    rows = io.parse_bonds(io.load_json(d / "bonds.json"))
    assert not any(hasattr(r, "error") for r in rows)
    out = tmp_path / "run"
    assert main(["evaluate-all", "--bonds", str(d / "bonds.json"), "--calendars", str(d / "calendars.json"),
                 "--market", str(d / "market.json"), "--out", str(out), "--strict"]) == 0  # fmt: skip


def test_invalid_examples_are_rejected_by_the_parser_with_the_documented_error():
    d = ROOT / "examples" / "invalid"
    expected = json.loads((d / "expected.json").read_text())
    doc = json.loads((d / "bonds.json").read_text())
    rows = io.parse_bonds(doc)
    assert len(rows) == len(expected)
    for row, (bid, want) in zip(rows, expected.items(), strict=True):
        assert row.bond_id == bid and row.error.error_type == want["error_type"], bid
        schema_errs = validate(
            next(b for b in doc["bonds"] if b["bond_id"] == bid), SCHEMAS["bonds"]["properties"]["bonds"]["items"]
        )
        assert bool(schema_errs) == want["detectable_by_json_schema"], (bid, schema_errs)


def test_calendars_and_market_schema_reject_structural_defects():
    cal = {"schema_version": 1, "calendars": [{"calendar_id": "X", "weekend_days": [7], "holidays": ["2026-1-1"]}]}
    assert len(validate(cal, SCHEMAS["calendars"])) == 2
    with pytest.raises(BondforgeError):
        io.parse_calendars(cal)
    mk = json.loads((ROOT / "examples" / "valid" / "irregular_coupon" / "market.json").read_text())
    mk["curves"][0]["interpolation"] = "CUBIC_SPLINE"
    assert validate(mk, SCHEMAS["market"])
    with pytest.raises(BondforgeError):
        io.parse_market(mk)
    mk["curves"][0]["interpolation"] = "LOG_LINEAR_DF"
    mk["unexpected"] = 1
    assert validate(mk, SCHEMAS["market"])
    with pytest.raises(BondforgeError):
        io.parse_market(mk)
