"""Regression tests for the CHECK1 review: verify honesty, batch via `price`, exact anchors, bridge robustness, carry."""

import json
import math
from datetime import date
from decimal import Decimal, localcontext
from fractions import Fraction as F
from pathlib import Path

import pytest

from bondforge.analytics.bridge import demand_bridge, finite_shock_demand
from bondforge.analytics.curve_risk import curve_risk
from bondforge.cli import main
from bondforge.contract.schedule import compile_contract
from bondforge.contract.settlement import resolve_settlement
from bondforge.demand import synth
from bondforge.demo import elasticity_report
from bondforge.errors import CurveDomainError, NumericalError
from bondforge.io import parse_bonds, parse_calendars, parse_market
from bondforge.market.curve import compile_curve, compile_market
from bondforge.models import CurveSpec, MarketSnapshot, QuoteType
from bondforge.pipeline import compile_rows, resolve_rows
from bondforge.pricing.reference import decimal_context, price_reference
from bondforge.pricing.scalar import price_scalar
from bondforge.verify import run_verification
from conftest import WEEKEND, make_spec

ROOT = Path(__file__).resolve().parents[2]
SD = ROOT / "sample_data"
D = date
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


def zero_market(rate="0.07", curves=("C",), valuation="2026-12-10"):
    return {
        "schema_version": 1,
        "snapshot_id": "s",
        "valuation_date": valuation,
        "curves": [
            {
                "curve_id": c,
                "currency": "INR",
                "quote_type": "CONTINUOUS_ZERO_RATE",
                "nodes": [{"date": "2040-12-10", "value": rate}],
            }
            for c in curves
        ],
    }


def world(sheets, market):
    rows = parse_bonds({"schema_version": 1, "bonds": sheets})
    m = compile_market(parse_market(market))
    return resolve_rows(compile_rows(rows, parse_calendars(CALS)), m), m


# ---- verify no longer hides what it could not price --------------------------------------------------------------


def test_verify_fails_loudly_when_a_resolved_bond_cannot_be_priced():
    rows, m = world([sheet("GOOD"), sheet("NOCURVE", curve_id="MISSING")], zero_market())
    checks = {c.check_id: c for c in run_verification(rows, m, {})}
    assert checks["PRICE"].status == "FAIL"
    assert "NOCURVE" in checks["PRICE"].detail and "CurveDomainError" in checks["PRICE"].detail
    assert "1 of 2" in checks["PRICE"].detail
    assert checks["I14"].detail.startswith("1 bonds")  # counted, not silently "passing" on a subset


def test_verify_with_nothing_priceable_is_not_a_pass():
    rows, m = world([sheet("A", curve_id="X"), sheet("B", curve_id="Y")], zero_market())
    checks = run_verification(rows, m, {})
    assert checks[0].check_id == "PRICE" and checks[0].status == "FAIL"
    assert all(c.status != "PASS" for c in checks[1:]) and checks[-1].status == "NOT_RUN"
    assert (
        main(["verify", "--bonds", "x", "--calendars", "y", "--market", "z"]) == 2
    )  # unreadable inputs: structural error


def test_verify_cli_exit_code_reflects_unpriceable_rows(tmp_path):
    (tmp_path / "b.json").write_text(
        json.dumps({"schema_version": 1, "bonds": [sheet("GOOD"), sheet("NOCURVE", curve_id="Z")]})
    )
    (tmp_path / "c.json").write_text(json.dumps(CALS))
    (tmp_path / "m.json").write_text(json.dumps(zero_market()))
    args = [
        "--bonds",
        str(tmp_path / "b.json"),
        "--calendars",
        str(tmp_path / "c.json"),
        "--market",
        str(tmp_path / "m.json"),
    ]
    assert main(["verify", *args]) == 1


@pytest.mark.parametrize("notional", ["0.01", "1000000000000000", "1000"])
def test_verify_notional_linearity_uses_a_scale_valid_at_each_boundary(notional):
    rows, m = world([sheet("B", notional=notional)], zero_market())
    c = {x.check_id: x for x in run_verification(rows, m, {})}
    assert c["I07"].status == "PASS", c["I07"]  # x3 would leave the bounds at 1e15; x1/3 would at 0.01 is fine
    assert all(x.status != "FAIL" for x in c.values())


