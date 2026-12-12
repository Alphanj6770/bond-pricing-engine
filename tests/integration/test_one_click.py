"""One-command / CLI / demo hardening (ONE_CLICK OC04-OC11): strict pricing on empty input, all-or-none elasticity
bridge flags, a demo that reconciles its final rows and fails cleanly on damaged inputs, fresh run directories,
and the mounted-input pricing contract (read-only inputs, fresh output)."""

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from bondforge import bench
from bondforge.cli import main

ROOT = Path(__file__).resolve().parents[2]
SD = ROOT / "sample_data"
ZERO = ROOT / "tests" / "fixtures" / "unseen_zero"
CALS = {"schema_version": 1, "calendars": [{"calendar_id": "WEEKEND_ONLY", "weekend_days": [5, 6]}]}


def _bond(bid, **kw):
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


MARKET = {
    "schema_version": 1,
    "snapshot_id": "s",
    "valuation_date": "2026-12-10",
    "curves": [
        {
            "curve_id": "C",
            "currency": "INR",
            "quote_type": "CONTINUOUS_ZERO_RATE",
            "nodes": [{"date": "2040-12-10", "value": "0.07"}],
        }
    ],
}


def inputs(tmp_path, bonds, market=MARKET):
    (tmp_path / "b.json").write_text(json.dumps({"schema_version": 1, "bonds": bonds}))
    (tmp_path / "c.json").write_text(json.dumps(CALS))
    (tmp_path / "m.json").write_text(json.dumps(market))
    return [
        "--bonds",
        str(tmp_path / "b.json"),
        "--calendars",
        str(tmp_path / "c.json"),
        "--market",
        str(tmp_path / "m.json"),
    ]


# ---- OC04: price --strict -------------------------------------------------------------------------------------------


def test_strict_price_fails_on_an_empty_portfolio_but_permissive_price_keeps_working(tmp_path, capsys):
    a = inputs(tmp_path, [])
    out = tmp_path / "o.json"
    assert main(["price", *a, "--output", str(out)]) == 0
    assert json.loads(out.read_text()) == []
    out.unlink()
    assert main(["price", *a, "--strict", "--output", str(out)]) == 1
    assert "no bond rows" in capsys.readouterr().err


def test_strict_price_all_unpriceable_and_mixed(tmp_path):
    out = tmp_path / "o.json"
    a = inputs(tmp_path, [_bond("X", curve_id="NOPE"), _bond("Y", notional="-1")])
    assert main(["price", *a, "--strict", "--output", str(out)]) == 1
    assert main(["price", *a, "--output", str(out)]) == 0  # permissive behaviour unchanged
    a = inputs(tmp_path, [_bond("GOOD"), _bond("BAD", curve_id="NOPE"), _bond("GOOD2", maturity_date="2030-06-01")])
    assert main(["price", *a, "--strict", "--output", str(out)]) == 1
    rows = json.loads(out.read_text())
    assert [r["bond_id"] for r in rows] == ["GOOD", "BAD", "GOOD2"]  # input order, typed per-row errors
    assert [r["status"] == "OK" for r in rows] == [True, False, True]
    assert rows[1]["error_type"] == "CurveDomainError"


@pytest.mark.parametrize("engine", ["scalar", "batch", "reference"])
def test_strict_price_all_good_exits_zero_on_every_engine(tmp_path, engine):
    a = inputs(tmp_path, [_bond("A"), _bond("B", maturity_date="2031-06-01")])
    assert main(["price", *a, "--strict", "--engine", engine, "--output", str(tmp_path / "o.json")]) == 0


def test_malformed_input_is_a_structural_error_not_a_traceback(tmp_path, capsys):
    a = inputs(tmp_path, [_bond("A")])
    (tmp_path / "b.json").write_text('{"schema_version": 1, "bonds": [}')
    assert main(["price", *a, "--strict", "--output", str(tmp_path / "o.json")]) == 2
    assert "error [ValidationError]" in capsys.readouterr().err


# ---- OC08: elasticity bridge flags are all-or-none ------------------------------------------------------------------


