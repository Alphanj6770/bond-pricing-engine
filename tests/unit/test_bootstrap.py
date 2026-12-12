"""Curve bootstrapping (end-phase E09): repricing, identifiability, negative rates, provenance, and independent
comparison with QuantLib's piecewise log-linear discount curve built from the same quotes."""

import json
import math
import os
from datetime import date
from fractions import Fraction as F

import pytest

from bondforge.conventions.dates import add_months
from bondforge.errors import SolverError, ValidationError
from bondforge.market.bootstrap import (
    BootstrappedCurve,
    Deposit,
    DiscountQuote,
    ParCoupon,
    ZeroRate,
    bootstrap,
)
from bondforge.market.curve import compile_market
from bondforge.models import MarketSnapshot

VAL = date(2026, 12, 10)
META = dict(curve_id="INR_BOOT", currency="INR", as_of="2026-12-10T10:30:00+05:30", source="test quotes")


def standard():
    return [
        Deposit(add_months(VAL, 3), 0.0610, "ACT_360"),
        Deposit(add_months(VAL, 6), 0.0625, "ACT_360"),
        Deposit(add_months(VAL, 12), 0.0640, "ACT_360"),
        ParCoupon(add_months(VAL, 24), 0.0660, 1, "ACT_365F"),
        ParCoupon(add_months(VAL, 36), 0.0675, 1, "ACT_365F"),
        ParCoupon(add_months(VAL, 60), 0.0690, 2, "ACT_365F"),
        ParCoupon(add_months(VAL, 120), 0.0705, 2, "ACT_365F"),
    ]


def test_every_instrument_reprices_to_solver_precision():
    c = bootstrap(VAL, standard(), **META)
    assert len(c.nodes) == 7 and len(c.residuals) == 7 and c.max_abs_residual < 1e-13
    assert [d for d, _ in c.nodes] == sorted(d for d, _ in c.nodes)
    assert c.solver_evaluations > 0 and c.purpose == "RISK_FREE_DISCOUNT"


def test_input_order_does_not_matter():
    a = bootstrap(VAL, standard(), **META)
    b = bootstrap(VAL, standard()[::-1], **META)
    assert a.nodes == b.nodes


def test_direct_quotes_have_closed_forms():
    c = bootstrap(
        VAL,
        [
            Deposit(date(2027, 6, 10), 0.05, "ACT_365F"),
            DiscountQuote(date(2028, 12, 10), 0.90),
            ZeroRate(date(2030, 12, 10), 0.04, "CONTINUOUS"),
            ZeroRate(date(2031, 12, 10), 0.04, "ANNUAL"),
        ],
        **META,
    )
    df = dict(c.nodes)
    assert df[date(2027, 6, 10)] == pytest.approx(1 / (1 + 0.05 * 182 / 365), rel=1e-14)
    assert df[date(2028, 12, 10)] == pytest.approx(0.90, rel=1e-14)
    assert df[date(2030, 12, 10)] == pytest.approx(math.exp(-0.04 * 1461 / 365), rel=1e-14)
    assert df[date(2031, 12, 10)] == pytest.approx(1.04 ** (-1826 / 365), rel=1e-14)


def test_negative_rates_are_allowed_and_discount_factors_exceed_one():
    c = bootstrap(
        VAL,
        [Deposit(add_months(VAL, 12), -0.005, "ACT_360"), ParCoupon(add_months(VAL, 36), -0.0 + 0.0, 1, "ACT_365F")],
        **META,
    )
    assert dict(c.nodes)[add_months(VAL, 12)] > 1.0
    assert c.max_abs_residual < 1e-13


def test_zero_coupon_par_instrument_is_one_node_equation():
    c = bootstrap(VAL, [ParCoupon(add_months(VAL, 24), 0.0, 1, "ACT_365F")], **META)
    assert dict(c.nodes)[add_months(VAL, 24)] == pytest.approx(1.0, abs=1e-12)  # zero coupon at par => DF = 1