def test_verify_i04_is_a_real_check_and_would_catch_a_wrong_curve_discount(monkeypatch):
    rows, m = world([sheet("B")], zero_market())
    assert {c.check_id: c.status for c in run_verification(rows, m, {})}["I04"] == "PASS"
    import bondforge.market.curve as cm

    real = cm.CompiledCurve.log_df
    monkeypatch.setattr(cm.CompiledCurve, "log_df", lambda self, d: real(self, d) * 1.0001)  # corrupt interpolation
    assert {c.check_id: c.status for c in run_verification(rows, m, {})}["I04"] == "FAIL"


# ---- batch through the normal price entry point -------------------------------------------------------------------


def test_price_cli_batch_engine_matches_scalar_on_mixed_rows(tmp_path):
    a, b = tmp_path / "s.json", tmp_path / "b.json"
    args = [
        "--bonds",
        str(SD / "bonds.json"),
        "--calendars",
        str(SD / "calendars.json"),
        "--market",
        str(SD / "market.json"),
    ]
    assert main(["price", *args, "--output", str(a), "--shift-bp", "25", "--audit-cashflows"]) == 0
    assert main(["price", *args, "--output", str(b), "--engine", "batch", "--shift-bp", "25", "--audit-cashflows"]) == 0
    assert (
        main(["price", *args, "--output", str(b), "--engine", "batch", "--strict"]) == 1
    )  # 4 invalid rows still fail --strict
    assert main(["price", *args, "--output", str(b), "--engine", "batch", "--shift-bp", "25", "--audit-cashflows"]) == 0
    S, B = json.loads(a.read_text()), json.loads(b.read_text())
    assert [x["bond_id"] for x in S] == [x["bond_id"] for x in B]  # input order
    n = 0
    for s, t in zip(S, B, strict=True):
        assert s["status"] == t["status"]
        if s["status"] != "OK":
            assert s["error_type"] == t["error_type"]
            continue
        n += 1
        assert t["engine"] == "float64_batch" and t["settlement_date"] == s["settlement_date"]
        for k in ("clean_price_per_100", "dirty_price_per_100"):
            assert abs(s[k] - t[k]) <= 1e-9 + 1e-10 * abs(s[k])
        assert t["accrued_amount"] == s["accrued_amount"] and t["shift_bp"] == 25
        assert t["cashflows"] == s["cashflows"] and "scalar" in t["cashflows_source"]
    assert n == 21


def test_price_batch_reports_per_row_curve_errors_and_matured_rows(tmp_path):
    rows, m = world(
        [
            sheet("GOOD"),
            sheet("NOCURVE", curve_id="Z"),
            sheet("OLD", maturity_date="2026-12-11", accrual_start_date="2026-01-01", issue_date="2026-01-01"),
        ],
        zero_market(),
    )
    from bondforge.pipeline import price_rows

    out = price_rows(rows, m, engine="batch")
    assert [r["bond_id"] for r in out] == ["GOOD", "NOCURVE", "OLD"]
    assert out[0]["status"] == "OK" and out[1]["error_type"] == "CurveDomainError" and out[2]["status"] == "MATURED"


# ---- exact curve anchor -------------------------------------------------------------------------------------------


def test_discount_factor_anchor_is_checked_exactly_not_after_float_rounding():
    val = D(2026, 12, 10)
    tiny = F(10**21 + 1, 10**21)  # 1.000000000000000000001 -> float(1.0)
    assert float(tiny) == 1.0
    spec = CurveSpec("C", "INR", QuoteType.DISCOUNT_FACTOR, ((val, tiny), (D(2027, 12, 10), F(9, 10))))
    with pytest.raises(CurveDomainError, match="DF = 1"):
        compile_curve(spec, val)
    ok = CurveSpec("C", "INR", QuoteType.DISCOUNT_FACTOR, ((val, F(1)), (D(2027, 12, 10), F(9, 10))))
    assert compile_curve(ok, val).node_days == (0, 365)
    zero_anchor = CurveSpec(
        "C", "INR", QuoteType.CONTINUOUS_ZERO_RATE, ((val, F(5, 100)), (D(2027, 12, 10), F(7, 100)))
    )
    assert compile_curve(zero_anchor, val).node_days == (0, 365)  # any rate at t=0 implies DF 1