@pytest.mark.parametrize(
    "given",
    [("bonds",), ("calendars",), ("market",), ("bonds", "calendars"), ("bonds", "market"), ("calendars", "market")],
)
def test_partial_elasticity_bridge_flags_are_rejected_before_fitting(tmp_path, capsys, given):
    a = inputs(tmp_path, [_bond("A")])
    pairs = dict(zip(("bonds", "calendars", "market"), (a[1], a[3], a[5]), strict=True))
    flags = [x for k in given for x in (f"--{k}", pairs[k])]
    out = tmp_path / "el.json"
    assert (
        main(
            ["elasticity", "--input", str(SD / "demand.csv"), "--controls", "market_rate", "--output", str(out), *flags]
        )
        == 2
    )
    err = capsys.readouterr().err
    assert "all three" in err and not out.exists()


def test_elasticity_with_no_flags_or_all_three_still_works(tmp_path):
    base = ["elasticity", "--input", str(SD / "demand.csv"), "--controls", "market_rate,liquidity_score"]
    assert main([*base, "--output", str(tmp_path / "a.json")]) == 0
    full = [
        "--bonds",
        str(SD / "bonds.json"),
        "--calendars",
        str(SD / "calendars.json"),
        "--market",
        str(SD / "market.json"),
    ]
    assert main([*base, "--output", str(tmp_path / "b.json"), *full]) == 0
    assert json.loads((tmp_path / "b.json").read_text())["rate_bridge"]


# ---- OC06/OC07: the bundled demo reconciles its final rows and fails cleanly ------------------------------------------


@pytest.fixture
def quick_bench(monkeypatch):
    real = bench.run_workload
    monkeypatch.setattr(bench, "run_workload", lambda n, *a, **k: real(300, *a, **k))


def sample_copy(tmp_path):
    d = tmp_path / "sample"
    shutil.copytree(SD, d)
    return d


def run_demo_cli(data, out, capsys):
    code = main(["demo", "--data", str(data), "--out", str(out)])
    cap = capsys.readouterr()
    return code, cap.out + cap.err


def test_demo_on_the_bundled_sample_reconciles_21_priced_and_4_expected_rejections(tmp_path, capsys, quick_bench):
    code, text = run_demo_cli(SD, tmp_path / "o", capsys)
    assert code == 0 and "unexpected failures: 0" in text
    rows = json.loads((tmp_path / "o" / "prices.json").read_text())
    assert len(rows) == 25 and sum(r["status"] == "OK" for r in rows) == 21
    sys.path.insert(0, str(ROOT / "scripts"))
    import check_run_artifacts as chk

    assert chk.check_demo(tmp_path / "o", None) == []


def _mutate(tmp_path, name, fn):
    d = sample_copy(tmp_path)
    p = d / name
    obj = json.loads(p.read_text())
    fn(obj)
    p.write_text(json.dumps(obj))
    return d


DAMAGE = {
    "empty-bonds": ("bonds.json", lambda o: o.update(bonds=[])),
    "all-invalid": ("bonds.json", lambda o: [b.update(notional="-1") for b in o["bonds"]]),
    "unexpected-reject": ("bonds.json", lambda o: o["bonds"][0].update(curve_id="NO-SUCH-CURVE")),
    "expected-reject-fixed": ("expected_invalid.json", lambda o: o.update({"EXTRA-ID": "ValidationError"})),
    "wrong-expected-type": ("expected_invalid.json", lambda o: o.update({k: "SettlementError" for k in list(o)[:1]})),
    "no-trace-bond": (
        "bonds.json",
        lambda o: o.update(bonds=[b for b in o["bonds"] if b["bond_id"] != "CORP-LONGSTUB"]),
    ),
    "missing-curve-in-market": ("market.json", lambda o: o.update(curves=o["curves"][:1])),
}


@pytest.mark.parametrize("name", sorted(DAMAGE))
def test_damaged_demo_inputs_fail_with_a_diagnostic_never_a_traceback(tmp_path, capsys, quick_bench, name):
    fname, fn = DAMAGE[name]
    d = _mutate(tmp_path, fname, fn)
    out = tmp_path / "o"
    code, text = run_demo_cli(d, out, capsys)  # an uncaught IndexError/StopIteration would raise here
    assert code != 0, text
    assert "FAILED" in text or "error [" in text, text
    assert "Traceback" not in text


