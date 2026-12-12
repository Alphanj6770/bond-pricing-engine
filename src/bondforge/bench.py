"""Benchmark harness. Measures only what is timed; every number comes from an actual run.

Layers (kept separate, never mixed in one comparison):
  cold    : contract compile + settlement resolve + pack + market compile + price + serialise
  warm    : market compile + price on an already-compiled portfolio (scalar and batch start from the SAME arrays)
  kernel  : discount + PV + reduce only (batch with unique-date dedup, raw vectorised, packed scalar)
  scenario: 9 curve shocks in one matrix pass vs 9 separate passes
  reference: Decimal throughput and the float64-vs-reference error distribution on a disclosed sample
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import random
import resource
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from bondforge.contract.settlement import ResolvedBond
from bondforge.market.curve import compile_market
from bondforge.pipeline import compile_rows, resolve_rows
from bondforge.pricing.batch import (
    CompiledPortfolio,
    _curve_arrays,
    compile_portfolio,
    price_batch,
    price_packed_scalar,
)
from bondforge.pricing.reference import price_reference
from bondforge.synth_portfolio import GENERATOR_VERSION, default_calendars, generate_market, generate_portfolio

WORKLOADS = {  # name: (bonds, warm reps, scalar reps, reference sample)
    "W1": (1_000, 50, 20, 500),
    "W2": (10_000, 30, 5, 1_000),
    "W3": (100_000, 30, 3, 2_000),
}
SCENARIO_SHOCKS = (-200, -100, -25, -1, 0, 1, 25, 100, 200)
PARITY_ABS, PARITY_REL = 1e-9, 1e-10


def _time(fn: Callable[..., Any], *args: Any) -> tuple[float, Any]:
    t = time.perf_counter_ns()
    out = fn(*args)
    return (time.perf_counter_ns() - t) / 1e9, out


def _stats(xs: list[float]) -> dict[str, Any]:
    a = np.array(xs)
    return {
        "n": len(xs),
        "median_s": float(np.median(a)),
        "min_s": float(a.min()),
        "p95_s": float(np.percentile(a, 95)) if len(xs) >= 20 else None,  # no p95 from fewer than 20 samples
    }


def raw_vectorised(port: CompiledPortfolio, market: Any) -> np.ndarray:
    """Vectorised WITHOUT unique-date dedup: one interpolation + exp per payment (benchmark comparator only)."""
    out = np.full(port.input_count, np.nan)
    val = market.valuation_date.toordinal()
    for g in port.groups:
        nd, nl = _curve_arrays(market.curve(g.curve_id))
        days = (g.pay_ord - val).astype(np.float64)
        ls = float(np.interp(float(g.settlement.toordinal() - val), nd, nl))
        pv = np.exp(np.interp(days, nd, nl) - ls) * g.amounts
        out[g.row_index] = np.add.reduceat(pv, g.offsets[:-1])
    return out


def environment() -> dict[str, Any]:
    def sh(cmd: list[str]) -> str:
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout.strip()
        except Exception:
            return "unknown"

    root = Path(__file__).resolve().parents[2]
    lock = root / "requirements.lock"
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu": sh(["sysctl", "-n", "machdep.cpu.brand_string"]) or platform.processor(),
        "cores": os.cpu_count(),
        "ram_gb": round(int(sh(["sysctl", "-n", "hw.memsize"]) or 0) / 2**30, 1) or None,
        "python": platform.python_version(),
        "numpy": np.__version__,
        "lock_sha256": hashlib.sha256(lock.read_bytes()).hexdigest()[:16] if lock.exists() else None,
        "git_sha": sh(["git", "-C", str(root), "rev-parse", "HEAD"]) or "no commit",
        "git_dirty": bool(sh(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=normal"])),
        "threads": {k: os.environ.get(k) for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")},
        "generator_version": GENERATOR_VERSION,
    }


def peak_rss_mb() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return r / 2**20 if sys.platform == "darwin" else r / 2**10  # bytes on macOS, KiB on Linux


def run_workload(n: int, seed: int, reps: int, scalar_reps: int, sample: int) -> dict[str, Any]:
    specs = generate_portfolio(n, seed)  # generation is excluded from every timing
    cals = default_calendars()
    snaps = [generate_market(seed + 1 + k, level=0.05 + 0.002 * k) for k in range(max(reps, 20))]
    snap0 = generate_market(seed)

    # ---- cold end-to-end -------------------------------------------------------------------
    t_market, market = _time(lambda: compile_market(snap0))
    t_contract, contracts = _time(lambda: compile_rows(specs, cals))
    t_resolve, rows = _time(lambda: resolve_rows(contracts, market))
    t_pack, port = _time(lambda: compile_portfolio(rows, valuation_date=market.valuation_date))
    t_price, res = _time(lambda: price_batch(port, market))
    ids = [r.contract.spec.bond_id if isinstance(r, ResolvedBond) else r.bond_id for r in rows]
    c100 = res.clean_per_100(0)
    t_ser, _ = _time(
        lambda: json.dumps(
            [
                {
                    "bond_id": ids[i],
                    "status": res.status[i],
                    "clean_per_100": None if np.isnan(c100[i]) else float(c100[i]),
                }
                for i in range(len(ids))
            ],
            allow_nan=False,
        )
    )
    cold = {
        "market_compile_s": t_market,
        "contract_compile_s": t_contract,
        "resolve_s": t_resolve,
        "pack_s": t_pack,
        "price_s": t_price,
        "serialise_s": t_ser,
        "total_s": t_market + t_contract + t_resolve + t_pack + t_price + t_ser,
    }

    # ---- warm repricing: new snapshot each rep ----------------------------------------------
    warm_market, warm_price = [], []
    for k in range(reps):
        tm, m = _time(compile_market, snaps[k])
        tp, _ = _time(price_batch, port, m)
        warm_market.append(tm)
        warm_price.append(tp)
    mk = [compile_market(s) for s in snaps[: max(scalar_reps, 1)]]
    warm_scalar = [_time(price_packed_scalar, port, m)[0] for m in mk[:scalar_reps]]
    warm_raw = [_time(raw_vectorised, port, m)[0] for m in [compile_market(s) for s in snaps[:reps]]]

    # ---- scenarios -------------------------------------------------------------------------
    t_one_pass = [_time(lambda: price_batch(port, market, shifts_bp=SCENARIO_SHOCKS))[0] for _ in range(5)]
    t_nine = [_time(lambda: [price_batch(port, market, shifts_bp=(s,)) for s in SCENARIO_SHOCKS])[0] for _ in range(5)]

    # ---- parity and reference throughput on a disclosed sample -----------------------------------------
    live = [(i, r) for i, r in enumerate(rows) if isinstance(r, ResolvedBond)]
    pick = random.Random(seed).sample(live, min(sample, len(live)))
    d100, c100v = res.dirty_per_100(0), res.clean_per_100(0)
    errs, cerrs, exceed = [], [], 0
    t_ref0 = time.perf_counter_ns()
    for i, r in pick:
        ref = price_reference(r, market.curve(r.contract.spec.curve_id))
        e, ce = abs(d100[i] - float(ref.dirty_per_100)), abs(c100v[i] - float(ref.clean_per_100))
        errs.append(e)
        cerrs.append(ce)
        exceed += not (
            e <= PARITY_ABS + PARITY_REL * abs(float(ref.dirty_per_100))
            and ce <= PARITY_ABS + PARITY_REL * abs(float(ref.clean_per_100))
        )
    t_ref = (time.perf_counter_ns() - t_ref0) / 1e9
    sc = price_packed_scalar(port, market)
    ok = np.array([s == "OK" for s in res.status])
    rel_bs = float(np.max(np.abs(sc.dirty[0, ok] - res.dirty[0, ok]) / np.abs(res.dirty[0, ok])))
    raw = raw_vectorised(port, market)
    rel_raw = float(np.max(np.abs(raw[ok] - res.dirty[0, ok]) / np.abs(res.dirty[0, ok])))

    n_ok, n_flows = int(ok.sum()), port.n_flows
    wp = _stats(warm_price)
    return {
        "bonds_input": n,
        "bonds_priced": n_ok,
        "bonds_rejected": n - n_ok,
        "cash_flows": n_flows,
        "groups": len(port.groups),
        "unique_payment_dates": int(sum(len(g.uniq_ord) for g in port.groups)),
        "seed": seed,
        "cold": cold,
        "warm": {
            "market_compile": _stats(warm_market),
            "batch_price": wp,
            "packed_scalar_price": _stats(warm_scalar),
            "raw_vectorised_no_dedup": _stats(warm_raw),
            "snapshots_repriced_total_s_first_20": float(sum(warm_price[:20]) + sum(warm_market[:20])),
        },
        "throughput": {
            "batch_bonds_per_s": n_ok / wp["median_s"],
            "batch_cashflows_per_s": n_flows / wp["median_s"],
            "scalar_bonds_per_s": n_ok / _stats(warm_scalar)["median_s"],
            "speedup_batch_vs_packed_scalar": _stats(warm_scalar)["median_s"] / wp["median_s"],
            "speedup_batch_dedup_vs_raw_vectorised": _stats(warm_raw)["median_s"] / wp["median_s"],
            "cold_bonds_per_s": n_ok / cold["total_s"],
        },
        "scenarios": {
            "nine_shocks_one_pass": _stats(t_one_pass),
            "nine_separate_passes": _stats(t_nine),
            "speedup_one_pass_vs_separate": _stats(t_nine)["median_s"] / _stats(t_one_pass)["median_s"],
        },
        "reference": {
            "sample_size": len(pick),
            "decimal_bonds_per_s": len(pick) / t_ref,
            "tolerance": f"{PARITY_ABS} + {PARITY_REL}*|ref|",
            "dirty_per_100_abs_error": {
                "max": float(np.max(errs)),
                "p99": float(np.percentile(errs, 99)),
                "median": float(np.median(errs)),
            },
            "clean_per_100_abs_error_max": float(np.max(cerrs)),
            "exceeding_tolerance": int(exceed),
        },
        "parity_all_priced": {
            "max_rel_diff_batch_vs_packed_scalar": rel_bs,
            "max_rel_diff_batch_vs_raw_vectorised": rel_raw,
        },
        "peak_rss_mb": peak_rss_mb(),
    }


def run_isolated(name: str, seed: int = 20261210) -> dict[str, Any]:
    """Run one workload in its own interpreter so its peak RSS is its own."""
    env = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    out = subprocess.run(
        [sys.executable, "-m", "bondforge", "benchmark", "--worker", name, "--seed", str(seed)],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    result: dict[str, Any] = json.loads(out.stdout)
    return result


def render_markdown(report: dict[str, Any]) -> str:
    env = report["environment"]
    L = [
        "# bondforge benchmark",
        "",
        "Generated by `python -m bondforge benchmark`; every number below is from that run.",
        "",
        f"- machine: {env['cpu']} ({env['machine']}), {env['cores']} cores, {env['ram_gb']} GB RAM, {env['platform']}",
        f"- python {env['python']}, numpy {env['numpy']}, lock {env['lock_sha256']}, git {env['git_sha']} (dirty: {env['git_dirty']}), threads {env['threads']}",
        f"- portfolios: seeded synthetic (`synth_portfolio`, generator v{env['generator_version']}); each workload ran in its own process",
        "",
        "| workload | priced / input | cash flows | cold total | warm batch median (p95, n) | warm packed-scalar median (n) | batch bonds/s | speedup vs scalar | peak RSS |",
        "|---|---:|---:|---:|---|---|---:|---:|---:|",
    ]
    for name, r in report["workloads"].items():
        wp, ws = r["warm"]["batch_price"], r["warm"]["packed_scalar_price"]
        p95 = f"{wp['p95_s'] * 1e3:.1f} ms" if wp["p95_s"] is not None else "n/a"
        L.append(
            f"| {name} | {r['bonds_priced']:,} / {r['bonds_input']:,} | {r['cash_flows']:,} | {r['cold']['total_s']:.2f} s | "
            f"{wp['median_s'] * 1e3:.1f} ms ({p95}, n={wp['n']}) | {ws['median_s'] * 1e3:.0f} ms (n={ws['n']}) | "
            f"{r['throughput']['batch_bonds_per_s']:,.0f} | {r['throughput']['speedup_batch_vs_packed_scalar']:.1f}x | {r['peak_rss_mb']:.0f} MB |"
        )
    L += [
        "",
        "## Parity against the 50-digit Decimal reference (per 100)",
        "",
        "| workload | sample | max abs err | p99 | median | exceeding tolerance | batch vs scalar max rel diff |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, r in report["workloads"].items():
        e = r["reference"]["dirty_per_100_abs_error"]
        L.append(
            f"| {name} | {r['reference']['sample_size']:,} | {e['max']:.2e} | {e['p99']:.2e} | {e['median']:.2e} | "
            f"{r['reference']['exceeding_tolerance']} | {r['parity_all_priced']['max_rel_diff_batch_vs_packed_scalar']:.1e} |"
        )
    L += [
        "",
        "## Where the time goes (cold path, seconds)",
        "",
        "| workload | contract compile | resolve | pack | market | price | serialise |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, r in report["workloads"].items():
        c = r["cold"]
        L.append(
            f"| {name} | {c['contract_compile_s']:.3f} | {c['resolve_s']:.3f} | {c['pack_s']:.3f} | {c['market_compile_s']:.4f} | {c['price_s']:.3f} | {c['serialise_s']:.3f} |"
        )
    L += [
        "",
        "## Kernel variants and scenarios",
        "",
        "| workload | batch (dedup) | raw vectorised | dedup speedup | 9 shocks one pass | 9 separate passes | one-pass speedup | Decimal bonds/s |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, r in report["workloads"].items():
        w, s = r["warm"], r["scenarios"]
        L.append(
            f"| {name} | {w['batch_price']['median_s'] * 1e3:.1f} ms | {w['raw_vectorised_no_dedup']['median_s'] * 1e3:.1f} ms | "
            f"{r['throughput']['speedup_batch_dedup_vs_raw_vectorised']:.2f}x | {s['nine_shocks_one_pass']['median_s'] * 1e3:.0f} ms | "
            f"{s['nine_separate_passes']['median_s'] * 1e3:.0f} ms | {s['speedup_one_pass_vs_separate']:.2f}x | {r['reference']['decimal_bonds_per_s']:,.0f} |"
        )
    L += [
        "",
        "p95 is reported only when n >= 20 samples. Speedups compare like with like: both paths start from the same compiled arrays and the same compiled curve.",
    ]
    return "\n".join(L) + "\n"


def run_all(workloads: list[str], out_dir: str, seed: int = 20261210) -> dict[str, Any]:
    report: dict[str, Any] = {"environment": environment(), "workloads": {}}
    report["environment"]["threads"] = "workers run with OMP_NUM_THREADS=OPENBLAS_NUM_THREADS=MKL_NUM_THREADS=1"
    for name in workloads:
        print(f"  running {name} ...", flush=True)
        report["workloads"][name] = run_isolated(name, seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "benchmark.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    (out / "benchmark.md").write_text(render_markdown(report))
    return report