def test_df_quote_equals_the_continuous_zero_quote_and_log_linear_midpoint():
    val = D(2026, 12, 10)
    far = D(2027, 12, 10)  # 365 days
    df_curve = compile_curve(CurveSpec("C", "INR", QuoteType.DISCOUNT_FACTOR, ((far, F(9, 10)),)), val)
    zr_curve = compile_curve(
        CurveSpec("C", "INR", QuoteType.CONTINUOUS_ZERO_RATE, ((far, F(-math.log(0.9)).limit_denominator(10**15)),)),
        val,
    )
    mid = D(2027, 6, 10)  # 182 days, not exactly half of 365: compare at the actual time fraction
    assert df_curve.log_df(mid) == pytest.approx(182 / 365 * math.log(0.9), abs=1e-15)
    assert zr_curve.log_df(mid) == pytest.approx(df_curve.log_df(mid), abs=1e-12)


# ---- settlement carry and coupon cutoff (hand-derived) -----------------------------------------------------------


def test_settlement_carry_identity_and_coupon_cutoff():
    # DF(a)=.98, DF(b)=.96 with a 4 coupon paid exactly on b, then 104 at DF .90
    a, b, c = D(2026, 12, 11), D(2027, 6, 1), D(2028, 6, 1)
    m = compile_market(
        MarketSnapshot(
            "s",
            D(2026, 12, 10),
            (CurveSpec("C", "INR", QuoteType.DISCOUNT_FACTOR, ((a, F(98, 100)), (b, F(96, 100)), (c, F(90, 100)))),),
        )
    )
    contract = compile_contract(
        make_spec(
            notional=F(100),
            coupon_rate=F(4, 100),
            frequency=1,
            accrual_start=D(2026, 6, 1),
            issue_date=D(2026, 6, 1),
            maturity=c,
        ),
        WEEKEND,
    )
    assert [p.factor for p in contract.periods] == [F(1), F(1)]
    cv = m.curve("C")
    ra, rb = resolve_settlement(contract, a), resolve_settlement(contract, b)  # payment on b goes to the seller
    assert len(ra.flows) == 2 and len(rb.flows) == 1
    with localcontext(decimal_context(60)):
        da, db = price_reference(ra, cv).dirty, price_reference(rb, cv).dirty
        assert abs(da - Decimal(696) / Decimal(7)) < Decimal("1e-40")
        assert abs(db - Decimal(195) / Decimal(2)) < Decimal("1e-40")
        # D(b) P(b) = D(a) P(a) - 4 D(b): the carry identity, exact in the reference
        assert abs(Decimal("0.96") * db - (Decimal("0.98") * da - 4 * Decimal("0.96"))) < Decimal("1e-40")
    assert price_scalar(ra, cv).dirty == pytest.approx(696 / 7, rel=1e-14)


# ---- demand bridge robustness and finite-shock evidence -----------------------------------------------------------


def _two_bond_world(tmp_path):
    good = sheet("GOOD", maturity_date="2029-06-01")
    neg = sheet(
        "NEG",
        coupon_rate="0.99",
        coupon_frequency=1,
        accrual_start_date="2026-03-16",
        issue_date="2026-03-16",
        maturity_date="2027-03-16",
        curve_id="C2",
    )
    market = zero_market()
    a, b = "2026-12-11", "2027-03-16"
    market["curves"].append(
        {
            "curve_id": "C2",
            "currency": "INR",
            "quote_type": "DISCOUNT_FACTOR",
            "nodes": [{"date": a, "value": "0.9999"}, {"date": b, "value": "0.1"}],
        }
    )
    rows, m = world([good, neg], market)
    data = synth.generate(3, {"GOOD": 100.0, "NEG": 50.0}, 60, -1.5, sigma_p=0.03, sigma_q=0.2)
    path = tmp_path / "d.csv"
    synth.write_csv(path, data)
    return rows, m, path