@pytest.mark.parametrize(
    "missing", ["bonds.json", "market.json", "calendars.json", "expected_invalid.json", "demand.csv"]
)
def test_missing_demo_input_file_is_a_clean_failure(tmp_path, capsys, quick_bench, missing):
    d = sample_copy(tmp_path)
    (d / missing).unlink()
    code, text = run_demo_cli(d, tmp_path / "o", capsys)
    assert code != 0 and "Traceback" not in text


def test_demo_does_not_report_success_if_the_verifier_is_not_pass(tmp_path, capsys, quick_bench, monkeypatch):
    from bondforge import demo

    monkeypatch.setattr(demo, "overall_outcome", lambda checks: "INCOMPLETE")
    code, text = run_demo_cli(SD, tmp_path / "o", capsys)
    assert code != 0 and "INCOMPLETE" in text


def test_demo_with_a_damaged_demand_file_keeps_the_valid_partial_evidence(tmp_path, capsys, quick_bench):
    d = sample_copy(tmp_path)
    (d / "demand.csv").write_text("observation_id,bond_id\n1,X\n")
    code, text = run_demo_cli(d, tmp_path / "o", capsys)
    assert code != 0 and "FAILED" in text
    assert (tmp_path / "o" / "prices.json").exists() and (tmp_path / "o" / "verify.json").exists()


# ---- OC09: fresh run directories and protected evidence -------------------------------------------------------------


def test_new_run_dir_is_fresh_absolute_and_handles_spaces(tmp_path):
    root = tmp_path / "path with spaces" / "runs"
    outs = [
        subprocess.run(
            [str(ROOT / "scripts" / "new_run_dir.sh"), str(root), "demo"], capture_output=True, text=True, check=True
        ).stdout.strip()
        for _ in range(3)
    ]
    assert len(set(outs)) == 3
    for o in outs:
        assert os.path.isabs(o) and Path(o).is_dir() and not any(Path(o).iterdir()) and " " in o
        assert Path(o).parent == root.resolve()


@pytest.mark.skipif(
    shutil.which("make") is None or not (ROOT / "Makefile").exists(),
    reason="make/Makefile are not in the container image",
)
def test_make_clean_never_deletes_tracked_evidence(tmp_path):
    work = tmp_path / "copy with spaces"
    (work / "results").mkdir(parents=True)
    shutil.copy(ROOT / "Makefile", work / "Makefile")
    tracked = ["benchmark.md", "benchmark.json", "montecarlo.md", "montecarlo.json", "oracle_matrix.csv", ".gitkeep"]
    generated = [
        "prices.json",
        "verify.json",
        "report.md",
        "cashflows.csv",
        "explain_CORP-LONGSTUB.txt",
        "benchmark_mini.json",
    ]
    for f in (*tracked, *generated):
        (work / "results" / f).write_text("x")
    (work / "runs" / "demo-1").mkdir(parents=True)
    (work / "runs" / "demo-1" / "prices.json").write_text("x")
    subprocess.run(["make", "-C", str(work), "clean"], check=True, capture_output=True)
    assert all((work / "results" / f).exists() for f in tracked)
    assert not any((work / "results" / f).exists() for f in generated)
    assert not (work / "runs").exists()


# ---- OC03: the mounted-input contract (read-only inputs, fresh output) --------------------------------------------------


