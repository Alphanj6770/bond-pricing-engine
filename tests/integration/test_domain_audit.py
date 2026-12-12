"""End-phase E04: domain boundaries across engines. Mixed portfolios, date limits, settlement boundaries,
error consistency between the scalar, batch and Decimal engines, negative rates, combined extremes."""

import json
import math
from datetime import date, timedelta
from decimal import Decimal

import pytest
from test_hardening import CALS, cli_args, market_doc, sheet, world, zero_sheet

from bondforge.cli import main
from bondforge.errors import ValidationError
from bondforge.io import parse_bonds, parse_calendars, parse_market
from bondforge.pipeline import price_rows

ENGINES = ("scalar", "batch", "reference")


def priced(rows, m, engine):
    return {r["bond_id"]: r for r in price_rows(rows, m, engine=engine)}


# ---- supported date range: typed, field-specific errors, never a traceback ---------------------------------------


@pytest.mark.parametrize("bad", ["0001-01-01", "1899-12-31", "2201-01-01", "9999-12-31"])
def test_every_date_input_is_range_checked_with_a_typed_error(bad):
    for field in ("issue_date", "accrual_start_date", "maturity_date"):
        kw = {"issue_date": "2026-06-01", "accrual_start_date": "2026-06-01", "maturity_date": "2028-06-01", field: bad}
        rows = parse_bonds({"schema_version": 1, "bonds": [sheet("B", **kw)]})
        assert rows[0].error.error_type == "ValidationError", field  # a RowFailure, not an exception
    with pytest.raises(ValidationError):
        parse_market(market_doc(valuation=bad))
    doc = market_doc()
    doc["curves"][0]["nodes"][0]["date"] = bad
    with pytest.raises(ValidationError):
        parse_market(doc)
    cals = {"schema_version": 1, "calendars": [{"calendar_id": "X", "weekend_days": [5, 6], "holidays": [bad]}]}
    with pytest.raises(ValidationError):
        parse_calendars(cals)


@pytest.mark.parametrize("bad", ["0001-01-01", "9999-12-31", "2026-02-30"])
def test_cli_settlement_date_outside_domain_exits_2_with_a_typed_error(tmp_path, bad, capsys):
    args = cli_args(tmp_path, [sheet("B")])
    assert main(["price", *args, "--settlement-date", bad, "--output", str(tmp_path / "o.json")]) == 2
    assert "ValidationError" in capsys.readouterr().err


def test_boundary_dates_at_the_supported_limits_work():
    rows, m = world(
        [sheet("B", issue_date="1900-01-01", accrual_start_date="1900-01-01", maturity_date="2200-12-31")],
        market_doc(valuation="2026-12-10"),
    )
    # a 301-year term is outside the 100-year term cap: typed row failure, not an exception
    assert rows[0].error.error_type == "ValidationError"
    rows, m = world([sheet("B", issue_date="2100-12-31", accrual_start_date="2100-12-31", maturity_date="2200-12-31")])
    assert rows[0].error.error_type in ("SettlementError", "ValidationError")


def test_long_consecutive_holiday_run_is_a_row_failure_that_does_not_touch_neighbours():
    start = date(2026, 12, 11)
    cals = {
        "schema_version": 1,
        "calendars": [
            {"calendar_id": "WEEKEND_ONLY", "weekend_days": [5, 6]},
            {
                "calendar_id": "CLOSED",
                "weekend_days": [5, 6],
                "holidays": [(start + timedelta(i)).isoformat() for i in range(800)],
            },
        ],
    }
    rows = parse_bonds({"schema_version": 1, "bonds": [sheet("A"), sheet("DEAD", calendar_id="CLOSED"), sheet("C")]})
    from bondforge.market.curve import compile_market
    from bondforge.pipeline import compile_rows, resolve_rows

    m = compile_market(parse_market(market_doc()))
    resolved = resolve_rows(compile_rows(rows, parse_calendars(cals)), m)
    out = price_rows(resolved, m, engine="batch")
    assert [r["bond_id"] for r in out] == ["A", "DEAD", "C"]
    assert out[1]["status"] == "ERROR" and out[0]["status"] == out[2]["status"] == "OK"
    assert out[0]["dirty_amount"] == out[2]["dirty_amount"]


