"""Validate the artifacts of ONE fresh run directory (used by CI and by `make` rehearsals).

    python scripts/check_run_artifacts.py demo   RUN_DIR [--log LOG]
    python scripts/check_run_artifacts.py custom RUN_DIR
    python scripts/check_run_artifacts.py manifest RUN_DIR      (an `evaluate-all` run: manifest.json is the completion marker)

Exit 0 only if every check holds; each failure is printed. Reads files only; never writes.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

DEMO_FILES = (
    "prices.json prices.csv cashflows.csv risk.csv scenarios.csv verify.json elasticity.json "
    "explain_CORP-LONGSTUB.txt benchmark_mini.json report.md"
).split()
SAMPLE = Path(__file__).resolve().parent.parent / "sample_data"
TOL_ABS, TOL_REL = 1e-9, 1e-10  # the engine's declared per-100 parity tolerance


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= TOL_ABS + TOL_REL * abs(b)


def check_demo(run: Path, log: Path | None) -> list[str]:
    bad: list[str] = []
    if (run / "DEMO_FAILED.txt").exists():
        bad.append("DEMO_FAILED.txt is present: " + (run / "DEMO_FAILED.txt").read_text().strip().replace("\n", " | "))
    for f in DEMO_FILES:
        if not (run / f).is_file() or (run / f).stat().st_size == 0:
            bad.append(f"missing or empty artifact: {f}")
    if bad:
        return bad
    prices = json.loads((run / "prices.json").read_text())
    expected = json.loads((SAMPLE / "expected_invalid.json").read_text())
    ok = [p for p in prices if p["status"] == "OK"]
    rej = {p["bond_id"]: p.get("error_type") for p in prices if p["status"] != "OK"}
    if len(prices) != 25:
        bad.append(f"expected 25 price rows, found {len(prices)}")
    if len(ok) != 21:
        bad.append(f"expected 21 priced rows, found {len(ok)}")
    if rej != expected:
        bad.append(f"rejections {rej} != expected {expected}")
    bad += check_verification(json.loads((run / "verify.json").read_text()))
    if log is not None:
        bad += check_log(log.read_text(errors="replace"))
    return bad


DONE_LINE = re.compile(r"^done in \d+(\.\d+)?s; outputs in .+; unexpected failures: (\d+)$")


def check_log(text: str) -> list[str]:
    """Exactly one completion line, and it must END in 'unexpected failures: 0' (not '01', not a substring)."""
    lines = text.splitlines()
    done = [ln for ln in lines if ln.startswith("done in ")]
    bad: list[str] = []
    if len(done) != 1:
        bad.append(f"expected exactly one 'done in ...' completion line, found {len(done)}")
    elif not (m := DONE_LINE.match(done[0])) or m.group(2) != "0":
        bad.append(f"completion line does not end exactly in 'unexpected failures: 0': {done[0]!r}")
    if any(ln.startswith("FAILED:") for ln in lines):
        bad.append("demo log contains a FAILED: line")
    return bad


def check_verification(v: object) -> list[str]:
    """The verify.json envelope: PASS, non-empty, internally consistent, and every mandatory check PASSed.
    The mandatory-check policy comes from the production verifier, never from a copy kept here."""
    try:
        from bondforge.verify import MANDATORY
    except ImportError as e:  # run this script where bondforge is installed (the image, or the venv)
        return [f"cannot import the production verifier policy (bondforge.verify.MANDATORY): {e}"]
    if not isinstance(v, dict):
        return ["verify.json is not a JSON object"]
    checks = v.get("checks")
    if not isinstance(checks, list) or not checks or not all(isinstance(c, dict) for c in checks):
        return ["verify.json has no checks (an empty envelope proves nothing)"]
    bad: list[str] = []
    ids = [c.get("check_id") for c in checks]
    if len(set(ids)) != len(ids):
        bad.append("duplicate check ids in verify.json")
    status = [c.get("status") for c in checks]
    if any(s not in {"PASS", "FAIL", "NOT_RUN"} for s in status):
        bad.append("a check has an unknown status")
    counts = {"pass": status.count("PASS"), "fail": status.count("FAIL"), "not_run": status.count("NOT_RUN")}
    for k, n in counts.items():
        if v.get(k) != n or isinstance(v.get(k), bool):
            bad.append(f"envelope says {k}={v.get(k)!r} but the check rows give {n}")
    if v.get("outcome") != "PASS" or counts["fail"] != 0:
        bad.append(f"verification outcome {v.get('outcome')!r}, {counts['fail']} failed checks")
    passed = {c.get("check_id") for c in checks if c.get("status") == "PASS"}
    missing = [m for m in MANDATORY if m not in passed]
    if missing:
        bad.append(f"mandatory checks not PASS: {missing}")
    rows = [c for c in checks if c.get("check_id") == "ROWS"]
    if len(rows) != 1 or rows[0].get("status") != "PASS":
        bad.append("the expected-rejection (ROWS) check is missing or not PASS")
    return bad


def check_custom(run: Path) -> list[str]:
    bad: list[str] = []
    for f in ("prices.json", "prices.csv"):
        if not (run / f).is_file():
            return [f"missing artifact: {f}"]
    rows = json.loads((run / "prices.json").read_text())
    if len(rows) != 1 or rows[0]["status"] != "OK":
        return [f"expected exactly one priced row, got {rows}"]
    r = rows[0]
    for key, want in (
        ("accrued_amount", 0.0),
        ("clean_amount", 950.0),
        ("dirty_amount", 950.0),
        ("clean_price_per_100", 95.0),
        ("dirty_price_per_100", 95.0),
    ):
        if not _close(float(r[key]), want):
            bad.append(f"{key} = {r[key]} (expected {want})")
    csv_lines = (run / "prices.csv").read_text().strip().splitlines()
    if len(csv_lines) != 2 or "UNSEEN-ZERO-001,OK" not in csv_lines[1]:
        bad.append("prices.csv does not hold exactly the one OK row")
    return bad


def check_manifest(run: Path) -> list[str]:
    """An `evaluate-all` directory is complete only if manifest.json exists, says COMPLETE, its digest recomputes, and
    every listed artifact exists with the recorded sha256 (and no unlisted file is present)."""
    path = run / "manifest.json"
    if not path.is_file():
        return ["manifest.json is missing: the run was interrupted or never finished"]
    m = json.loads(path.read_text())
    bad: list[str] = []
    det = m.get("deterministic", {})
    if m.get("result") != "COMPLETE" or det.get("exit_status") != 0:
        bad.append(f"manifest result is {m.get('result')!r}, exit_status {det.get('exit_status')!r}")
    digest = hashlib.sha256(json.dumps(det, sort_keys=True).encode()).hexdigest()
    if digest != m.get("deterministic_digest_sha256"):
        bad.append("deterministic digest does not match the manifest content")
    listed = det.get("artifacts", {})
    for name, want in listed.items():
        f = run / name
        if not f.is_file():
            bad.append(f"listed artifact missing: {name}")
        elif hashlib.sha256(f.read_bytes()).hexdigest() != want:
            bad.append(f"artifact changed since the manifest was written: {name}")
    extra = {p.name for p in run.iterdir()} - set(listed) - {"manifest.json"}
    if extra:
        bad.append(f"files not in the manifest: {sorted(extra)}")
    for stage in ("load", "price", "verify", "risk", "explain"):
        if det.get("stages", {}).get(stage, {}).get("status") != "OK":
            bad.append(f"stage {stage} is not OK")
    return bad


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in {"demo", "custom", "manifest"}:
        print(__doc__)
        return 2
    run = Path(argv[1])
    log = Path(argv[argv.index("--log") + 1]) if "--log" in argv else None
    bad = {
        "demo": lambda: check_demo(run, log),
        "custom": lambda: check_custom(run),
        "manifest": lambda: check_manifest(run),
    }[argv[0]]()
    for b in bad:
        print(f"FAIL: {b}", file=sys.stderr)
    print(f"{argv[0]} artifacts in {run}: {'OK' if not bad else f'{len(bad)} problem(s)'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