def test_mounted_style_price_on_read_only_inputs_matches_the_analytic_zero_coupon(tmp_path):
    ro = tmp_path / "input"
    shutil.copytree(ZERO, ro)
    for p in ro.iterdir():
        p.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    ro.chmod(stat.S_IRUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP)
    out = tmp_path / "out"
    out.mkdir()
    try:
        r = subprocess.run(
            [
                sys.executable,
                "-m",
                "bondforge",
                "price",
                "--bonds",
                str(ro / "bonds.json"),
                "--calendars",
                str(ro / "calendars.json"),
                "--market",
                str(ro / "market.json"),
                "--engine",
                "batch",
                "--strict",
                "--output",
                str(out / "prices.json"),
                "--csv",
                str(out / "prices.csv"),
            ],
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, r.stderr
        sys.path.insert(0, str(ROOT / "scripts"))
        import check_run_artifacts as chk

        assert chk.check_custom(out) == []
    finally:
        ro.chmod(stat.S_IRWXU)


def test_failed_demo_leaves_a_marker_and_no_report_and_clears_a_previous_success(tmp_path, capsys, quick_bench):
    sys.path.insert(0, str(ROOT / "scripts"))
    import check_run_artifacts as chk

    out = tmp_path / "o"
    assert run_demo_cli(SD, out, capsys)[0] == 0 and chk.check_demo(out, None) == []
    d = _mutate(tmp_path, "bonds.json", lambda o: o["bonds"][0].update(curve_id="NO-SUCH-CURVE"))
    assert run_demo_cli(d, out, capsys)[0] == 1  # same directory reused
    assert (out / "DEMO_FAILED.txt").exists() and not (out / "report.md").exists()
    assert any("DEMO_FAILED" in m for m in chk.check_demo(out, None))


# ---- oneclickreview.md: duplicate expected rejection, exact artifact checker ----------------------------------------------


def test_duplicate_expected_rejection_row_is_a_failed_demo(tmp_path, capsys, quick_bench):
    d = sample_copy(tmp_path)
    obj = json.loads((d / "bonds.json").read_text())
    obj["bonds"].append(dict(next(b for b in obj["bonds"] if b["bond_id"] == "X-COUPON-UNIT")))  # sidecar unchanged
    (d / "bonds.json").write_text(json.dumps(obj))
    code, text = run_demo_cli(d, tmp_path / "o", capsys)
    assert code == 1
    assert "X-COUPON-UNIT was rejected 2 times" in text and "exactly one rejected row" in text
    assert (tmp_path / "o" / "DEMO_FAILED.txt").exists() and not (tmp_path / "o" / "report.md").exists()
    assert "rejected exactly as expected" not in text


def test_reconcile_rows_compares_multisets_of_id_and_error_type():
    from bondforge.demo import reconcile_rows

    row = {"bond_id": "X", "status": "ERROR", "error_type": "ValidationError"}
    ok = {"bond_id": "A", "status": "OK"}
    spec = type("S", (), {"bond_id": "A"})()
    xs = [type("F", (), {"bond_id": "X"})()]
    # one rejected row vs one expectation: fine; two vs one: not
    assert reconcile_rows([spec, *xs], [ok, row], {"X": "ValidationError"}) == []
    assert any("2 times" in m for m in reconcile_rows([spec, *xs, *xs], [ok, row, dict(row)], {"X": "ValidationError"}))
    assert reconcile_rows([spec, *xs], [ok, row], {"X": "SettlementError"})  # wrong type
    assert reconcile_rows([spec], [ok], {"X": "ValidationError"})  # expected rejection missing


def test_verifier_rows_check_keeps_multiplicity(tmp_path):
    from bondforge.io import parse_bonds, parse_calendars, parse_market
    from bondforge.market.curve import compile_market
    from bondforge.pipeline import compile_rows, resolve_rows
    from bondforge.verify import run_verification

    bad = _bond("BAD", notional="-1")
    rows = parse_bonds({"schema_version": 1, "bonds": [_bond("GOOD"), bad, dict(bad, bond_id="BAD2")]})
    m = compile_market(parse_market(MARKET))
    res = resolve_rows(compile_rows(rows, parse_calendars(CALS)), m)
    only = {c.check_id: c for c in run_verification(res, m, {}, expected_rejected={"BAD", "BAD2"})}
    assert only["ROWS"].status == "PASS"
    # the same id listed twice among the rejections is a different multiset from one expectation
    from bondforge.models import RowFailure

    dup = [*res, RowFailure(3, "BAD", res[1].error)]
    assert {c.check_id: c for c in run_verification(dup, m, {}, expected_rejected={"BAD", "BAD2"})}[
        "ROWS"
    ].status == "FAIL"


def _chk():
    sys.path.insert(0, str(ROOT / "scripts"))
    import check_run_artifacts as chk

    return chk


@pytest.fixture
def good_run(tmp_path, capsys, quick_bench):
    out = tmp_path / "run"
    code, text = run_demo_cli(SD, out, capsys)
    assert code == 0
    log = tmp_path / "demo.log"
    log.write_text(text + f"demo artifacts written to: {out}\n")
    return out, log


def test_checker_accepts_a_good_run_and_its_log(good_run):
    out, log = good_run
    assert _chk().check_demo(out, log) == []


@pytest.mark.parametrize(
    "tail",
    [
        "done in 1.0s; outputs in /out/ ; unexpected failures: 01",
        "done in 1.0s; outputs in /out/ ; unexpected failures: 0 extra",
        "done in 1.0s; outputs in /out/ ; unexpected failures: 3",
        "FAILED: 1 problem(s) in 1.0s",
    ],
)
def test_checker_requires_the_completion_line_to_end_exactly_in_zero(good_run, tmp_path, tail):
    out, _ = good_run
    log = tmp_path / "bad.log"
    log.write_text("[1/7] load\n" + tail + "\n")
    assert _chk().check_demo(out, log)


def test_checker_rejects_a_missing_or_duplicated_completion_line(good_run, tmp_path):
    out, _ = good_run
    line = "done in 1.0s; outputs in /out/ ; unexpected failures: 0\n"
    for text in ("no completion here\n", line + line):
        log = tmp_path / "x.log"
        log.write_text(text)
        assert _chk().check_demo(out, log)


def _tamper(out, fn):
    p = out / "verify.json"
    v = json.loads(p.read_text())
    fn(v)
    p.write_text(json.dumps(v))
    return _chk().check_demo(out, None)


def test_checker_rejects_a_pass_envelope_with_no_checks(good_run):
    out, _ = good_run
    assert _tamper(out, lambda v: v.update(checks=[], **{"pass": 0}))


def test_checker_rejects_inconsistent_counts_and_missing_mandatory_checks(good_run):
    out, _ = good_run
    original = (out / "verify.json").read_text()
    assert any("pass=" in m for m in _tamper(out, lambda v: v.update(**{"pass": v["pass"] + 1})))
    (out / "verify.json").write_text(original)
    drop = lambda e: e.update(checks=[c for c in e["checks"] if c["check_id"] != "I15"])  # noqa: E731
    assert any("mandatory" in m for m in _tamper(out, drop))
    (out / "verify.json").write_text(original)
    assert _chk().check_demo(out, None) == []


def test_checker_takes_the_mandatory_policy_from_the_production_verifier(good_run, monkeypatch):
    import bondforge.verify as vmod

    out, _ = good_run
    monkeypatch.setattr(vmod, "MANDATORY", (*vmod.MANDATORY, "I99"))
    assert any("I99" in m for m in _chk().check_demo(out, None))


def test_checker_rejects_a_failure_marker_and_wrong_row_counts(good_run):
    out, _ = good_run
    (out / "DEMO_FAILED.txt").write_text("boom\n")
    assert any("DEMO_FAILED" in m for m in _chk().check_demo(out, None))
    (out / "DEMO_FAILED.txt").unlink()
    rows = json.loads((out / "prices.json").read_text())
    (out / "prices.json").write_text(json.dumps(rows[:-1]))
    assert any("25" in m for m in _chk().check_demo(out, None))


def test_custom_checker_rejects_wrong_amounts(tmp_path):
    out = tmp_path
    row = {
        "bond_id": "UNSEEN-ZERO-001",
        "status": "OK",
        "accrued_amount": 0.0,
        "clean_amount": 951.0,
        "dirty_amount": 950.0,
        "clean_price_per_100": 95.0,
        "dirty_price_per_100": 95.0,
    }
    (out / "prices.json").write_text(json.dumps([row]))
    (out / "prices.csv").write_text("h\nUNSEEN-ZERO-001,OK\n")
    assert any("clean_amount" in m for m in _chk().check_custom(out))


@pytest.mark.skipif(not (ROOT / ".github" / "workflows" / "ci.yml").exists(), reason="workflow is not in the image")
def test_cold_run_workflow_asserts_image_reuse_and_records_platform():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "{{.Os}}/{{.Architecture}}" in text and "image_platform=" in text
    assert 'test "$before" = "$after"' in text  # image reuse is a failing assertion, not just a recorded value
    assert "evaluate_reused_image=" in text
    assert "uname -m" in text and "docker run --rm --network none" in text  # artifacts are checked in the image
