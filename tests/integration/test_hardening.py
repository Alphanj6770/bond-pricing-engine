"""Regression tests for the hardening review (C1-C5): fail-closed verification, YTM bracket at the advertised
upper bound, bounded exact-number parsing and strict schemas, curve identity, and required checks that cannot
silently become NOT_RUN."""

import json
import math
from datetime import date
from fractions import Fraction as F

import pytest

from bondforge.analytics.yield_risk import MAX_YIELD, price_from_yield, solve_ytm
from bondforge.cli import main
from bondforge.errors import CurveDomainError, SolverError, ValidationError
from bondforge.io import parse_bonds, parse_calendars, parse_fraction, parse_market
from bondforge.market.curve import compile_market
from bondforge.pipeline import compile_rows, resolve_rows
from bondforge.pricing.batch import compile_portfolio, price_batch
from bondforge.pricing.reference import price_reference
from bondforge.pricing.scalar import price_scalar
from bondforge.verify import overall_outcome, run_verification, summarize

CALS = {"schema_version": 1, "calendars": [{"calendar_id": "WEEKEND_ONLY", "weekend_days": [5, 6]}]}


def sheet(bid, **kw):
    d = {
        "bond_id": bid,
        "instrument_type": "FIXED_RATE_BULLET",
        "currency": "INR",
        "notional": "1000",
        "coupon_rate": "0.08",
        "issue_date": "2026-06-01",
        "accrual_start_date": "2026-06-01",
        "maturity_date": "2029-06-01",
        "coupon_frequency": 2,
        "day_count": "ACT_ACT_ICMA",
        "calendar_id": "WEEKEND_ONLY",
        "payment_convention": "UNADJUSTED",
        "curve_id": "C",
    }
    d.update(kw)
    return d


def zero_sheet(bid, **kw):
    d = sheet(bid, instrument_type="ZERO_COUPON", maturity_date="2028-06-01")
    for k in ("coupon_rate", "coupon_frequency", "day_count"):
        d.pop(k)
    d.update(kw)
    return d


def market_doc(curves=(("C", "0.07"),), valuation="2026-12-10", currency="INR"):
    return {
        "schema_version": 1,
        "snapshot_id": "s",
        "valuation_date": valuation,
        "curves": [
            {
                "curve_id": c,
                "currency": currency,
                "quote_type": "CONTINUOUS_ZERO_RATE",
                "nodes": [{"date": "2040-12-10", "value": r}],
            }
            for c, r in curves
        ],
    }


def world(sheets, market=None):
    rows = parse_bonds({"schema_version": 1, "bonds": sheets})
    m = compile_market(parse_market(market or market_doc()))
    return resolve_rows(compile_rows(rows, parse_calendars(CALS)), m), m


def cli_args(tmp_path, sheets, market=None):
    (tmp_path / "b.json").write_text(json.dumps({"schema_version": 1, "bonds": sheets}))
    (tmp_path / "c.json").write_text(json.dumps(CALS))
    (tmp_path / "m.json").write_text(json.dumps(market or market_doc()))
    return [
        "--bonds",
        str(tmp_path / "b.json"),
        "--calendars",
        str(tmp_path / "c.json"),
        "--market",
        str(tmp_path / "m.json"),
    ]


# ---- C1: verification must fail closed when nothing was verified ----------------------------------------------------


@pytest.mark.parametrize(
    "sheets",
    [
        [],  # empty portfolio
        [sheet("BAD", notional="-5")],  # all invalid
        [sheet("OLD", issue_date="2020-01-01", accrual_start_date="2020-01-01", maturity_date="2021-01-01")],  # matured
    ],
    ids=["empty", "all-invalid", "all-matured"],
)
def test_c1_nothing_verified_is_incomplete_and_exits_nonzero(tmp_path, sheets):
    rows, m = world(sheets)
    checks = run_verification(rows, m, {})
    assert overall_outcome(checks) == "INCOMPLETE"
    assert summarize(checks)[0] == 0
    assert main(["verify", *cli_args(tmp_path, sheets)]) == 1


def test_c1_valid_zero_only_and_coupon_only_portfolios_pass(tmp_path):
    for sheets in ([zero_sheet("Z1"), zero_sheet("Z2", maturity_date="2030-06-01")], [sheet("K1"), sheet("K2")]):
        rows, m = world(sheets)
        checks = run_verification(rows, m, {})
        assert overall_outcome(checks) == "PASS", [c for c in checks if c.status != "PASS"]
        assert main(["verify", *cli_args(tmp_path, sheets)]) == 0


def test_c1_a_failed_check_is_fail_outcome():
    rows, m = world([sheet("GOOD"), sheet("NOCURVE", curve_id="MISSING")])
    assert overall_outcome(run_verification(rows, m, {})) == "FAIL"


