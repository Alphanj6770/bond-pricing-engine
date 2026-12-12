import json
from datetime import date
from fractions import Fraction as F
from pathlib import Path

import pytest

from bondforge.cli import main
from bondforge.contract.schedule import compile_contract
from bondforge.contract.settlement import resolve_settlement
from bondforge.demo import load_inputs
from bondforge.market.curve import compile_market
from bondforge.models import CurveSpec, MarketSnapshot, QuoteType
from bondforge.pipeline import compile_rows, price_rows, resolve_rows
from bondforge.pricing.reference import price_reference
from bondforge.pricing.scalar import price_scalar
from conftest import WEEKEND, make_spec

ROOT = Path(__file__).resolve().parents[2]
SD = ROOT / "sample_data"
ARGS = [
    "--bonds",
    str(SD / "bonds.json"),
    "--calendars",
    str(SD / "calendars.json"),
    "--market",
    str(SD / "market.json"),
]
D = date


def test_demo_runs_end_to_end_and_outputs_are_finite_json(tmp_path, capsys):
    assert main(["demo", "--data", str(SD), "--out", str(tmp_path)]) == 0
    for name in (
        "prices.json",
        "elasticity.json",
        "verify.json",
        "prices.csv",
        "cashflows.csv",
        "risk.csv",
        "scenarios.csv",
        "explain_CORP-LONGSTUB.txt",
        "report.md",
    ):
        assert (tmp_path / name).stat().st_size > 0, name
    prices = json.loads((tmp_path / "prices.json").read_text())  # allow_nan=False on write; parse strictly too
    assert len(prices) == 25 and sum(p["status"] == "OK" for p in prices) == 21
    assert [p["bond_id"] for p in prices][:3] == ["CORP-2029-001", "CORP-ANN-ISDA", "CORP-QTR-A360"]  # input order
    out = capsys.readouterr().out
    assert "4 rejected exactly as expected" in out and "unexpected failures: 0" in out
    assert "FAIL" not in out


def test_price_cli_strict_and_exit_codes(tmp_path):
    out = tmp_path / "p.json"
    assert main(["price", *ARGS, "--output", str(out)]) == 0
    assert main(["price", *ARGS, "--output", str(out), "--strict"]) == 1  # 4 invalid rows in the sample
    assert main(["price", *ARGS, "--output", str(out), "--settlement-date", "2020-01-01"]) == 2  # before valuation
    missing = [
        "price",
        "--bonds",
        "nope.json",
        "--calendars",
        str(SD / "calendars.json"),
        "--market",
        str(SD / "market.json"),
    ]
    assert main(missing) == 2  # a clean typed error, not a traceback


def test_engines_and_shift_flags(tmp_path):
    a, b, c = tmp_path / "a.json", tmp_path / "b.json", tmp_path / "c.json"
    assert main(["price", *ARGS, "--output", str(a)]) == 0
    assert main(["price", *ARGS, "--output", str(b), "--engine", "reference"]) == 0
    assert main(["price", *ARGS, "--output", str(c), "--shift-bp", "50"]) == 0
    A, B, C = (json.loads(p.read_text()) for p in (a, b, c))
    for x, y, z in zip(A, B, C, strict=True):
        if x["status"] == "OK":
            assert abs(float(y["clean_price_per_100"]) - x["clean_price_per_100"]) < 1e-9
            assert z["clean_price_per_100"] < x["clean_price_per_100"]  # +50 bp spread lowers price


def test_explicit_settlement_overrides_t_plus_n(tmp_path):
    out = tmp_path / "p.json"
    assert main(["price", *ARGS, "--output", str(out), "--settlement-date", "2026-12-14"]) == 0
    ok = [p for p in json.loads(out.read_text()) if p["status"] == "OK"]
    assert {p["settlement_date"] for p in ok} == {"2026-12-14"}


def test_verify_and_explain_cli(capsys):
    assert main(["verify", *ARGS]) == 0
    assert "0 failed" in capsys.readouterr().out
    assert main(["explain", *ARGS, "--bond-id", "CORP-LONGSTUB"]) == 0
    text = capsys.readouterr().out
    assert "72/91" in text and "LONG_STUB" in text
    assert main(["explain", *ARGS, "--bond-id", "NOPE"]) == 2
    assert main(["explain", *ARGS, "--bond-id", "X-DAYCOUNT"]) == 2


def test_elasticity_cli_with_bridge(tmp_path):
    out = tmp_path / "e.json"
    assert (
        main(
            [
                "elasticity",
                "--input",
                str(SD / "demand.csv"),
                "--controls",
                "market_rate,liquidity_score",
                "--output",
                str(out),
                *ARGS,
            ]
        )
        == 0
    )
    res = json.loads(out.read_text())
    assert len(res["rate_bridge"]) == 4 and res["price_basis"] == "CLEAN_PER_100"
    assert (
        main(
            [
                "elasticity",
                "--input",
                str(SD / "demand.csv"),
                "--controls",
                "credit_bucket_missing",
                "--output",
                str(out),
            ]
        )
        == 2
    )


def test_matured_and_error_rows_carry_status():
    rows, cals, market = load_inputs(str(SD / "bonds.json"), str(SD / "calendars.json"), str(SD / "market.json"))
    res = price_rows(resolve_rows(compile_rows(rows, cals), market, D(2029, 1, 1)), market)
    by = {r["bond_id"]: r for r in res}
    assert by["CORP-2029-001"]["status"] == "MATURED" and by["CORP-2029-001"]["error_type"] == "MaturedError"
    assert by["X-DAYCOUNT"]["status"] == "ERROR"