def test_negative_clean_price_does_not_discard_the_fitted_report(tmp_path):
    rows, m, path = _two_bond_world(tmp_path)
    p = price_scalar(rows[1], m.curve("C2"))
    assert p.dirty > 0 and p.clean < 0  # valid curve price, undefined log-price demand response
    rep = elasticity_report(str(path), ("market_rate", "liquidity_score"), rows, m)
    assert math.isfinite(rep["elasticity"]) and rep["n_used"] == 120
    assert [b["bond_id"] for b in rep["rate_bridge"]] == ["GOOD"]
    assert [u["bond_id"] for u in rep["bridge_unavailable"]] == ["NEG"]
    assert "not positive" in rep["bridge_unavailable"][0]["reason"]
    assert {s["bond_id"] for s in rep["scenario_results"]} == {"GOOD", "NEG"}  # quote scenarios survive
    assert len(rep["finite_curve_shocks"]) == 4 and all(s["bond_id"] == "GOOD" for s in rep["finite_curve_shocks"])
    json.dumps(rep, allow_nan=False)


def test_finite_curve_shocks_flag_prices_outside_observed_quotes(tmp_path):
    rows, market = world([sheet("GOOD", maturity_date="2029-06-01")], zero_market())
    rb = rows[0]
    base = price_scalar(rb, market.curve(rb.contract.spec.curve_id)).clean_per_100
    path = tmp_path / "demand.csv"
    synth.write_csv(path, synth.generate(3, {"GOOD": base}, 60, -1.5, sigma_p=0.004))

    report = elasticity_report(str(path), ("market_rate", "liquidity_score"), rows, market)
    shocks = {row["curve_shock_bp"]: row for row in report["finite_curve_shocks"]}
    for bp in (-100, 100):
        assert shocks[bp]["warning"].startswith("extrapolation: price outside observed range")
    for bp in (-25, 25):
        assert "warning" not in shocks[bp]


def test_clean_price_cancellation_uses_the_per_100_tolerance_but_sign_is_still_checked():
    rows, m = world(
        [
            sheet(
                "NEG",
                coupon_rate="0.99",
                coupon_frequency=1,
                accrual_start_date="2026-03-16",
                issue_date="2026-03-16",
                maturity_date="2027-03-16",
            )
        ],
        zero_market("0.99"),
    )
    rb = rows[0]
    cv = m.curve("C")
    sc, ref = price_scalar(rb, cv), price_reference(rb, cv)
    assert abs(sc.clean_per_100 - float(ref.clean_per_100)) <= 1e-9 + 1e-10 * abs(float(ref.clean_per_100))
    if abs(float(ref.clean_per_100)) > 1e-9:  # sign must agree whenever the reference exceeds the error budget
        assert (sc.clean_per_100 > 0) == (ref.clean_per_100 > 0)
    assert sc.accrued > 0 and sc.dirty > 0  # structural positives stay strict


def test_finite_shock_response_matches_the_derivative_and_zero_shock_is_identity():
    rows, m = world([sheet("G", accrual_start_date="2026-10-01", issue_date="2026-10-01")], zero_market())
    rb, cv, beta = rows[0], m.curve("C"), -1.5
    base = price_scalar(rb, cv)
    assert finite_shock_demand(beta, base.clean, price_scalar(rb, cv, 0.0).clean) == {
        "demand_ratio": 1.0,
        "demand_change_pct": 0.0,
    }
    h = 1e-4
    up, dn = price_scalar(rb, cv, h), price_scalar(rb, cv, -h)
    fd = (
        math.log(finite_shock_demand(beta, base.clean, up.clean)["demand_ratio"])
        - math.log(finite_shock_demand(beta, base.clean, dn.clean)["demand_ratio"])
    ) / (2 * h)
    br = demand_bridge(beta, base.dirty, base.clean, curve_risk(rb, cv).curve_duration)
    assert br["d_ln_q_d_rate"] == pytest.approx(fd, rel=1e-4)
    # a -1 bp rate move raises the price; with beta < 0 the fitted quantity falls (price-mediated response)
    assert finite_shock_demand(beta, base.clean, dn.clean)["demand_change_pct"] < 0
    assert finite_shock_demand(beta, base.clean, up.clean)["demand_change_pct"] > 0
    with pytest.raises(NumericalError):
        finite_shock_demand(beta, base.clean, -1.0)
    with pytest.raises(NumericalError):
        demand_bridge(beta, 5.0, -0.5, 1.0)