def test_c1_strict_and_expected_rejections(tmp_path):
    sheets = [sheet("GOOD"), sheet("BAD", notional="-5")]
    args = cli_args(tmp_path, sheets)
    assert main(["verify", *args]) == 0  # default: rejected rows are reported, not judged
    assert main(["verify", *args, "--strict"]) == 1  # strict: any rejection fails
    assert main(["verify", *args, "--expect-rejected", "BAD"]) == 0  # exactly the expected rejection
    assert main(["verify", *args, "--expect-rejected", "BAD,OTHER"]) == 1  # an expected rejection did not happen
    assert main(["verify", *args, "--expect-rejected", "GOOD"]) == 1  # wrong row rejected


def test_c1_demo_expected_rejections_are_accounted_for_explicitly():
    rows, m = world([sheet("GOOD"), sheet("BAD", notional="-5")])
    checks = run_verification(rows, m, {}, expected_rejected={"BAD"})
    rej = next(c for c in checks if c.check_id == "ROWS")
    assert rej.status == "PASS"
    assert overall_outcome(checks) == "PASS"
    checks = run_verification(rows, m, {}, expected_rejected=set())
    assert next(c for c in checks if c.check_id == "ROWS").status == "FAIL"


# ---- C2: YTM bracket reaches the advertised upper boundary -----------------------------------------------------------


@pytest.mark.parametrize("y", [8191.0, 8192.0, 9000.0, 10000.0])
def test_c2_roots_up_to_max_yield_are_found(y):
    target = 100 / (1 + y)  # one-year annual zero
    got = solve_ytm([(1.0, 100.0)], target, 1)
    assert got == pytest.approx(y, rel=1e-9)
    assert abs(price_from_yield([(1.0, 100.0)], got, 1) / target - 1) < 1e-12


def test_c2_above_max_yield_is_a_typed_error():
    assert MAX_YIELD == 1e4
    with pytest.raises(SolverError):
        solve_ytm([(1.0, 100.0)], 100 / (1 + 10001.0), 1)


@pytest.mark.parametrize("m", [1, 2, 4, 12])
@pytest.mark.parametrize("y", [-0.9 * 1, 0.0, 0.05, 9000.0])
def test_c2_round_trip_for_each_frequency(m, y):
    flows = [(0.5 * k, 1.0 if k < 6 else 101.0) for k in range(1, 7)]
    target = price_from_yield(flows, y, m)
    got = solve_ytm(flows, target, m)
    assert abs(price_from_yield(flows, got, m) / target - 1) < 1e-11


@pytest.mark.parametrize("bad", [(1.0, -5.0), (0.0, 5.0), (-1.0, 5.0), (1.0, float("nan")), (1.0, float("inf"))])
def test_c2_public_helper_rejects_malformed_flows_instead_of_dropping_them(bad):
    with pytest.raises(ValidationError):
        solve_ytm([(1.0, 100.0), bad], 90.0, 1)


def test_c2_zero_amounts_are_ignored_explicitly_not_errors():
    assert solve_ytm([(0.5, 0.0), (1.0, 100.0)], 95.0, 1) == pytest.approx(100 / 95 - 1)


@pytest.mark.parametrize("m", [0, -1, 3, 1.5, True])
def test_c2_invalid_frequency_rejected(m):
    with pytest.raises(ValidationError):
        solve_ytm([(1.0, 100.0)], 90.0, m)


# ---- C3: bounded numeric parsing and strict schemas ------------------------------------------------------------------


@pytest.mark.parametrize(
    "token",
    [
        "1e400",
        "1e-400",
        "1" + "0" * 200,
        "0." + "1" * 200,
        "9" * 129,
        "1e" + "9" * 30,
        " " * 10 + "1" * 600,
    ],
)
def test_c3_over_limit_numeric_tokens_rejected_before_conversion(token, monkeypatch):
    import bondforge.io as io

    def boom(*a, **k):
        raise AssertionError("Fraction() must not be called on an over-limit token")

    monkeypatch.setattr(io, "Fraction", boom)
    with pytest.raises(ValidationError):
        parse_fraction(token, "x")


@pytest.mark.parametrize(
    "token,value",
    [
        ("1e256", F(10) ** 256),
        ("1e-256", F(1, 10**256)),
        ("0." + "1" * 100, F(int("1" * 100), 10**100)),
        ("123.4500", F("123.45")),
    ],
)
def test_c3_boundary_tokens_still_accepted(token, value):
    assert parse_fraction(token, "x") == value


def test_c3_exactness_of_high_precision_decimal_strings_and_json_literals(tmp_path):
    assert parse_fraction("0.1234567890123456789012345", "x") == F("0.1234567890123456789012345")
    from bondforge.io import load_json

    p = tmp_path / "x.json"
    p.write_text('{"v": 0.1234567890123456789012345}')
    assert parse_fraction(load_json(p)["v"], "v") == F("0.1234567890123456789012345")  # lexeme preserved, not float64