# ---- numerical envelope (FINAL_PLAN section 2) ------------------------------------------------


def _market(rate, vdate=None):
    vdate = vdate or D(2026, 12, 10)
    from datetime import timedelta

    # last node 36,800 days out = 100.8 ACT/365F years (inside the 101-year bound; 101 calendar years is not, because of leap days)
    nodes = tuple((D(vdate.year + y, vdate.month, vdate.day), F(rate)) for y in (1, 10, 50)) + (
        (vdate + timedelta(days=36_800), F(rate)),
    )
    return compile_market(MarketSnapshot("m", vdate, (CurveSpec("C", "INR", QuoteType.CONTINUOUS_ZERO_RATE, nodes),)))


@pytest.mark.parametrize("rate,shift", [("1", 1.0), ("-1", -1.0), ("1", -1.0), ("-1", 1.0), ("0", 0.0)])
def test_corner_of_the_envelope_is_finite_and_sign_correct(rate, shift):
    spec = make_spec(
        notional=F(10**15),
        coupon_rate=F(99999999, 10**8),
        redemption_percent=F(1000),
        frequency=12,
        day_count="ACT_360",
        accrual_start=D(2026, 12, 11),
        issue_date=D(2026, 12, 11),
        maturity=D(2126, 12, 11),
        settlement_lag=0,
    )
    c = compile_contract(spec, WEEKEND)
    assert len(c.periods) == 1200
    rb = resolve_settlement(c, D(2026, 12, 11))
    assert len(rb.flows) <= 1201
    cv = _market(rate).curve("C")
    sc = price_scalar(rb, cv, shift)
    ref = price_reference(rb, cv, F(shift).limit_denominator(10**9))
    assert sc.dirty > 0 and float("inf") > sc.dirty
    assert float(ref.dirty) == pytest.approx(sc.dirty, rel=1e-9)
    assert sc.accrued == 0.0 and sc.clean == sc.dirty  # exact zero accrued stays exactly zero
    # sign agreement with the exact value; clean uses the declared tolerance near zero
    assert (sc.dirty > 0) == (ref.dirty > 0)


def test_minimum_amounts_survive_float_conversion_and_zero_coupons_stay_zero():
    spec = make_spec(
        notional=F(1, 100),
        coupon_rate=F(1, 10**8),
        redemption_percent=F(1),
        frequency=12,
        accrual_start=D(2026, 12, 11),
        issue_date=D(2026, 12, 11),
        maturity=D(2027, 12, 11),
        day_count="ACT_ACT_ICMA",
    )
    c = compile_contract(spec, WEEKEND)
    for amt in (c.flow_amount(i) for i in range(len(c.periods))):
        assert amt > 0 and float(amt) > 0.0
    rb = resolve_settlement(c, D(2026, 12, 11))
    p = price_scalar(rb, _market("0.07").curve("C"), audit=True)
    assert all(r.amount > 0 and r.pv > 0 for r in p.cashflows)
    # a genuine zero coupon (30E/360: 30th -> 31st) stays exactly 0 and is not flagged
    z = compile_contract(
        make_spec(
            day_count="E30_360",
            frequency=12,
            accrual_start=D(2026, 12, 30),
            issue_date=D(2026, 12, 30),
            maturity=D(2027, 3, 31),
            end_of_month=True,
        ),
        WEEKEND,
    )
    assert z.periods[0].factor == 0 and z.coupons[0] == 0
    rbz = resolve_settlement(z, D(2026, 12, 30))
    assert price_scalar(rbz, _market("0.07").curve("C")).dirty > 0


def test_zero_shock_scenario_is_exactly_the_base_price():
    rows, cals, market = load_inputs(str(SD / "bonds.json"), str(SD / "calendars.json"), str(SD / "market.json"))
    from bondforge.analytics.curve_risk import curve_risk
    from bondforge.contract.settlement import ResolvedBond

    rb = next(r for r in resolve_rows(compile_rows(rows, cals), market) if isinstance(r, ResolvedBond))
    cr = curve_risk(rb, market.curve(rb.contract.spec.curve_id))
    zero = next(s for s in cr.scenarios if s["shift_bp"] == 0)
    assert zero["actual_pct_change"] == 0.0 and zero["taylor_pct_change"] == 0.0 and zero["taylor_error_pct"] == 0.0
    # Taylor error shrinks with the shock size (second-order accurate) and is larger for big shocks
    errs = {s["shift_bp"]: abs(s["taylor_error_pct"]) for s in cr.scenarios}
    assert errs[1] < errs[25] < errs[100] < errs[200]
    assert cr.curve_dv01 > 0 and cr.curve_duration > 0


def test_leap_day_and_feb_month_ends():
    spec = make_spec(
        accrual_start=D(2027, 8, 31),
        issue_date=D(2027, 8, 31),
        maturity=D(2028, 8, 31),
        end_of_month=True,
        frequency=2,
        day_count="ACT_ACT_ISDA",
    )
    c = compile_contract(spec, WEEKEND)
    assert [p.accrual_end for p in c.periods] == [D(2028, 2, 29), D(2028, 8, 31)]
    # 2027-08-31 -> 2028-02-29 = 182 days; ISDA splits at the 2028-01-01 boundary: 123 days of 2027 (/365) + 59 days of 2028 (/366)
    assert c.periods[0].factor == F(123, 365) + F(59, 366)
