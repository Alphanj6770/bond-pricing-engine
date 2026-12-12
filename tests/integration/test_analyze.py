"""`bondforge analyze`: YTM, Z-spread and key-rate report on the sample portfolio and on hostile quote files."""

from __future__ import annotations

import csv
import json

import pytest

from bondforge.analyze import analyze_rows, load_quotes
from bondforge.cli import main
from bondforge.demo import load_inputs
from bondforge.errors import ValidationError
from bondforge.pipeline import compile_rows, resolve_rows

INPUTS = ["--bonds", "sample_data/bonds.json", "--calendars", "sample_data/calendars.json"]
INPUTS += ["--market", "sample_data/market.json"]


@pytest.fixture(scope="module")
def resolved():
    specs, cals, market = load_inputs("sample_data/bonds.json", "sample_data/calendars.json", "sample_data/market.json")
    return resolve_rows(compile_rows(specs, cals), market), market


def test_sample_quotes_recover_their_generating_spreads(resolved):
    rows, market = resolved
    quotes = load_quotes("sample_data/quotes.csv")
    with open("sample_data/quotes.csv", newline="") as fh:
        true_bp = {r["bond_id"]: float(r["source"].rsplit("_", 1)[1].removesuffix("bp")) for r in csv.DictReader(fh)}
    rep = analyze_rows(rows, market, quotes)
    assert rep["n_rows"] == 25 and rep["n_ok"] == 21 and rep["n_quoted"] == 21 and rep["unmatched_quotes"] == []
    for r in rep["rows"]:
        if r["status"] != "OK":
            continue
        # quotes are rounded to 1e-4 per 100, so the spread is recovered to well under 1 bp (short bonds are noisier)
        assert r["z_spread_bp"] == pytest.approx(true_bp[r["bond_id"]], abs=1.0), r["bond_id"]
        assert r["krd_sum"] == pytest.approx(r["curve_duration"], rel=1e-12)
        assert r["risk_basis"].startswith("market")


def test_rows_keep_input_order_and_typed_errors(resolved):
    rows, market = resolved
    rep = analyze_rows(rows, market)
    ids = [r.contract.spec.bond_id if hasattr(r, "contract") else r.bond_id for r in rows]
    assert [r["bond_id"] for r in rep["rows"]] == ids
    errs = {r["bond_id"]: r["error_type"] for r in rep["rows"] if r["status"] == "ERROR"}
    assert errs["X-FLOATING"] == "UnsupportedConventionError"
    assert all("z_spread_bp" not in r for r in rep["rows"])  # no quotes -> no spread, risk on the model curve


def test_portfolio_ladder_adds_only_same_curve_nodes(resolved):
    rows, market = resolved
    rep = analyze_rows(rows, market)
    total = {}
    for r in rep["rows"]:
        for k in r.get("key_rates", ()):
            total[(r["curve_id"], k["node_date"])] = total.get((r["curve_id"], k["node_date"]), 0.0) + k["kr_dv01"]
    got = {(x["curve_id"], x["node_date"]): x["kr_dv01"] for x in rep["portfolio_kr_dv01"]}
    assert got.keys() == total.keys()
    for key, v in total.items():
        assert got[key] == pytest.approx(v, rel=1e-15)


def test_unreachable_quote_is_reported_on_its_row_only(resolved):
    rows, market = resolved
    rep = analyze_rows(rows, market, {"LONG-30Y": 1e-6, "ZC-2029": 80.0, "NOT-A-BOND": 99.0})
    by = {r["bond_id"]: r for r in rep["rows"]}
    assert "SpreadOutOfDomainError" in by["LONG-30Y"]["quote_error"]
    assert by["LONG-30Y"]["risk_basis"] == "model curve"
    assert by["ZC-2029"]["z_spread_bp"] > 0
    assert rep["unmatched_quotes"] == ["NOT-A-BOND"]


@pytest.mark.parametrize(
    "body",
    [
        "bond_id,price\nA,99\n",  # missing column
        "bond_id,clean_price_per_100\nA,99\nA,98\n",  # duplicate
        "bond_id,clean_price_per_100\nA,abc\n",
        "bond_id,clean_price_per_100\nA,-1\n",
        "bond_id,clean_price_per_100\nA,nan\n",
        "bond_id,clean_price_per_100\n,99\n",
    ],
)
def test_hostile_quote_files_are_validation_errors(tmp_path, body):
    f = tmp_path / "q.csv"
    f.write_text(body)
    with pytest.raises(ValidationError):
        load_quotes(f)


def test_missing_quote_file_is_validation_error(tmp_path):
    with pytest.raises(ValidationError):
        load_quotes(tmp_path / "nope.csv")


def test_cli_analyze_writes_all_outputs(tmp_path, capsys):
    out, c, k = tmp_path / "a.json", tmp_path / "a.csv", tmp_path / "kr.csv"
    code = main(
        ["analyze", *INPUTS, "--quotes", "sample_data/quotes.csv", "--output", str(out), "--csv", str(c)]
        + ["--key-rates-csv", str(k)]
    )
    assert code == 0
    rep = json.loads(out.read_text())
    assert rep["n_ok"] == 21
    assert len(c.read_text().splitlines()) == 26
    assert len(k.read_text().splitlines()) > 21
    assert "Z " in capsys.readouterr().out


def test_cli_analyze_strict_fails_on_rejected_rows(tmp_path):
    assert main(["analyze", *INPUTS, "--output", str(tmp_path / "a.json"), "--strict"]) == 1


def test_cli_analyze_bad_quotes_exit_2(tmp_path):
    q = tmp_path / "q.csv"
    q.write_text("bond_id,clean_price_per_100\nA,0\n")
    assert main(["analyze", *INPUTS, "--quotes", str(q), "--output", str(tmp_path / "a.json")]) == 2
