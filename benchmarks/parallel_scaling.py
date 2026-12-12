"""Parallel scaling of end-to-end pricing (compile -> resolve -> batch price) with `bondforge.parallel`.

    python benchmarks/parallel_scaling.py [--sizes 10000,50000] [--workers 1,2,4] [--seed 20261210] [--out results]

Every run starts from the same generated typed specs (generation excluded) and checks that each parallel result is
byte-identical (JSON) to the 1-worker result before recording a time. Writes parallel_scaling.{json,md}.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from pathlib import Path

import numpy as np

from bondforge.market.curve import compile_market
from bondforge.parallel import price_portfolio
from bondforge.synth_portfolio import default_calendars, generate_market, generate_portfolio


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="10000,50000")
    ap.add_argument("--workers", default="1,2,4")
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--seed", type=int, default=20261210)
    ap.add_argument("--out", default="results")
    a = ap.parse_args()
    sizes = [int(x) for x in a.sizes.split(",")]
    workers = [int(x) for x in a.workers.split(",")]
    cals, market = default_calendars(), compile_market(generate_market(a.seed))
    rows = []
    for n in sizes:
        specs = generate_portfolio(n, a.seed)
        base_json = None
        base_t = None
        for w in workers:
            times = []
            for _ in range(a.repeats):
                t0 = time.perf_counter()
                res = price_portfolio(specs, cals, market, engine="batch", workers=w)
                times.append(time.perf_counter() - t0)
            js = json.dumps(res)
            if base_json is None:
                base_json = js
            identical = js == base_json
            if not identical:
                print(f"MISMATCH at n={n} workers={w}", file=sys.stderr)
                return 1
            t = statistics.median(times)
            base_t = base_t or t
            rows.append(
                {
                    "n": n,
                    "workers": w,
                    "median_s": t,
                    "speedup": base_t / t,
                    "identical_to_serial": identical,
                    "priced": sum(1 for r in res if r["status"] == "OK"),
                    "samples": times,
                }
            )
            print(f"n={n:>7} workers={w}: {t:7.2f} s  speedup {base_t / t:4.2f}x  identical={identical}")
    env = {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "seed": a.seed,
        "repeats": a.repeats,
        "engine": "batch",
        "start_method": "spawn",
    }
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "parallel_scaling.json").write_text(json.dumps({"environment": env, "runs": rows}, indent=2) + "\n")
    L = [
        "# Parallel scaling: end-to-end pricing (compile -> resolve -> batch price)",
        "",
        f"Environment: Python {env['python']}, NumPy {env['numpy']}, {env['platform']}, {env['cpu_count']} logical CPUs; "
        f"seed {a.seed}; median of {a.repeats} runs; generation of the typed specs excluded; process start-up included.",
        "Every parallel result was checked byte-identical (JSON) to the 1-worker result before its time was recorded.",
        "",
        "| bonds | workers | median wall time | speedup vs 1 worker |",
        "|---:|---:|---:|---:|",
    ]
    L += [f"| {r['n']:,} | {r['workers']} | {r['median_s']:.2f} s | {r['speedup']:.2f}x |" for r in rows]
    L += [
        "",
        "Why the split is end to end: shipping compiled contracts between processes is slower than computing them "
        "(exact Fractions pickle and unpickle slowly), so each worker compiles, resolves and prices its own contiguous "
        "slice and returns only JSON-ready rows. Below 2,000 rows the engine stays serial (process start-up dominates).",
    ]
    (out / "parallel_scaling.md").write_text("\n".join(L) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
