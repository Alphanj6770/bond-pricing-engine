"""`evaluate-all`: the general evaluator with a completion manifest (end-phase E06)."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from test_hardening import CALS, market_doc, sheet, zero_sheet

from bondforge.cli import main

ROOT = Path(__file__).resolve().parents[2]
UNSEEN = ROOT / "tests" / "fixtures" / "unseen_zero"


def run(tmp_path, out, extra=(), bonds=None, calendars=None, market=None):
    return main(
        [
            "evaluate-all",
            "--bonds", str(bonds or UNSEEN / "bonds.json"),
            "--calendars", str(calendars or UNSEEN / "calendars.json"),
            "--market", str(market or UNSEEN / "market.json"),
            "--out", str(out),
            *extra,
        ]
    )  # fmt: skip


def manifest(out):
    return json.loads((Path(out) / "manifest.json").read_text())


def irregular_inputs(tmp_path):
    """A wholly unseen portfolio: a zero and an irregular long-first-coupon bond, nothing from the sample data."""
    bonds = [
        zero_sheet("NEW-ZERO", maturity_date="2027-12-15"),
        sheet(
            "NEW-IRREG",
            issue_date="2026-10-01",
            accrual_start_date="2026-10-01",
            first_coupon_date="2027-06-15",
            maturity_date="2030-12-15",
            coupon_rate="0.0625",
            day_count="ACT_ACT_ICMA",
            coupon_frequency=2,
        ),
    ]
    paths = {}
    for name, doc in (
        ("bonds", {"schema_version": 1, "bonds": bonds}),
        ("calendars", CALS),
        ("market", market_doc()),
    ):
        paths[name] = tmp_path / f"{name}.json"
        paths[name].write_text(json.dumps(doc))
    return paths


def test_unseen_zero_coupon_is_priced_to_the_hand_calculated_amount(tmp_path):
    out = tmp_path / "o"
    assert run(tmp_path, out) == 0
    prices = json.loads((out / "prices.json").read_text())
    assert [p["dirty_amount"] for p in prices] == [950.0] and prices[0]["clean_price_per_100"] == pytest.approx(95.0)
    m = manifest(out)
    assert m["result"] == "COMPLETE" and m["deterministic"]["exit_status"] == 0
    st = m["deterministic"]["stages"]
    assert [st[s]["status"] for s in ("load", "price", "verify", "risk", "explain")] == ["OK"] * 5
    assert st["analytics"]["status"] == st["elasticity"]["status"] == "NOT_RUN"
    assert "no --demand" in st["elasticity"]["reason"]


def test_manifest_inventories_every_artifact_with_correct_hashes(tmp_path):
    out = tmp_path / "o"
    assert run(tmp_path, out) == 0
    m = manifest(out)
    files = {p.name for p in out.iterdir()} - {"manifest.json"}
    assert files == set(m["deterministic"]["artifacts"])  # nothing unlisted, no temp files left behind
    for name, digest in m["deterministic"]["artifacts"].items():
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == digest
    for name, info in m["deterministic"]["inputs"].items():
        assert hashlib.sha256((UNSEEN / f"{name}.json").read_bytes()).hexdigest() == info["sha256"]
    json.loads((out / "manifest.json").read_text())  # strict-parseable
    assert "elapsed_seconds" in m["run_metadata"] and "elapsed_seconds" not in m["deterministic"]


def test_deterministic_block_is_identical_across_runs_and_changes_with_the_inputs(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    assert run(tmp_path, a) == 0 and run(tmp_path, b) == 0
    ma, mb = manifest(a), manifest(b)
    assert ma["deterministic"] == mb["deterministic"]
    assert ma["deterministic_digest_sha256"] == mb["deterministic_digest_sha256"]
    assert ma["run_metadata"]["started_utc"] != "" and ma["run_metadata"] != {}
    c = tmp_path / "c"
    assert run(tmp_path, c, ("--shift-bp", "25")) == 0
    assert manifest(c)["deterministic_digest_sha256"] != ma["deterministic_digest_sha256"]


def test_irregular_unseen_bond_without_any_fixture_ids(tmp_path):
    p = irregular_inputs(tmp_path)
    out = tmp_path / "o"
    assert run(tmp_path, out, bonds=p["bonds"], calendars=p["calendars"], market=p["market"]) == 0
    names = {x.name for x in out.iterdir()}
    assert "explain_NEW-ZERO.txt" in names  # first resolved bond, chosen automatically
    out2 = tmp_path / "o2"
    assert run(tmp_path, out2, ("--explain-bond", "NEW-IRREG"), p["bonds"], p["calendars"], p["market"]) == 0
    assert "explain_NEW-IRREG.txt" in {x.name for x in out2.iterdir()}
    assert manifest(out2)["deterministic"]["stages"]["explain"]["selected"] == "explicit"


def test_unknown_explain_bond_fails_the_run_but_keeps_the_other_artifacts(tmp_path):
    out = tmp_path / "o"
    assert run(tmp_path, out, ("--explain-bond", "NOPE")) == 1
    m = manifest(out)
    assert m["result"] == "FAILED" and m["deterministic"]["stages"]["explain"]["status"] == "FAILED"
    assert (out / "prices.json").exists()


def test_rejected_rows_are_a_warning_by_default_and_a_failure_under_strict(tmp_path):
    p = irregular_inputs(tmp_path)
    doc = json.loads(p["bonds"].read_text())
    doc["bonds"].append(sheet("BROKEN", day_count="NOT-A-DAYCOUNT"))
    p["bonds"].write_text(json.dumps(doc))
    kw = dict(bonds=p["bonds"], calendars=p["calendars"], market=p["market"])
    soft, hard = tmp_path / "soft", tmp_path / "hard"
    assert run(tmp_path, soft, **kw) == 0
    ms = manifest(soft)["deterministic"]
    assert ms["counts"] == {"rows": 3, "rejected_before_pricing": 1, "priced": 2, "not_priced": 1}
    assert ms["warnings"] and "BROKEN" in ms["warnings"][0]
    assert run(tmp_path, hard, ("--strict",), **kw) == 1
    mh = manifest(hard)
    assert mh["result"] == "FAILED" and any("BROKEN" in x for x in mh["deterministic"]["problems"])


def test_nothing_priceable_fails_and_skips_the_rest(tmp_path):
    p = irregular_inputs(tmp_path)
    p["bonds"].write_text(json.dumps({"schema_version": 1, "bonds": [sheet("X", day_count="BAD")]}))
    out = tmp_path / "o"
    assert run(tmp_path, out, bonds=p["bonds"], calendars=p["calendars"], market=p["market"]) == 1
    st = manifest(out)["deterministic"]["stages"]
    assert st["price"]["status"] == "FAILED" and st["verify"]["status"] == "NOT_RUN"


def test_empty_portfolio_is_not_a_success(tmp_path):
    p = irregular_inputs(tmp_path)
    p["bonds"].write_text(json.dumps({"schema_version": 1, "bonds": []}))
    out = tmp_path / "o"
    assert run(tmp_path, out, bonds=p["bonds"], calendars=p["calendars"], market=p["market"]) == 1
    assert manifest(out)["result"] == "FAILED"


def test_existing_nonempty_output_directory_is_refused_and_untouched(tmp_path, capsys):
    out = tmp_path / "precious"
    out.mkdir()
    (out / "keep.txt").write_text("mine")
    assert run(tmp_path, out) == 2
    assert "not empty" in capsys.readouterr().err
    assert [p.name for p in out.iterdir()] == ["keep.txt"] and (out / "keep.txt").read_text() == "mine"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert run(tmp_path, empty) == 0  # an empty existing directory is fine


def test_output_path_that_is_a_file_is_refused(tmp_path, capsys):
    f = tmp_path / "file"
    f.write_text("x")
    assert run(tmp_path, f) == 2 and f.read_text() == "x"


def test_missing_or_malformed_mandatory_input_exits_2_and_writes_nothing(tmp_path, capsys):
    out = tmp_path / "o"
    assert run(tmp_path, out, bonds=tmp_path / "nope.json") == 2
    assert not out.exists()
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert run(tmp_path, out, bonds=bad) == 2
    assert "error [" in capsys.readouterr().err


def test_inputs_are_not_modified_and_work_when_read_only(tmp_path):
    src = tmp_path / "in"
    shutil.copytree(UNSEEN, src)
    before = {p.name: p.read_bytes() for p in src.iterdir()}
    for p in src.iterdir():
        p.chmod(0o444)
    src.chmod(0o555)
    try:
        assert (
            run(
                tmp_path,
                tmp_path / "o",
                bonds=src / "bonds.json",
                calendars=src / "calendars.json",
                market=src / "market.json",
            )
            == 0
        )
    finally:
        src.chmod(0o755)
    assert {p.name: p.read_bytes() for p in src.iterdir()} == before


def test_path_with_spaces_works(tmp_path):
    d = tmp_path / "dir with spaces"
    d.mkdir()
    assert run(tmp_path, d / "out dir") == 0


def test_demand_and_quotes_stages_run_when_supplied(tmp_path):
    out = tmp_path / "o"
    sd = ROOT / "sample_data"
    code = main(
        [
            "evaluate-all", "--bonds", str(sd / "bonds.json"), "--calendars", str(sd / "calendars.json"),
            "--market", str(sd / "market.json"), "--out", str(out), "--quotes", str(sd / "quotes.csv"),
            "--demand", str(sd / "demand.csv"), "--controls", "market_rate,liquidity_score",
        ]
    )  # fmt: skip
    assert code == 0
    st = manifest(out)["deterministic"]["stages"]
    assert st["analytics"]["status"] == st["elasticity"]["status"] == "OK"
    assert {"analytics.json", "key_rates.csv", "elasticity.json"} <= set(manifest(out)["deterministic"]["artifacts"])


def test_bad_demand_input_fails_only_that_stage(tmp_path):
    bad = tmp_path / "demand.csv"
    bad.write_text("observation_id,bond_id\n1,A\n")
    out = tmp_path / "o"
    assert run(tmp_path, out, ("--demand", str(bad))) == 1
    m = manifest(out)
    assert m["deterministic"]["stages"]["elasticity"]["status"] == "FAILED"
    assert m["deterministic"]["stages"]["price"]["status"] == "OK"


def test_demand_options_without_a_demand_file_are_refused(tmp_path, capsys):
    assert run(tmp_path, tmp_path / "o", ("--controls", "x")) == 2
    assert not (tmp_path / "o").exists()


def test_engine_agreement_scalar_batch_reference(tmp_path):
    amounts = {}
    for e in ("scalar", "batch", "reference"):
        out = tmp_path / e
        assert run(tmp_path, out, ("--engine", e)) == 0
        amounts[e] = float(json.loads((out / "prices.json").read_text())[0]["dirty_amount"])
    assert amounts["scalar"] == pytest.approx(amounts["batch"]) == pytest.approx(amounts["reference"]) == 950.0


# ---- completion marker and the artifact checker (E02/E06) -----------------------------------------------------------


def _checker():
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import check_run_artifacts as chk

    return chk


def test_checker_accepts_a_complete_run_and_flags_every_kind_of_damage(tmp_path):
    chk = _checker()
    out = tmp_path / "o"
    assert run(tmp_path, out) == 0
    assert chk.check_manifest(out) == []
    (out / "stray.txt").write_text("x")
    assert any("not in the manifest" in b for b in chk.check_manifest(out))
    (out / "stray.txt").unlink()
    original = (out / "prices.csv").read_text()
    (out / "prices.csv").write_text(original + "tampered\n")
    assert any("changed since" in b for b in chk.check_manifest(out))
    (out / "prices.csv").write_text(original)
    (out / "risk.csv").unlink()
    assert any("missing" in b for b in chk.check_manifest(out))
    m = json.loads((out / "manifest.json").read_text())
    m["result"] = "FAILED"
    (out / "manifest.json").write_text(json.dumps(m))
    assert chk.check_manifest(out)
    (out / "manifest.json").unlink()
    assert any("interrupted" in b for b in chk.check_manifest(out))


def test_checker_rejects_a_manifest_whose_content_was_edited(tmp_path):
    chk = _checker()
    out = tmp_path / "o"
    assert run(tmp_path, out) == 0
    m = json.loads((out / "manifest.json").read_text())
    m["deterministic"]["counts"]["priced"] = 99
    (out / "manifest.json").write_text(json.dumps(m))
    assert any("digest" in b for b in chk.check_manifest(out))


def test_a_failed_run_is_never_accepted_as_complete(tmp_path):
    chk = _checker()
    out = tmp_path / "o"
    assert run(tmp_path, out, ("--explain-bond", "NOPE")) == 1
    assert chk.check_manifest(out)


def test_unreadable_input_is_a_typed_error_not_a_traceback(tmp_path, capsys):
    import os

    if os.geteuid() == 0:
        pytest.skip("root ignores file permissions")
    p = irregular_inputs(tmp_path)
    p["market"].chmod(0o000)
    try:
        assert run(tmp_path, tmp_path / "o", bonds=p["bonds"], calendars=p["calendars"], market=p["market"]) == 2
    finally:
        p["market"].chmod(0o644)
    assert "error [" in capsys.readouterr().err


def test_duplicate_bond_ids_reject_every_duplicate_row_but_not_the_others(tmp_path):
    p = irregular_inputs(tmp_path)
    doc = json.loads(p["bonds"].read_text())
    doc["bonds"].append(dict(doc["bonds"][0]))  # NEW-ZERO twice
    p["bonds"].write_text(json.dumps(doc))
    out = tmp_path / "o"
    assert run(tmp_path, out, bonds=p["bonds"], calendars=p["calendars"], market=p["market"]) == 0
    st = {r["bond_id"]: r["status"] for r in json.loads((out / "prices.json").read_text())}
    prices = json.loads((out / "prices.json").read_text())
    assert [r["status"] for r in prices] == ["ERROR", "OK", "ERROR"] and st["NEW-IRREG"] == "OK"
    assert all(r["error_type"] == "ValidationError" for r in prices if r["status"] == "ERROR")


def test_makefile_targets_are_wired_without_running_docker():
    import shutil
    import subprocess

    if shutil.which("make") is None:
        pytest.skip("make not installed")
    for target in ("evaluate", "evaluate-fresh", "evaluate-all", "build", "run"):
        r = subprocess.run(
            ["make", "-n", target, "IN=examples/valid/zero_coupon"], cwd=ROOT, capture_output=True, text=True
        )
        assert r.returncode == 0, (target, r.stderr)
    build = subprocess.run(["make", "-n", "build"], cwd=ROOT, capture_output=True, text=True).stdout
    assert "--build-arg SOURCE_REV=" in build
    fresh = subprocess.run(["make", "-n", "evaluate-fresh"], cwd=ROOT, capture_output=True, text=True).stdout
    assert fresh.index("docker build") < fresh.index("evaluate")  # rebuilds before evaluating


# ---- image freshness is checked identically by evaluate and evaluate-all (a fake `docker` on PATH, no daemon needed) ----------

SHIM = """#!/bin/sh
echo "$@" >> "$SHIM_LOG"
case "$1 $2" in
  "image inspect")
    case "$*" in
      *source_rev*) echo "$SHIM_LABEL"; exit 0 ;;
    esac
    if [ -n "$SHIM_MISSING" ] && [ ! -f "$SHIM_BUILT" ]; then exit 1; fi
    exit 0 ;;