# ---- invalid rows never change successful neighbours, in any engine ---------------------------------------------


@pytest.mark.parametrize("engine", ENGINES)
def test_neighbours_are_identical_with_and_without_bad_rows(engine):
    good = [sheet("G1"), zero_sheet("G2"), sheet("G3", coupon_frequency=4, day_count="ACT_360")]
    bad = [
        sheet("BAD-CURVE", curve_id="NOPE"),
        sheet("BAD-CCY", currency="USD"),
        sheet("BAD-DATE", maturity_date="2026-06-01"),
        sheet("BAD-DC", day_count="BOGUS"),
    ]
    rows_g, m = world(good)
    alone = priced(rows_g, m, engine)
    mixed_sheets = [bad[0], good[0], bad[1], good[1], bad[2], good[2], bad[3]]
    rows_m, m2 = world(mixed_sheets)
    out = price_rows(rows_m, m2, engine=engine)
    assert [r["bond_id"] for r in out] == [s["bond_id"] for s in mixed_sheets]  # input order preserved
    for r in out:
        if r["bond_id"].startswith("BAD"):
            assert r["status"] == "ERROR" and r["error_type"]
        else:
            ref = alone[r["bond_id"]]
            for k in ("dirty_amount", "clean_amount", "accrued_amount", "clean_price_per_100"):
                assert r[k] == ref[k], (engine, r["bond_id"], k)


def test_error_types_agree_across_engines():
    sheets = [
        sheet("OK"),
        sheet("NOCURVE", curve_id="NOPE"),
        sheet("CCY", currency="USD"),
        sheet("MATURED", issue_date="2026-01-01", accrual_start_date="2026-01-01", maturity_date="2026-12-11"),
        sheet("DUPDC", day_count="BOGUS"),
    ]
    rows, m = world(sheets)
    by_engine = {e: {k: (v["status"], v.get("error_type")) for k, v in priced(rows, m, e).items()} for e in ENGINES}
    assert by_engine["scalar"] == by_engine["batch"] == by_engine["reference"]
    assert by_engine["scalar"]["NOCURVE"][0] == "ERROR" and by_engine["scalar"]["MATURED"][0] == "MATURED"


def test_empty_portfolio_prices_to_an_empty_list_in_every_engine():
    rows, m = world([])
    for e in ENGINES:
        assert price_rows(rows, m, engine=e) == []


# ---- explicit settlement on the boundaries -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "settle",
    ["2026-12-10", "2026-12-11", "2026-12-14", "2027-06-01", "2027-06-02", "2028-12-01", "2029-05-31"],
)
def test_explicit_settlement_boundaries_agree_across_engines(settle):
    """valuation date, next business day, accrual/coupon dates, one day around them, the day before maturity."""
    from bondforge.market.curve import compile_market
    from bondforge.pipeline import compile_rows, resolve_rows

    specs = parse_bonds({"schema_version": 1, "bonds": [sheet("B", issue_date="2026-06-01"), zero_sheet("Z")]})
    m = compile_market(parse_market(market_doc()))
    rows = resolve_rows(compile_rows(specs, parse_calendars(CALS)), m, date.fromisoformat(settle))
    s, b, r = (priced(rows, m, e) for e in ENGINES)
    for bid in ("B", "Z"):
        assert s[bid]["status"] == b[bid]["status"] == r[bid]["status"], (settle, bid)
        if s[bid]["status"] == "OK":
            d = Decimal(r[bid]["dirty_amount"])
            for other in (s, b):
                assert math.isclose(other[bid]["dirty_amount"], float(d), rel_tol=1e-12), (settle, bid)
            assert math.isclose(
                s[bid]["dirty_amount"], s[bid]["clean_amount"] + s[bid]["accrued_amount"], rel_tol=1e-12
            )


