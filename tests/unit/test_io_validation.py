import json
from fractions import Fraction as F

import pytest

from bondforge.errors import UnsupportedConventionError, ValidationError
from bondforge.io import load_json, parse_bond, parse_bonds, parse_calendars, parse_fraction, parse_market
from bondforge.models import RowFailure


def bond(**kw):
    d = {
        "bond_id": "B",
        "instrument_type": "FIXED_RATE_BULLET",
        "currency": "INR",
        "notional": "1000",
        "coupon_rate": "0.08",
        "issue_date": "2026-01-01",
        "accrual_start_date": "2026-01-01",
        "maturity_date": "2029-01-01",
        "coupon_frequency": 2,
        "day_count": "ACT_ACT_ICMA",
        "calendar_id": "W",
        "payment_convention": "FOLLOWING",
        "curve_id": "C",
    }
    d.update(kw)
    return d


def test_valid_bond_defaults_are_documented_values():
    b = parse_bond(bond())
    assert b.settlement_lag == 1 and b.redemption_percent == 100 and not b.end_of_month and b.first_coupon_date is None
    assert b.coupon_rate == F(2, 25)  # exact: "0.08" is parsed as a rational, never a float


@pytest.mark.parametrize(
    "value,ok",
    [
        ("0.00000001", True),
        ("0.000000009", False),
        ("0", True),
        ("1", False),
        ("8", False),
        ("0.99999999", True),
        ("-0.01", False),
    ],
)
def test_coupon_rate_bounds(value, ok):
    if ok:
        parse_bond(bond(coupon_rate=value))
    else:
        with pytest.raises(ValidationError):
            parse_bond(bond(coupon_rate=value))


@pytest.mark.parametrize(
    "field,value,ok",
    [
        ("redemption_percent", "1", True),
        ("redemption_percent", "0.99", False),
        ("redemption_percent", "1000", True),
        ("redemption_percent", "1000.01", False),
        ("notional", "0.01", True),
        ("notional", "0.009", False),
        ("notional", "1000000000000000", True),
        ("notional", "1000000000000001", False),
        ("redemption_percent", "1e-404", False),
    ],
)
def test_amount_bounds(field, value, ok):
    if ok:
        parse_bond(bond(**{field: value}))
    else:
        with pytest.raises(ValidationError):
            parse_bond(bond(**{field: value}))


def test_error_carries_bond_id_and_field():
    with pytest.raises(ValidationError) as ei:
        parse_bond(bond(coupon_rate="8"))
    assert ei.value.bond_id == "B" and ei.value.field == "coupon_rate" and "0.08" in ei.value.message


@pytest.mark.parametrize(
    "kw",
    [
        {"day_count": "30/360"},
        {"day_count": "ACT/ACT"},
        {"instrument_type": "FLOATING_RATE_NOTE"},
        {"instrument_type": "CALLABLE"},
        {"payment_convention": "NEAREST"},
        {"ex_coupon_days": 7},
    ],
)
def test_unsupported_conventions_fail_explicitly(kw):
    with pytest.raises(UnsupportedConventionError):
        parse_bond(bond(**kw))


@pytest.mark.parametrize(
    "kw",
    [
        {"coupon_frequency": 0},
        {"coupon_frequency": 3},
        {"coupon_frequency": True},
        {"issue_date": "2026-1-1"},
        {"issue_date": "20260101"},
        {"issue_date": "2026-02-30"},
        {"issue_date": "1800-01-01"},
        {"maturity_date": "2025-01-01"},
        {"maturity_date": "2130-01-02"},
        {"notional": "abc"},
        {"notional": True},
        {"notional": None},
        {"notional": "1/3"},
        {"notional": "NaN"},
        {"notional": float("inf")},
        {"settlement_lag_business_days": -1},
        {"currency": ""},
        {"end_of_month": "yes"},
        {"surprise_field": 1},
        {"curve_id": None},
        {"first_coupon_date": "2025-01-01"},
    ],
)
def test_malformed_values_rejected(kw):
    with pytest.raises(ValidationError):
        parse_bond(bond(**kw))


def test_missing_fields_and_zero_coupon_rules():
    d = bond()
    del d["day_count"]
    with pytest.raises(ValidationError, match="missing"):
        parse_bond(d)
    z = bond(instrument_type="ZERO_COUPON")
    for k in ("coupon_rate", "coupon_frequency", "day_count"):
        del z[k]
    assert parse_bond(z).is_zero
    with pytest.raises(ValidationError):
        parse_bond({**z, "coupon_rate": "0.05"})


def test_float_json_numbers_use_shortest_repr():
    assert parse_fraction(0.08, "x") == F(2, 25)
    assert parse_fraction(5, "x") == 5
    assert parse_fraction(" 1e-3 ", "x") == F(1, 1000)


def test_duplicate_ids_and_per_row_failures_preserve_order():
    rows = parse_bonds(
        {
            "schema_version": 1,
            "bonds": [bond(bond_id="A"), bond(bond_id="D"), {"bond_id": "BAD"}, bond(bond_id="D"), bond(bond_id="E")],
        }
    )
    assert [type(r).__name__ for r in rows] == ["BondSpec", "RowFailure", "RowFailure", "RowFailure", "BondSpec"]
    assert isinstance(rows[1], RowFailure) and "duplicate" in rows[1].error.message
    assert rows[2].bond_id == "BAD"


def test_schema_version_and_json_constants(tmp_path):
    with pytest.raises(ValidationError):
        parse_bonds({"schema_version": 2, "bonds": []})
    with pytest.raises(ValidationError):
        parse_bonds([])
    p = tmp_path / "x.json"
    p.write_text('{"schema_version": 1, "bonds": [{"notional": NaN}]}')
    with pytest.raises(ValidationError, match="NaN"):
        load_json(p)
    p.write_text("{not json")
    with pytest.raises(ValidationError):
        load_json(p)
    assert parse_bonds({"schema_version": 1, "bonds": []}) == []  # empty portfolio is valid


def test_calendar_and_market_parsing_errors():
    assert "W" in parse_calendars(
        {"schema_version": 1, "calendars": [{"calendar_id": "W", "weekend_days": [5, 6], "holidays": ["2026-12-25"]}]}
    )
    with pytest.raises(ValidationError):
        parse_calendars(
            {"schema_version": 1, "calendars": [{"calendar_id": "W", "weekend_days": [0, 1, 2, 3, 4, 5, 6]}]}
        )
    with pytest.raises(ValidationError):
        parse_calendars(
            {
                "schema_version": 1,
                "calendars": [{"calendar_id": "W", "weekend_days": []}, {"calendar_id": "W", "weekend_days": []}],
            }
        )
    base = {
        "schema_version": 1,
        "snapshot_id": "s",
        "valuation_date": "2026-12-10",
        "curves": [
            {
                "curve_id": "C",
                "currency": "INR",
                "quote_type": "CONTINUOUS_ZERO_RATE",
                "nodes": [{"date": "2027-12-10", "value": "0.07"}],
            }
        ],
    }
    assert parse_market(base).curves[0].nodes[0][1] == F(7, 100)
    for k, v in [
        ("interpolation", "LINEAR_ZERO"),
        ("extrapolation", "FLAT"),
        ("curve_day_count", "ACT_360"),
        ("quote_type", "PAR_YIELD"),
    ]:
        bad = json.loads(json.dumps(base))
        bad["curves"][0][k] = v
        with pytest.raises(UnsupportedConventionError):
            parse_market(bad)