def test_c3_huge_json_integers_rejected_at_decode(tmp_path):
    from bondforge.io import load_json

    p = tmp_path / "x.json"
    p.write_text('{"v": ' + "9" * 5000 + "}")
    with pytest.raises(ValidationError):
        load_json(p)


def test_c3_oversized_file_rejected_before_parsing(tmp_path, monkeypatch):
    import bondforge.io as io

    monkeypatch.setattr(io, "MAX_INPUT_BYTES", 100)
    p = tmp_path / "x.json"
    p.write_text('{"a": "' + "x" * 500 + '"}')
    with pytest.raises(ValidationError, match="too large"):
        io.load_json(p)


def test_c3_invalid_utf8_is_typed(tmp_path):
    from bondforge.io import load_json

    p = tmp_path / "x.json"
    p.write_bytes(b'{"a": "\xff\xfe"}')
    with pytest.raises(ValidationError):
        load_json(p)


def test_c3_duplicate_json_keys_rejected(tmp_path):
    from bondforge.io import load_json

    p = tmp_path / "x.json"
    p.write_text('{"a": 1, "a": 2}')
    with pytest.raises(ValidationError, match="duplicate"):
        load_json(p)


@pytest.mark.parametrize(
    "doc",
    [
        {"schema_version": 1, "calendars": None},
        {"schema_version": 1, "calendars": ["WEEKEND_ONLY"]},
        {"schema_version": 1, "calendars": [{"calendar_id": "X", "weekend_days": "56"}]},
        {"schema_version": 1, "calendars": [{"calendar_id": "X", "holidays": [20260101]}]},
        {"schema_version": 1, "calendars": [{"calendar_id": "X", "weekend_days": [True]}]},
        {"schema_version": 1, "calendars": [{"calendar_id": "X", "surprise": 1}]},
        {"schema_version": 1, "extra": 1, "calendars": []},
    ],
)
def test_c3_malformed_calendars_are_typed_errors(doc):
    with pytest.raises(ValidationError):
        parse_calendars(doc)


def test_c3_calendar_ids_are_unique():
    doc = {"schema_version": 1, "calendars": [{"calendar_id": "X"}, {"calendar_id": "X"}]}
    with pytest.raises(ValidationError, match="duplicate"):
        parse_calendars(doc)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(curves=None),
        lambda d: d.update(curves=["C"]),
        lambda d: d["curves"][0].update(nodes=None),
        lambda d: d["curves"][0].update(nodes=[1]),
        lambda d: d["curves"][0].update(nodes=[{"date": "2040-12-10"}]),
        lambda d: d["curves"][0]["nodes"][0].update(extra=1),
        lambda d: d["curves"][0].update(surprise=1),
        lambda d: d.update(surprise=1),
        lambda d: d["curves"].append(dict(d["curves"][0])),  # duplicate curve id
    ],
    ids=[
        "null",
        "scalar",
        "nodes-null",
        "node-scalar",
        "node-missing",
        "node-extra",
        "curve-unknown",
        "top-unknown",
        "dup",
    ],
)
def test_c3_malformed_market_documents_are_typed_errors(mutate):
    doc = market_doc()
    mutate(doc)
    with pytest.raises(ValidationError):
        parse_market(doc)


def test_c3_bonds_top_level_unknown_field_and_zero_coupon_fields():
    with pytest.raises(ValidationError):
        parse_bonds({"schema_version": 1, "bonds": [], "surprise": 1})
    out = parse_bonds({"schema_version": 1, "bonds": [zero_sheet("Z", coupon_rate="0.05")]})
    assert out[0].__class__.__name__ == "RowFailure"  # coupon fields on a zero-coupon record are not silently accepted


# ---- C4: curve identity ------------------------------------------------------------------------------------------------


def test_c4_wrong_curve_is_rejected_by_every_engine():
    m = market_doc(curves=(("C", "0.07"), ("OTHER", "0.02")))
    rows, mk = world([sheet("B")], m)
    wrong = mk.curve("OTHER")
    rb = rows[0]
    with pytest.raises(CurveDomainError, match="curve"):
        price_scalar(rb, wrong)
    with pytest.raises(CurveDomainError):
        price_reference(rb, wrong)
    assert price_scalar(rb, mk.curve("C")).dirty > 0


def test_c4_explicit_override_is_possible_and_named():
    m = market_doc(curves=(("C", "0.07"), ("OTHER", "0.02")))
    rows, mk = world([sheet("B")], m)
    a = price_scalar(rows[0], mk.curve("OTHER"), allow_curve_substitution=True)
    b = price_scalar(rows[0], mk.curve("C"))
    assert a.dirty > b.dirty  # lower rates, higher price


