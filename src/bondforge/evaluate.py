"""`bondforge evaluate-all`: one general-purpose evaluation of an arbitrary portfolio (no fixture ids, no sample
expectations). It composes price, verify, risk, an explain trace and, when the matching inputs are supplied, relative
value analytics and the demand elasticity. Mandatory inputs that are missing or invalid fail the command; optional
stages that were not asked for are recorded as NOT_RUN with the reason.

Every run writes into a NEW (or empty) directory, writes each file atomically, and writes `manifest.json` LAST. A
directory without a manifest is an interrupted run. The manifest separates what is deterministic (input hashes,
configuration, counts, artifact hashes, a digest over them) from run metadata (timestamps, timings, platform), so two
runs on identical inputs produce an identical `deterministic` block.

Exit status: 0 only if every stage that ran succeeded; `--strict` additionally fails on any rejected row. Unreadable or
invalid mandatory inputs exit 2 with a typed error and no pricing output.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bondforge import __version__
from bondforge.contract.settlement import ResolvedBond
from bondforge.demo import (
    PRICE_COLS,
    elasticity_report,
    load_inputs,
    risk_tables,
    write_csv,
)
from bondforge.errors import BondforgeError, ValidationError
from bondforge.explain import explain_bond
from bondforge.io import parse_date
from bondforge.models import RowFailure
from bondforge.parallel import price_portfolio
from bondforge.pipeline import compile_rows, resolve_rows
from bondforge.verify import overall_outcome, run_verification, verification_report

MANIFEST_SCHEMA = 1
MANIFEST = "manifest.json"
STAGES = ("load", "price", "verify", "risk", "explain", "analytics", "elasticity")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_atomic(path: Path, data: str) -> None:
    """Write then rename: a reader never sees a half-written file."""
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(data, encoding="utf-8")
    os.replace(tmp, path)


def dump_atomic(path: Path, obj: Any) -> None:
    write_atomic(path, json.dumps(obj, indent=2, allow_nan=False, sort_keys=False) + "\n")


def _csv_atomic(path: Path, rows: list[dict[str, Any]], cols: list[str]) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    write_csv(tmp, rows, cols)
    os.replace(tmp, path)


def build_identity() -> dict[str, str]:
    """Package version and, if available, the source commit (`BONDFORGE_COMMIT` wins; else a quiet `git rev-parse`)."""
    commit = os.environ.get("BONDFORGE_COMMIT", "")
    if not commit:
        try:
            commit = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                timeout=5,
                cwd=Path(__file__).resolve().parent,
                check=False,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            commit = ""
    import numpy
    import scipy

    return {
        "bondforge": __version__,
        "source_commit": commit or "unknown",
        "python": platform.python_version(),
        "numpy": numpy.__version__,
        "scipy": scipy.__version__,
    }


def _prepare_out(out: Path) -> None:
    if out.exists():
        if not out.is_dir():
            raise ValidationError(f"output path {out} exists and is not a directory", field="out")
        if any(out.iterdir()):
            raise ValidationError(
                f"output directory {out} is not empty; choose a new directory (nothing is overwritten or deleted)",
                field="out",
            )
    out.mkdir(parents=True, exist_ok=True)


def evaluate_all(args: Any, log: Callable[[str], None] = print) -> int:
    t0 = time.perf_counter()
    started = datetime.now(UTC)
    out = Path(args.out)
    inputs: dict[str, Path] = {
        "bonds": Path(args.bonds),
        "calendars": Path(args.calendars),
        "market": Path(args.market),
    }
    optional = {"demand": args.demand, "quotes": args.quotes}
    for name, p in optional.items():
        if p:
            inputs[name] = Path(p)
    for name, p in inputs.items():
        if not p.is_file():
            raise ValidationError(f"--{name}: {p} is not a readable file", field=name)
    controls = tuple(c for c in args.controls.split(",") if c)
    instruments = tuple(c for c in args.instruments.split(",") if c)
    if (controls or instruments or args.cluster_by_bond) and not args.demand:
        raise ValidationError("--controls/--instruments/--cluster-by-bond need --demand", field="demand")
    settle = parse_date(args.settlement_date, "settlement_date") if args.settlement_date else None

    _prepare_out(out)
    stages: dict[str, dict[str, Any]] = {s: {"status": "NOT_RUN", "reason": "not reached"} for s in STAGES}
    artifacts: list[str] = []
    problems: list[str] = []
    warnings: list[str] = []
    timings: dict[str, float] = {}

    def done(stage: str, **kw: Any) -> None:
        stages[stage] = {"status": "OK", **kw}

    def fail(stage: str, msg: str) -> None:
        stages[stage] = {"status": "FAILED", "reason": msg}
        problems.append(f"{stage}: {msg}")
        log(f"  FAILED {stage}: {msg}")

    def flag(stage: str, msg: str) -> None:
        """A rejected row is a failure under --strict and a recorded warning otherwise."""
        if args.strict:
            fail(stage, msg)
        else:
            warnings.append(f"{stage}: {msg}")

    def skip(stage: str, why: str) -> None:
        stages[stage] = {"status": "NOT_RUN", "reason": why}
        log(f"  {stage}: not run ({why})")

    def finish(exit_code: int, counts: dict[str, Any]) -> int:
        deterministic = {
            "schema_version": MANIFEST_SCHEMA,
            "inputs": {
                k: {"file": v.name, "sha256": sha256_file(v), "bytes": v.stat().st_size} for k, v in inputs.items()
            },
            "configuration": {
                "engine": args.engine,
                "workers": args.workers,
                "shift_bp": args.shift_bp,
                "settlement_date": args.settlement_date,
                "strict": args.strict,
                "explain_bond": args.explain_bond,
                "controls": list(controls),
                "instruments": list(instruments),
                "cluster_by_bond": args.cluster_by_bond,
            },
            "counts": counts,
            "stages": stages,
            "warnings": warnings,
            "problems": problems,
            "artifacts": {a: sha256_file(out / a) for a in sorted(artifacts)},
            "exit_status": exit_code,
        }
        digest = hashlib.sha256(json.dumps(deterministic, sort_keys=True).encode()).hexdigest()
        manifest = {
            "manifest_schema_version": MANIFEST_SCHEMA,
            "result": "COMPLETE" if exit_code == 0 else "FAILED",
            "deterministic": deterministic,
            "deterministic_digest_sha256": digest,
            "run_metadata": {
                "started_utc": started.isoformat(),
                "elapsed_seconds": round(time.perf_counter() - t0, 3),
                "stage_seconds": {k: round(v, 3) for k, v in timings.items()},
                "platform": f"{platform.system()} {platform.machine()}",
                "build": build_identity(),
            },
        }
        dump_atomic(out / MANIFEST, manifest)
        log(f"{'done' if exit_code == 0 else 'FAILED'}: manifest {out / MANIFEST} (digest {digest[:16]})")
        return exit_code

    log(f"[1/6] load and validate -> {out}")
    ts = time.perf_counter()
    specs, cals, market = load_inputs(str(inputs["bonds"]), str(inputs["calendars"]), str(inputs["market"]))
    resolved = resolve_rows(compile_rows(specs, cals), market, settle)
    rejected = [r for r in resolved if isinstance(r, RowFailure)]
    done("load", rows=len(specs), rejected_before_pricing=len(rejected))
    timings["load"] = time.perf_counter() - ts
    counts: dict[str, Any] = {"rows": len(specs), "rejected_before_pricing": len(rejected)}
    log(f"      {len(specs)} rows, {len(rejected)} rejected before pricing")

    log(f"[2/6] price (engine {args.engine}, workers {args.workers}, shift {args.shift_bp} bp)")
    ts = time.perf_counter()
    try:
        priced = price_portfolio(
            specs,
            cals,
            market,
            settlement_date=settle,
            engine=args.engine,
            shift_bp=args.shift_bp,
            workers=args.workers,
        )
    except BondforgeError as e:
        fail("price", f"{e.error_type}: {e.message}")
        return finish(1, counts)
    timings["price"] = time.perf_counter() - ts
    n_ok = sum(1 for p in priced if p["status"] == "OK")
    n_bad = len(priced) - n_ok
    counts.update(priced=n_ok, not_priced=n_bad)
    dump_atomic(out / "prices.json", priced)
    _csv_atomic(out / "prices.csv", priced, PRICE_COLS)
    artifacts += ["prices.json", "prices.csv"]
    done("price", priced=n_ok, not_priced=n_bad, engine=args.engine)
    log(f"      {n_ok} priced, {n_bad} not priced")
    if n_bad:
        msg = (
            f"{n_bad} row(s) not priced: "
            + ", ".join(f"{p['bond_id']} ({p.get('error_type')})" for p in priced if p["status"] != "OK")[:300]
        )
        flag("price", msg)
    if n_ok == 0:
        fail("price", "no bond was priced")
        for s in STAGES[2:]:
            skip(s, "nothing was priced")
        return finish(1, counts)

    log("[3/6] verify (float64 vs 50-digit Decimal reference, invariants)")
    ts = time.perf_counter()
    checks = run_verification(resolved, market, cals, expected_rejected=set() if args.strict else None)
    outcome = overall_outcome(checks)
    dump_atomic(out / "verify.json", verification_report(checks))
    artifacts.append("verify.json")
    timings["verify"] = time.perf_counter() - ts
    if outcome == "PASS":
        done("verify", outcome=outcome)
    else:
        fail("verify", f"verification outcome is {outcome}, not PASS")
    log(f"      overall: {outcome}")

    log("[4/6] risk")
    ts = time.perf_counter()
    risk_rows, scen_rows, risk_errors = risk_tables(resolved, market)
    if risk_rows:
        _csv_atomic(out / "risk.csv", risk_rows, list(risk_rows[0]))
        _csv_atomic(out / "scenarios.csv", scen_rows, list(scen_rows[0]))
        artifacts += ["risk.csv", "scenarios.csv"]
    timings["risk"] = time.perf_counter() - ts
    if risk_errors or not risk_rows:
        fail("risk", "; ".join(risk_errors) or "no risk rows")
    else:
        done("risk", bonds=len(risk_rows))
    log(f"      {len(risk_rows)} bonds")

    log("[5/6] explain one bond")
    target_id = args.explain_bond or next(
        (r.contract.spec.bond_id for r in resolved if isinstance(r, ResolvedBond)), None
    )
    target = next((r for r in resolved if isinstance(r, ResolvedBond) and r.contract.spec.bond_id == target_id), None)
    if target is None:
        fail("explain", f"bond {target_id!r} is not a resolved bond in this portfolio")
    else:
        text = explain_bond(target, market.curve(target.contract.spec.curve_id))
        name = f"explain_{target_id}.txt".replace("/", "_")
        write_atomic(out / name, text + "\n")
        artifacts.append(name)
        done("explain", bond_id=target_id, selected="explicit" if args.explain_bond else "first resolved bond")

    log("[6/6] optional stages")
    if args.quotes or args.analytics:
        from bondforge.analyze import SUMMARY_COLS, analyze_rows, load_quotes, write_key_rates_csv

        ts = time.perf_counter()
        try:
            report = analyze_rows(resolved, market, load_quotes(str(inputs["quotes"])) if args.quotes else None)
            dump_atomic(out / "analytics.json", report)
            _csv_atomic(out / "analytics.csv", report["rows"], SUMMARY_COLS)
            tmp = out / ".key_rates.csv.tmp"
            write_key_rates_csv(tmp, report)
            os.replace(tmp, out / "key_rates.csv")
            artifacts += ["analytics.json", "analytics.csv", "key_rates.csv"]
            bad = [r for r in report["rows"] if r["status"] != "OK" or "quote_error" in r]
            if bad or report["unmatched_quotes"]:
                msg = (
                    f"{len(bad)} row(s) or quote(s) not analysed; {len(report['unmatched_quotes'])} unmatched quote(s)"
                )
                flag("analytics", msg)
            if stages["analytics"]["status"] != "FAILED":
                done("analytics", analysed=report["n_ok"], quoted=report["n_quoted"])
        except BondforgeError as e:
            fail("analytics", f"{e.error_type}: {e.message}")
        timings["analytics"] = time.perf_counter() - ts
    else:
        skip("analytics", "no --quotes and no --analytics")
    if args.demand:
        ts = time.perf_counter()
        try:
            el = elasticity_report(str(inputs["demand"]), controls, resolved, market, instruments, args.cluster_by_bond)
            dump_atomic(out / "elasticity.json", el)
            artifacts.append("elasticity.json")
            done("elasticity", n_used=el["n_used"], elasticity=el["elasticity"], iv="iv_2sls" in el)
        except BondforgeError as e:
            fail("elasticity", f"{e.error_type}: {e.message}")
        timings["elasticity"] = time.perf_counter() - ts
    else:
        skip("elasticity", "no --demand file supplied")

    return finish(1 if problems else 0, counts)


def add_arguments(p: Any) -> None:
    p.add_argument("--bonds", required=True)
    p.add_argument("--calendars", required=True)
    p.add_argument("--market", required=True)
    p.add_argument("--out", required=True, help="new or empty output directory (never overwritten)")
    p.add_argument("--settlement-date")
    p.add_argument("--engine", choices=["scalar", "reference", "batch"], default="batch")
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--shift-bp", type=int, default=0)
    p.add_argument("--strict", action="store_true", help="any rejected row or unanalysed quote is a failure")
    p.add_argument("--explain-bond", help="bond_id to trace (default: the first resolved bond)")
    p.add_argument("--quotes", help="CSV bond_id,clean_price_per_100: adds Z-spread and key-rate analytics")
    p.add_argument("--analytics", action="store_true", help="run analytics (YTM, key-rate durations) without quotes")
    p.add_argument("--demand", help="demand CSV: adds the elasticity stage")
    p.add_argument("--controls", default="")
    p.add_argument("--instruments", default="")
    p.add_argument("--cluster-by-bond", action="store_true")