def test_identifiability_duplicate_maturity_conflicting_quotes_and_bad_dates_are_refused():
    two = [Deposit(add_months(VAL, 6), 0.06), Deposit(add_months(VAL, 6), 0.07)]
    with pytest.raises(ValidationError, match="cannot be determined by both"):
        bootstrap(VAL, two, **META)
    with pytest.raises(ValidationError, match="cannot be determined by both"):  # even an identical duplicate
        bootstrap(VAL, [two[0], two[0]], **META)
    for bad in (VAL, date(2026, 1, 1)):
        with pytest.raises(ValidationError, match="after the valuation date"):
            bootstrap(VAL, [Deposit(bad, 0.05)], **META)
    with pytest.raises(ValidationError, match="no instruments"):
        bootstrap(VAL, [], **META)
    with pytest.raises(ValidationError, match="beyond"):
        bootstrap(VAL, [Deposit(date(2200, 1, 1), 0.05)], **META)


@pytest.mark.parametrize(
    "ins",
    [
        Deposit(date(2027, 6, 10), float("nan")),
        Deposit(date(2027, 6, 10), 0.05, "BOGUS"),
        DiscountQuote(date(2027, 6, 10), -0.5),
        ZeroRate(date(2027, 6, 10), 0.05, "SIMPLE"),  # type: ignore[arg-type]
        ParCoupon(date(2030, 6, 10), 0.05, 3, "ACT_365F"),
        ParCoupon(date(2030, 6, 10), 0.05, 2, "ACT_ACT_ICMA"),
        ParCoupon(date(2030, 6, 10), -0.01, 2, "ACT_365F"),
        Deposit(date(2027, 6, 10), True),  # type: ignore[arg-type]
    ],
)
def test_malformed_quotes_are_typed_validation_errors(ins):
    with pytest.raises(ValidationError):
        bootstrap(VAL, [ins], **META)


def test_a_par_instrument_with_no_solution_is_a_typed_solver_error():
    # the first coupon is a node already fixed by the deposit and is worth ~19.7 per unit: no end DF can bring the PV to 1
    with pytest.raises(SolverError):
        bootstrap(
            VAL, [Deposit(add_months(VAL, 12), -0.5), ParCoupon(add_months(VAL, 24), 10.0, 1, "ACT_365F")], **META
        )
    with pytest.raises(SolverError, match="non-positive"):
        bootstrap(VAL, [Deposit(add_months(VAL, 12), -1.5)], **META)


def test_provenance_is_required_and_reported():
    with pytest.raises(ValidationError, match="provenance"):
        bootstrap(VAL, standard(), curve_id="X", currency="INR", as_of="", source="s")
    with pytest.raises(ValidationError, match="purpose"):
        bootstrap(VAL, standard(), purpose="MAGIC", **META)  # type: ignore[arg-type]
    d = bootstrap(VAL, standard(), purpose="CREDIT_ADJUSTED_DISCOUNT", **META).to_dict()
    assert d["source"] == "test quotes" and d["purpose"] == "CREDIT_ADJUSTED_DISCOUNT" and d["extrapolation"] == "ERROR"
    assert "does not validate" in d["reading"]
    json.dumps(d, allow_nan=False)


