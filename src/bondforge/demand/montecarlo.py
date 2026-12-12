"""Calibration of the elasticity estimator on seeded synthetic designs.

Reports bias, RMSE, mean CI width and 95%-CI coverage (with Monte Carlo standard error) over many independent
datasets, together with the fit-failure count. Coverage is computed among successful fits only and is always
shown next to the failure rate. These are properties of the estimator under the stated synthetic assumptions;
they say nothing about real market demand.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from bondforge.demand import synth
from bondforge.demand.elasticity import fit_elasticity
from bondforge.errors import BondforgeError

REFS = {"A": 99.0, "B": 101.5, "C": 97.2, "D": 100.3}
BASE_SEED = 10_000  # fixed held-out seed list: 10_000 .. 10_000 + n_seeds - 1 (no tuning was done on these)
DESIGNS: list[synth.DGP] = ["exogenous", "heteroskedastic", "endogenous"]
BETAS = (-1.5,)  # OLS is shift-equivariant in beta for fixed noise (see tests), so other values add no information
SIZES = (200, 1000)  # total observations


def one_fit(seed: int, n_total: int, beta: float, dgp: synth.DGP) -> dict[str, Any]:
    d = synth.generate(seed, REFS, n_total // len(REFS), beta, dgp=dgp, sigma_p=0.03, sigma_q=0.2)
    try:
        r = fit_elasticity(
            d.bond_ids,
            d.price,
            d.quantity,
            np.column_stack([d.market_rate, d.liquidity_score]),
            ("market_rate", "liquidity_score"),
        )
    except BondforgeError as e:
        return {
            "status": "FAIL",
            "error": e.error_type,
            "beta_hat": None,
            "se": None,
            "lo": None,
            "hi": None,
            "covered": None,
        }
    return {
        "status": "OK",
        "error": "",
        "beta_hat": r.elasticity,
        "se": r.standard_error,
        "lo": r.ci_95[0],
        "hi": r.ci_95[1],
        "covered": bool(r.ci_95[0] <= beta <= r.ci_95[1]),
    }


def one_fit_iv(seed: int, n_total: int, beta: float, dgp: synth.DGP) -> dict[str, Any]:
    """Same dataset as `one_fit` (same seed, same draws), estimated by 2SLS with `cost_shifter` as the instrument."""
    from bondforge.demand.iv import fit_elasticity_iv

    d = synth.generate(seed, REFS, n_total // len(REFS), beta, dgp=dgp, sigma_p=0.03, sigma_q=0.2)
    try:
        r = fit_elasticity_iv(
            d.bond_ids,
            d.price,
            d.quantity,
            d.cost_shifter[:, None],
            ("cost_shifter",),
            np.column_stack([d.market_rate, d.liquidity_score]),
            ("market_rate", "liquidity_score"),
        )
    except BondforgeError as e:
        return {
            "status": "FAIL",
            "error": e.error_type,
            "beta_hat": None,
            "se": None,
            "lo": None,
            "hi": None,
            "covered": None,
            "first_stage_f": None,
            "dwh_reject_5pct": None,
        }
    return {
        "status": "OK",
        "error": "",
        "beta_hat": r.elasticity,
        "se": r.standard_error,
        "lo": r.ci_95[0],
        "hi": r.ci_95[1],
        "covered": bool(r.ci_95[0] <= beta <= r.ci_95[1]),
        "first_stage_f": r.first_stage_f,
        "dwh_reject_5pct": None if r.endogeneity_p is None else bool(r.endogeneity_p < 0.05),
    }


def run_iv(n_seeds: int) -> list[dict[str, Any]]:
    """IV calibration cells: the endogenous design (where OLS fails) and the exogenous design (where 2SLS must not
    break anything and the endogeneity test should reject only ~5% of the time)."""
    cells: list[dict[str, Any]] = []
    for dgp in ("exogenous", "endogenous"):
        for n_total in SIZES:
            for beta in BETAS:
                rows = [one_fit_iv(s, n_total, beta, dgp) for s in range(BASE_SEED, BASE_SEED + n_seeds)]
                ok = [r for r in rows if r["status"] == "OK"]
                cell = {"estimator": "iv_2sls", "design": dgp, "n": n_total, "beta_true": beta, **summarise(rows, beta)}
                if ok:
                    fs = [r["first_stage_f"] for r in ok if r["first_stage_f"] is not None]
                    dwh = [r["dwh_reject_5pct"] for r in ok if r["dwh_reject_5pct"] is not None]
                    cell["median_first_stage_f"] = float(np.median(fs)) if fs else float("nan")
                    cell["dwh_rejection_rate_5pct"] = float(np.mean(dwh)) if dwh else float("nan")
                cells.append(cell)
    return cells


def write_iv(cells: list[dict[str, Any]], n_seeds: int, out: Path) -> None:
    (out / "montecarlo_iv.json").write_text(json.dumps(cells, indent=2, allow_nan=False) + "\n")
    L = [
        "# 2SLS elasticity calibration (synthetic)",
        "",
        f"Same {n_seeds} held-out seeds and datasets as `montecarlo.md` ({BASE_SEED}..{BASE_SEED + n_seeds - 1}); instrument "
        "`cost_shifter` (a noisy proxy of the generator's exogenous price driver); bond fixed effects and 2 controls; HC1 t-based 95% "
        "intervals. `DWH reject` is the share of fits where the robust Durbin-Wu-Hausman test rejects exogeneity at 5%.",
        "",
        "| design | n | ok / seeds | bias | RMSE | mean CI width | coverage | MC SE | median first-stage F | DWH reject |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for c in cells:
        if c["n_ok"]:
            L.append(
                f"| {c['design']} | {c['n']} | {c['n_ok']}/{c['n_seeds']} | {c['bias']:+.4f} | {c['rmse']:.4f} | "
                f"{c['mean_ci_width']:.4f} | {c['coverage_95']:.3f} | {c['coverage_mc_se']:.3f} | "
                f"{c['median_first_stage_f']:.3g} | {c['dwh_rejection_rate_5pct']:.3f} |"
            )
        else:
            L.append(f"| {c['design']} | {c['n']} | 0/{c['n_seeds']} | - | - | - | - | - | - | - |")
    L += [
        "",
        "Reading: in the endogenous design OLS is biased (about +0.34) and its coverage falls to about 0.70 at n=1000 "
        "(`montecarlo.md`); 2SLS should be close to unbiased with coverage near 0.95. In the exogenous design 2SLS is "
        "valid but less efficient than OLS (wider intervals: the price of robustness) and the endogeneity test should "
        "reject about 5% of the time (its size). The test's power is limited when the confounded share of price "
        "variation is small, as here: failing to reject is not evidence that price is exogenous.",
    ]
    (out / "montecarlo_iv.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


def summarise(rows: list[dict[str, Any]], beta: float) -> dict[str, Any]:
    ok = [r for r in rows if r["status"] == "OK"]
    n = len(ok)
    if n == 0:
        return {"n_seeds": len(rows), "n_ok": 0, "n_failed": len(rows)}
    est = np.array([r["beta_hat"] for r in ok])
    cov = float(np.mean([r["covered"] for r in ok]))
    return {
        "n_seeds": len(rows),
        "n_ok": n,
        "n_failed": len(rows) - n,
        "failure_rate": (len(rows) - n) / len(rows),
        "bias": float(est.mean() - beta),
        "rmse": float(math.sqrt(np.mean((est - beta) ** 2))),
        "mean_ci_width": float(np.mean([r["hi"] - r["lo"] for r in ok])),
        "coverage_95": cov,
        "coverage_mc_se": math.sqrt(cov * (1 - cov) / n),
    }


def run(n_seeds: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    per_seed: list[dict[str, Any]] = []
    cells: list[dict[str, Any]] = []
    for dgp in DESIGNS:
        for n_total in SIZES:
            for beta in BETAS:
                rows = []
                for s in range(BASE_SEED, BASE_SEED + n_seeds):
                    r = one_fit(s, n_total, beta, dgp)
                    rows.append(r)
                    per_seed.append({"design": dgp, "n": n_total, "beta_true": beta, "seed": s, **r})
                cells.append({"design": dgp, "n": n_total, "beta_true": beta, **summarise(rows, beta)})
    return per_seed, cells


def run_and_write(n_seeds: int, out_dir: str) -> list[dict[str, Any]]:
    per_seed, cells = run(n_seeds)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "montecarlo.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(per_seed[0]))
        w.writeheader()
        w.writerows(per_seed)
    (out / "montecarlo.json").write_text(json.dumps(cells, indent=2, allow_nan=False) + "\n")
    L = [
        "# Elasticity estimator calibration (synthetic)",
        "",
        f"{n_seeds} held-out seeds per cell ({BASE_SEED}..{BASE_SEED + n_seeds - 1}); 4 bonds with bond fixed effects and 2 controls; "
        "HC3 t-based 95% intervals. Coverage is among successful fits; the failure count is shown. Monte Carlo SE of a coverage "
        "estimate is sqrt(p(1-p)/n_ok).",
        "",
        "| design | n | true beta | ok / seeds | bias | RMSE | mean CI width | coverage | MC SE |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for c in cells:
        if c["n_ok"]:
            L.append(
                f"| {c['design']} | {c['n']} | {c['beta_true']} | {c['n_ok']}/{c['n_seeds']} | {c['bias']:+.4f} | {c['rmse']:.4f} | "
                f"{c['mean_ci_width']:.4f} | {c['coverage_95']:.3f} | {c['coverage_mc_se']:.3f} |"
            )
        else:
            L.append(f"| {c['design']} | {c['n']} | {c['beta_true']} | 0/{c['n_seeds']} | - | - | - | - | - |")
    L += [
        "",
        "Reading: exogenous/heteroskedastic designs should cover near 0.95 with small bias. The endogenous design is "
        "deliberately confounded (an unobserved demand shock moves both price and quantity): OLS is biased and its interval "
        "covers far less than 95%, i.e. a narrow interval is not evidence of causality.",
    ]
    (out / "montecarlo.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    write_iv(run_iv(n_seeds), n_seeds, out)
    return cells