# ---- C5: required checks fail closed ----------------------------------------------------------------------------------


def test_c5_batch_failure_is_a_fail_not_not_run(monkeypatch):
    rows, m = world([sheet("A"), sheet("B")])
    import bondforge.pricing.batch as batch

    def boom(*a, **k):
        raise CurveDomainError("injected")

    monkeypatch.setattr(batch, "price_batch", boom)
    checks = {c.check_id: c for c in run_verification(rows, m, {})}
    assert checks["I15"].status == "FAIL" and "injected" in checks["I15"].detail
    assert checks["I17"].status == "FAIL"
    assert overall_outcome(list(checks.values())) == "FAIL"


def test_c5_unexpected_exception_in_batch_is_a_fail(monkeypatch):
    rows, m = world([sheet("A")])
    import bondforge.pricing.batch as batch

    monkeypatch.setattr(batch, "price_batch", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("kaboom")))
    checks = {c.check_id: c for c in run_verification(rows, m, {})}
    assert checks["I15"].status == "FAIL" and "RuntimeError" in checks["I15"].detail


def test_c5_batch_compile_failure_is_a_fail(monkeypatch):
    rows, m = world([sheet("A")])
    import bondforge.pricing.batch as batch

    monkeypatch.setattr(batch, "compile_portfolio", lambda *a, **k: (_ for _ in ()).throw(ValidationError("pack")))
    assert {c.check_id: c.status for c in run_verification(rows, m, {})}["I15"] == "FAIL"


def test_c5_batch_value_discrepancy_is_detected(monkeypatch):
    rows, m = world([sheet("A")])
    import bondforge.pricing.batch as batch

    real = batch.price_batch

    def skewed(*a, **k):
        r = real(*a, **k)
        r.dirty[:] = r.dirty * 1.001
        return r

    monkeypatch.setattr(batch, "price_batch", skewed)
    assert {c.check_id: c.status for c in run_verification(rows, m, {})}["I15"] == "FAIL"


def test_c5_malformed_schedule_is_detected_by_structure_checks():
    rows, m = world([sheet("A")])
    rb = rows[0]
    c = rb.contract

    import dataclasses

    p = list(c.periods)
    bad_end = dataclasses.replace(p[-1], accrual_end=date(2029, 6, 2))  # does not end at maturity
    broken = dataclasses.replace(c, periods=(*p[:-1], bad_end))
    rb2 = dataclasses.replace(rb, contract=broken)
    checks = {x.check_id: x for x in run_verification([rb2], m, {})}
    assert checks["I01"].status == "FAIL"


def test_c5_redemption_discrepancy_is_detected():
    import dataclasses

    rows, m = world([sheet("A")])
    rb = rows[0]
    c = rb.contract
    broken = dataclasses.replace(c, redemption=c.redemption * 2)
    checks = {x.check_id: x for x in run_verification([dataclasses.replace(rb, contract=broken)], m, {})}
    assert checks["I02"].status == "FAIL"


def test_c5_unsolved_in_domain_yield_is_a_fail(monkeypatch):
    rows, m = world([sheet("A")])
    import bondforge.verify as v

    def bad(*a, **k):
        raise SolverError("yield solver did not converge (relative residual 1e-3)")

    monkeypatch.setattr(v, "solve_ytm", bad)
    c = {x.check_id: x for x in run_verification(rows, m, {})}
    assert c["I12"].status == "FAIL"


def test_c5_unsupported_yield_target_is_counted_not_failed():
    # a clean price whose yield is outside the supported domain is reported as unsupported, not as a solver failure
    from bondforge.errors import YieldOutOfDomainError

    assert issubclass(YieldOutOfDomainError, SolverError)
    with pytest.raises(YieldOutOfDomainError):
        solve_ytm([(1.0, 100.0)], 100 / (1 + 2e4), 1)


def test_c5_i11_uses_an_independent_discount_factor(monkeypatch):
    rows, m = world([zero_sheet("Z")])
    assert {c.check_id: c.status for c in run_verification(rows, m, {})}["I11"] == "PASS"
    import bondforge.market.curve as cm

    real = cm.CompiledCurve.log_df
    monkeypatch.setattr(cm.CompiledCurve, "log_df", lambda self, d: real(self, d) * 1.0001)
    assert {c.check_id: c.status for c in run_verification(rows, m, {})}["I11"] == "FAIL"


def test_batch_unchanged_for_good_portfolio():
    rows, m = world([sheet("A"), zero_sheet("Z")])
    res = price_batch(compile_portfolio(rows, settlement_mode="EXPLICIT"), m)
    assert math.isfinite(float(res.dirty.sum()))