def test_the_curve_feeds_the_existing_engine_and_prices_a_par_bond_back_to_par():
    """The par instrument's own cash flows, priced by the production engine on the bootstrapped curve, give 100."""
    from bondforge.contract.schedule import compile_contract
    from bondforge.contract.settlement import resolve_settlement
    from bondforge.conventions.calendars import Calendar
    from bondforge.pipeline import price_rows
    from conftest import make_spec

    c = bootstrap(VAL, standard(), **META)
    market = compile_market(MarketSnapshot("boot", VAL, (c.to_curve_spec(),)))
    cal = Calendar.make("WEEKEND_ONLY", [])  # no weekends or holidays: dates stay exactly where the bootstrap put them
    spec = make_spec(
        bond_id="PAR5", coupon_rate=F(69, 1000), frequency=2, day_count="ACT_365F", issue_date=VAL, accrual_start=VAL,
        maturity=add_months(VAL, 60), curve_id="INR_BOOT", settlement_lag=0,
    )  # fmt: skip
    rb = resolve_settlement(compile_contract(spec, cal), VAL)
    out = price_rows([rb], market, engine="scalar")[0]
    assert out["clean_price_per_100"] == pytest.approx(100.0, abs=1e-9)
    ref = price_rows([rb], market, engine="reference")[0]
    assert float(ref["clean_price_per_100"]) == pytest.approx(100.0, abs=1e-9)


def test_market_document_round_trips_through_the_parser():
    from bondforge.io import parse_market

    c = bootstrap(VAL, standard(), **META)
    snap = parse_market(json.loads(json.dumps(c.market_document("boot-1"))))
    again = compile_market(snap).curve("INR_BOOT")
    assert again.node_days[1:] == tuple((d - VAL).days for d, _ in c.nodes)
    assert [math.exp(x) for x in again.node_logdf[1:]] == pytest.approx([df for _, df in c.nodes], rel=1e-15)


def test_returned_object_is_immutable_and_typed():
    c = bootstrap(VAL, standard(), **META)
    assert isinstance(c, BootstrappedCurve)
    with pytest.raises(AttributeError):
        c.currency = "USD"  # type: ignore[misc]


# ---- independent implementation: QuantLib's PiecewiseLogLinearDiscount built from the SAME quotes ----------------------


@pytest.mark.oracle
def test_nodes_match_quantlib_piecewise_log_linear_discount():
    try:
        import QuantLib as ql
    except ImportError:  # pragma: no cover
        if os.environ.get("ORACLE_REQUIRED") == "1":
            pytest.fail("QuantLib missing but ORACLE_REQUIRED=1")
        pytest.skip("QuantLib not installed")
    ql.Settings.instance().evaluationDate = ql.Date(VAL.day, VAL.month, VAL.year)
    cal, today = ql.NullCalendar(), ql.Date(VAL.day, VAL.month, VAL.year)
    helpers = []
    for ins in standard():
        months = round((ins.end.year - VAL.year) * 12 + ins.end.month - VAL.month)
        if isinstance(ins, Deposit):
            helpers.append(
                ql.DepositRateHelper(
                    ql.QuoteHandle(ql.SimpleQuote(ins.rate)),
                    ql.Period(months, ql.Months),
                    0,
                    cal,
                    ql.Unadjusted,
                    False,
                    ql.Actual360(),
                )  # fmt: skip
            )
        else:
            sched = ql.Schedule(today, ql.Date(ins.end.day, ins.end.month, ins.end.year), ql.Period(12 // ins.frequency, ql.Months),
                                cal, ql.Unadjusted, ql.Unadjusted, ql.DateGeneration.Backward, False)  # fmt: skip
            helpers.append(
                ql.FixedRateBondHelper(
                    ql.QuoteHandle(ql.SimpleQuote(100.0)),
                    0,
                    100.0,
                    sched,
                    [ins.rate],
                    ql.Actual365Fixed(),
                    ql.Unadjusted,
                    100.0,
                )  # fmt: skip
            )
    curve = ql.PiecewiseLogLinearDiscount(today, helpers, ql.Actual365Fixed())
    mine = bootstrap(VAL, standard(), **META)
    for d, df in mine.nodes:
        assert df == pytest.approx(curve.discount(ql.Date(d.day, d.month, d.year)), abs=1e-10), d
    # and, between nodes, our log-linear interpolation equals QuantLib's
    cc = compile_market(MarketSnapshot("b", VAL, (mine.to_curve_spec(),))).curve("INR_BOOT")
    for dd in (date(2027, 9, 1), date(2028, 7, 15), date(2031, 2, 3), date(2035, 5, 5)):
        assert math.exp(cc.log_df(dd)) == pytest.approx(curve.discount(ql.Date(dd.day, dd.month, dd.year)), abs=1e-10)


# ---- the quotes file and the CLI ----------------------------------------------------------------------------------------

ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]
QUOTES = ROOT / "examples" / "valid" / "bootstrap" / "quotes.json"