esac
case "$1" in
  build) touch "$SHIM_BUILT"; exit 0 ;;
  run) exit 0 ;;
esac
exit 0
"""


def _make(tmp_path, target, label, extra_env=None, extra_args=()):
    import os
    import shutil
    import subprocess

    if shutil.which("make") is None:
        pytest.skip("make not installed")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    docker = bin_dir / "docker"
    docker.write_text(SHIM)
    docker.chmod(0o755)
    log = tmp_path / "docker.log"
    log.write_text("")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "SHIM_LOG": str(log),
        "SHIM_LABEL": label,
        "SHIM_BUILT": str(tmp_path / "built"),
        **(extra_env or {}),
    }
    r = subprocess.run(
        ["make", "--no-print-directory", target, "IN=examples/valid/zero_coupon", f"OUT_ROOT={tmp_path / 'runs'}", *extra_args],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )  # fmt: skip
    return r, log.read_text().splitlines()


def _ran(calls, verb):
    return any(c.split()[0] == verb for c in calls)


def _rev():
    import shutil
    import subprocess

    if shutil.which("make") is None or not (ROOT / "Makefile").exists():
        pytest.skip("make/Makefile are not in the container image")
    return subprocess.run(
        ["make", "--no-print-directory", "print-rev"], cwd=ROOT, capture_output=True, text=True
    ).stdout.strip()


@pytest.mark.parametrize("target", ["evaluate", "evaluate-all"])
def test_a_stale_image_is_refused_by_both_evaluate_targets(tmp_path, target):
    r, calls = _make(tmp_path, target, label="0000-some-older-revision")
    assert r.returncode != 0 and "refusing to evaluate" in r.stderr and "obsolete code" in r.stderr
    assert not _ran(calls, "run")  # nothing was executed on the old image


@pytest.mark.parametrize("target", ["evaluate", "evaluate-all"])
def test_allow_stale_runs_with_a_warning(tmp_path, target):
    r, calls = _make(tmp_path, target, label="old", extra_args=("ALLOW_STALE=1",))
    assert r.returncode == 0 and "continuing because ALLOW_STALE=1" in r.stderr and _ran(calls, "run")


@pytest.mark.parametrize("target", ["evaluate", "evaluate-all"])
def test_a_matching_image_runs(tmp_path, target):
    r, calls = _make(tmp_path, target, label=_rev())
    assert r.returncode == 0 and _ran(calls, "run") and "obsolete" not in r.stderr


@pytest.mark.parametrize("target", ["evaluate", "evaluate-all"])
def test_a_missing_image_is_built_first(tmp_path, target):
    r, calls = _make(tmp_path, target, label=_rev(), extra_env={"SHIM_MISSING": "1"})
    assert r.returncode == 0 and _ran(calls, "build") and _ran(calls, "run")
    assert [c.split()[0] for c in calls].index("build") < [c.split()[0] for c in calls].index("run")
    assert any("--build-arg SOURCE_REV=" in c for c in calls if c.startswith("build"))