def test_settlement_on_or_after_maturity_is_matured_in_every_engine():
    from bondforge.market.curve import compile_market
    from bondforge.pipeline import compile_rows, resolve_rows

    specs = parse_bonds({"schema_version": 1, "bonds": [sheet("B")]})
    m = compile_market(parse_market(market_doc()))
    for settle in ("2029-06-01", "2029-06-04", "2035-01-01"):
        rows = resolve_rows(compile_rows(specs, parse_calendars(CALS)), m, date.fromisoformat(settle))
        for e in ENGINES:
            assert priced(rows, m, e)["B"]["status"] == "MATURED", (settle, e)


def test_settlement_before_valuation_is_a_dataset_level_error(tmp_path, capsys):
    args = cli_args(tmp_path, [sheet("B")])
    assert main(["price", *args, "--settlement-date", "2026-12-09", "--output", str(tmp_path / "o.json")]) == 2
    assert "SettlementError" in capsys.readouterr().err


# ---- combined extremes (notional x coupon x redemption x rate x shift) ------------------------------------------


@pytest.mark.parametrize("rate", ["-1", "-0.05", "0", "0.07", "1"])
@pytest.mark.parametrize("notional", ["0.01", "1000000000000000"])
@pytest.mark.parametrize("coupon,redemption", [("0.00000001", "1"), ("0.99", "1000"), ("0.5", "100")])
@pytest.mark.parametrize("shift_bp", [-10000, 0, 10000])
def test_combined_extremes_are_finite_and_consistent(rate, notional, coupon, redemption, shift_bp):
    mk = market_doc((("C", rate),))
    mk["curves"][0]["nodes"][0]["date"] = "2046-12-10"
    rows, m = world(
        [sheet("B", notional=notional, coupon_rate=coupon, redemption_percent=redemption, maturity_date="2036-06-01")],
        mk,
    )
    p = price_rows(rows, m, engine="batch", shift_bp=shift_bp)[0]
    s = price_rows(rows, m, engine="scalar", shift_bp=shift_bp)[0]
    assert p["status"] == s["status"] == "OK"
    for k in ("dirty_amount", "clean_amount", "accrued_amount", "clean_price_per_100", "dirty_price_per_100"):
        assert math.isfinite(p[k]) and math.isfinite(s[k]), k
    assert p["dirty_amount"] > 0  # positive cash flows with positive DFs
    assert math.isclose(p["dirty_amount"], s["dirty_amount"], rel_tol=1e-11)
    json.dumps(p, allow_nan=False)


def test_negative_rates_give_increasing_discount_factors_and_are_accepted():
    mk = market_doc((("C", "-0.02"),))
    rows, m = world([zero_sheet("Z")], mk)
    p = price_rows(rows, m, engine="scalar")[0]
    assert p["status"] == "OK" and p["dirty_price_per_100"] > 100  # discounting at a negative rate lifts the price


def test_negative_clean_price_is_reported_not_clamped():
    """Accrued above the PV of the remaining flows gives a negative clean price per the documented convention."""
    mk = market_doc((("C", "1"),))
    mk["curves"][0]["nodes"][0]["date"] = "2126-12-01"
    rows, m = world(
        [
            sheet(
                "B",
                coupon_rate="0.99",
                redemption_percent="1",
                coupon_frequency=1,
                day_count="ACT_365F",
                maturity_date="2126-06-01",
            )
        ],
        mk,
    )
    for engine in ("batch", "scalar", "reference"):
        p = price_rows(rows, m, engine=engine, shift_bp=10000)[0]
        assert p["status"] == "OK" and float(p["clean_amount"]) < 0 < float(p["dirty_amount"]), engine