def test_cli_bootstraps_the_example_and_the_snapshot_prices_a_portfolio(tmp_path, capsys):
    from bondforge.cli import main

    mk, rep = tmp_path / "market.json", tmp_path / "report.json"
    assert main(["bootstrap", "--quotes", str(QUOTES), "--market-out", str(mk), "--report", str(rep)]) == 0
    assert "bootstrapped 6 nodes" in capsys.readouterr().out
    report = json.loads(rep.read_text())
    assert report["max_abs_repricing_residual"] < 1e-13 and report["source"].startswith("illustrative")
    bonds = {"schema_version": 1, "bonds": [{
        "bond_id": "ON-BOOT", "instrument_type": "FIXED_RATE_BULLET", "currency": "INR", "notional": "1000000",
        "coupon_rate": "0.07", "issue_date": "2026-12-10", "accrual_start_date": "2026-12-10", "maturity_date": "2031-12-10",
        "coupon_frequency": 2, "day_count": "ACT_ACT_ICMA", "calendar_id": "WE", "payment_convention": "FOLLOWING",
        "curve_id": "INR_BOOT"}]}  # fmt: skip
    (tmp_path / "b.json").write_text(json.dumps(bonds))
    (tmp_path / "c.json").write_text(
        json.dumps({"schema_version": 1, "calendars": [{"calendar_id": "WE", "weekend_days": [5, 6]}]})
    )
    out = tmp_path / "p.json"
    assert (
        main(
            [
                "price",
                "--bonds",
                str(tmp_path / "b.json"),
                "--calendars",
                str(tmp_path / "c.json"),
                "--market",
                str(mk),
                "--output",
                str(out),
                "--strict",
            ]
        )
        == 0
    )
    assert json.loads(out.read_text())[0]["status"] == "OK"


@pytest.mark.parametrize(
    "mutate,msg",
    [
        (lambda d: d.update(schema_version=2), "schema_version"),
        (lambda d: d.update(surprise=1), "unknown top-level"),
        (lambda d: d.pop("source"), "source"),
        (lambda d: d["instruments"][0].update(day_count="X", extra=1), "unknown"),
        (lambda d: d["instruments"][0].pop("rate"), "missing"),
        (lambda d: d["instruments"][0].update(type="SWAP"), "type must be"),
        (lambda d: d["instruments"][3].update(frequency=True), "frequency"),
        (lambda d: d["instruments"][0].update(rate="0,061"), "decimal"),
        (lambda d: d.update(instruments="no"), "list of objects"),
    ],
)
def test_quotes_file_is_parsed_strictly(mutate, msg):
    from bondforge.market.bootstrap import parse_bootstrap_input

    d = json.loads(QUOTES.read_text())
    mutate(d)
    with pytest.raises(ValidationError, match=msg):
        parse_bootstrap_input(d)


def test_cli_reports_a_typed_error_and_writes_nothing_for_bad_quotes(tmp_path, capsys):
    from bondforge.cli import main

    d = json.loads(QUOTES.read_text())
    d["instruments"].append(dict(d["instruments"][0]))  # duplicate maturity
    q = tmp_path / "q.json"
    q.write_text(json.dumps(d))
    assert main(["bootstrap", "--quotes", str(q), "--market-out", str(tmp_path / "m.json")]) == 2
    assert "error [ValidationError]" in capsys.readouterr().err and not (tmp_path / "m.json").exists()
