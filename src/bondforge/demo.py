"""End-to-end demo and report generation. Every number in report.md comes from the JSON outputs."""

from __future__ import annotations

import csv
import json
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from bondforge.analytics.bridge import demand_bridge, finite_shock_demand, finite_shock_demand_interval
from bondforge.analytics.curve_risk import curve_risk
from bondforge.analytics.yield_risk import ytm_from_clean_price
from bondforge.contract.settlement import ResolvedBond
from bondforge.demand.elasticity import demand_scenarios, fit_dataset, load_demand_csv, price_range_warning
from bondforge.errors import BondforgeError, NumericalError, ValidationError
from bondforge.explain import explain_bond
from bondforge.io import load_json, parse_bonds, parse_calendars, parse_market
from bondforge.market.curve import CompiledMarket, compile_market
from bondforge.models import RowFailure
from bondforge.pipeline import Row, compile_rows, price_rows, resolve_rows
from bondforge.pricing.scalar import price_scalar
from bondforge.verify import overall_outcome, run_verification, summarize, verification_report

PRICE_COLS = [
    "bond_id",
    "status",
    "error_type",
    "message",
    "currency",
    "curve_id",
    "settlement_date",
    "dirty_amount",
    "clean_amount",
    "accrued_amount",
    "clean_price_per_100",
    "dirty_price_per_100",
]


CASHFLOW_COLS = [
    "bond_id",
    "period",
    "kind",
    "accrual_start",
    "accrual_end",
    "payment_date",
    "accrual_factor",
    "accrual_factor_decimal",
    "coupon_amount",
    "redemption_amount",
    "eligible",
    "df",
    "pv",
]


def dump(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def write_csv(path: Path, rows: list[dict[str, Any]], cols: list[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def load_inputs(bonds: str, calendars: str, market: str) -> tuple[list[Any], dict[str, Any], CompiledMarket]:
    return (
        parse_bonds(load_json(bonds)),
        parse_calendars(load_json(calendars)),
        compile_market(parse_market(load_json(market))),
    )


def live_ids_failed(rows: list[Row] | None, bond_id: str) -> list[str]:
    """Ids of rows that failed to resolve, if `bond_id` is one of them (so its bridge is reported as unavailable)."""
    return [bond_id for r in (rows or []) if isinstance(r, RowFailure) and r.bond_id == bond_id]


def elasticity_report(
    ds_path: str,
    controls: tuple[str, ...],
    rows: list[Row] | None,
    market: CompiledMarket | None,
    instruments: tuple[str, ...] = (),
    cluster_by_bond: bool = False,
) -> dict[str, Any]:
    ds = load_demand_csv(ds_path, controls, instruments)
    res = fit_dataset(ds)
    out = res.to_dict()
    if instruments:  # reported next to OLS; the scenarios and the rate bridge below keep using the OLS beta
        from bondforge.demand.iv import fit_dataset_iv

        out["iv_2sls"] = fit_dataset_iv(ds, cluster_by_bond).to_dict()
    by_bond: dict[str, list[float]] = {}
    for o in ds.observations:
        by_bond.setdefault(o.bond_id, []).append(o.price)
    live = {r.contract.spec.bond_id: r for r in (rows or []) if isinstance(r, ResolvedBond)}
    bridge, ybridge, scen, unavailable, shocks = [], [], [], [], []
    for bid, prices in sorted(by_bond.items()):
        ref_price = float(np.mean(prices))  # fallback scenario anchor: the bond's mean observed quote
        rb = live.get(bid)
        if rb is not None and market is not None:
            try:  # a failure here must not discard the fitted model or the other bonds' results
                curve = market.curve(rb.contract.spec.curve_id)
                p = price_scalar(rb, curve)
                if not p.clean > 0:
                    raise NumericalError(
                        f"model clean price {p.clean_per_100:.6g} per 100 is not positive; the log-price demand response is undefined"
                    )
                cr = curve_risk(rb, curve)
                ref_price = p.clean_per_100
                for bp in (-100, -25, 25, 100):  # finite market shocks: reprice at fixed settlement, then apply beta
                    try:
                        shocked = price_scalar(rb, curve, bp / 10_000)
                        fs = finite_shock_demand(res.elasticity, p.clean, shocked.clean)
                        shock = {
                            "bond_id": bid,
                            "curve_shock_bp": bp,
                            "clean_price_per_100": shocked.clean_per_100,
                            **fs,
                            **finite_shock_demand_interval(res.ci_95, p.clean, shocked.clean),
                        }
                        if warning := price_range_warning(res, bid, shocked.clean_per_100):
                            shock["warning"] = warning
                        shocks.append(shock)
                    except BondforgeError as e:
                        unavailable.append(
                            {
                                "bond_id": bid,
                                "bridge": f"finite {bp:+d} bp",
                                "status": "UNAVAILABLE",
                                "reason": f"{e.error_type}: {e.message}",
                            }
                        )
                b = demand_bridge(res.elasticity, p.dirty, p.clean, cr.curve_duration, "curve", 1.0)
                b.update(bond_id=bid, clean_price_per_100=p.clean_per_100, curve_duration=cr.curve_duration)
                bridge.append(b)
                try:
                    yr = ytm_from_clean_price(rb, p.clean_per_100)
                    yb = demand_bridge(res.elasticity, p.dirty, p.clean, yr.modified_duration, "yield", 1.0)
                    yb.update(bond_id=bid, ytm=yr.ytm)
                    ybridge.append(yb)
                except BondforgeError as e:
                    unavailable.append(
                        {
                            "bond_id": bid,
                            "bridge": "yield",
                            "status": "UNAVAILABLE",
                            "reason": f"{e.error_type}: {e.message}",
                        }
                    )
            except BondforgeError as e:
                unavailable.append(
                    {
                        "bond_id": bid,
                        "bridge": "curve+yield",
                        "status": "UNAVAILABLE",
                        "reason": f"{e.error_type}: {e.message}",
                    }
                )
        elif rb is None and market is not None and bid in live_ids_failed(rows, bid):
            unavailable.append(
                {
                    "bond_id": bid,
                    "bridge": "curve+yield",
                    "status": "UNAVAILABLE",
                    "reason": "bond could not be resolved",
                }
            )
        scen += demand_scenarios(res, bid, ref_price)
    out["scenario_results"] = scen
    out["rate_bridge"] = bridge
    out["yield_bridge"] = ybridge
    out["bridge_unavailable"] = unavailable
    out["finite_curve_shocks"] = shocks
    return out


def risk_tables(
    resolved: list[Row], market: CompiledMarket
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Per-bond risk rows (YTM, yield and curve duration/convexity/DV01) and 9-point curve scenarios for every
    resolved bond, plus the error messages of bonds whose risk could not be computed."""
    risk_rows: list[dict[str, Any]] = []
    scen_rows: list[dict[str, Any]] = []
    errors: list[str] = []
    for r in resolved:
        if not isinstance(r, ResolvedBond):
            continue
        bid = r.contract.spec.bond_id
        try:
            cv = market.curve(r.contract.spec.curve_id)
            cr = curve_risk(r, cv)
        except BondforgeError as e:
            errors.append(f"risk for {bid}: {e.error_type}: {e.message}")
            continue
        row: dict[str, Any] = {
            "bond_id": bid,
            "dirty_amount": cr.dirty,
            "curve_duration_years": cr.curve_duration,
            "curve_convexity": cr.curve_convexity,
            "curve_dv01_amount": cr.curve_dv01,
        }
        try:  # periodic YTM at the model clean price; null with a reason if it cannot be bracketed
            yr = ytm_from_clean_price(r, price_scalar(r, cv).clean_per_100)
            row.update(
                ytm=yr.ytm,
                yield_modified_duration_years=yr.modified_duration,
                yield_convexity=yr.convexity,
                yield_dv01_amount=yr.yield_dv01,
                ytm_reason="",
            )
        except BondforgeError as e:
            row.update(
                ytm=None,
                yield_modified_duration_years=None,
                yield_convexity=None,
                yield_dv01_amount=None,
                ytm_reason=e.message,
            )
        risk_rows.append(row)
        scen_rows += [{"bond_id": bid, **s} for s in cr.scenarios]
    return risk_rows, scen_rows, errors


DEMO_ARTIFACTS = (
    "prices.json prices.csv cashflows.csv risk.csv scenarios.csv verify.json elasticity.json "
    "explain_CORP-LONGSTUB.txt benchmark_mini.json report.md DEMO_FAILED.txt"
).split()
TRACE_BOND = "CORP-LONGSTUB"


def _row_id(r: Any) -> str | None:
    return r.bond_id if isinstance(r, RowFailure) else getattr(r, "bond_id", None)


def _load_expected_invalid(path: Path) -> dict[str, str]:
    obj = load_json(path)
    if not isinstance(obj, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in obj.items()):
        raise ValidationError(f"{path}: expected a JSON object mapping bond_id to error type")
    return obj


def reconcile_rows(inputs: list[Any], priced: list[dict[str, Any]], expected: dict[str, str]) -> list[str]:
    """Check the FINAL pricing rows against the inputs and the trusted fixture sidecar. Returns problems (empty = OK)."""
    problems: list[str] = []
    in_ids = [_row_id(r) for r in inputs]
    out_ids = [p.get("bond_id") for p in priced]
    if in_ids != out_ids:
        problems.append(f"pricing rows do not match the {len(inputs)} input rows one-for-one and in order")
        return problems
    # Multiset of (bond_id, error_type) pairs: each sidecar entry must be matched by exactly ONE rejected row, so a
    # duplicated rejected row (same id and type) cannot hide behind a single dictionary entry.
    got: Counter[tuple[str | None, str | None]] = Counter(
        (p["bond_id"], p.get("error_type")) for p in priced if p["status"] != "OK"
    )
    want: Counter[tuple[str | None, str | None]] = Counter(expected.items())
    for (bid, et), n in sorted((got - want).items(), key=str):
        if bid not in expected:
            problems.append(f"unexpected price failure for {bid}: {et}")
        elif expected[bid] != et:
            problems.append(f"{bid} was rejected with {et}, expected {expected[bid]}")
        else:
            problems.append(f"{bid} was rejected {n + 1} times with {et}; expected exactly one rejected row")
    for (bid, et), _ in sorted((want - got).items(), key=str):
        if not any(p["bond_id"] == bid and p["status"] != "OK" for p in priced):
            status = "priced OK" if bid in out_ids else "absent from the input"
            problems.append(f"expected rejection of {bid} ({et}) did not happen ({status})")
    if not any(p["status"] == "OK" for p in priced):
        problems.append("no bond was priced")
    return problems


def run_demo(data_dir: str, out_dir: str, log: Callable[[str], None] = print) -> int:
    """Run all seven stages on the bundled sample. Exit 0 only if the FINAL pricing rows reconcile with the inputs and
    the trusted `expected_invalid.json`, at least one bond priced, the verifier outcome is PASS, and every stage ran.
    Unreadable/invalid inputs raise a typed error (the CLI prints it, exit 2); stage failures are collected, the valid
    partial evidence is kept, and the run ends with an explicit FAILED line and exit 1."""
    t0 = time.perf_counter()
    d, out = Path(data_dir), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name in DEMO_ARTIFACTS:  # a failed rerun into a reused directory must not look like an earlier success
        (out / name).unlink(missing_ok=True)
    problems: list[str] = []

    def problem(msg: str) -> None:
        problems.append(msg)
        log(f"      PROBLEM: {msg}")

    log("[1/7] load & validate")
    rows, cals, market = load_inputs(str(d / "bonds.json"), str(d / "calendars.json"), str(d / "market.json"))
    expected_invalid = _load_expected_invalid(d / "expected_invalid.json")
    resolved = resolve_rows(compile_rows(rows, cals), market)
    failures = [r for r in resolved if isinstance(r, RowFailure)]
    log(f"      {len(rows)} rows: {len(rows) - len(failures)} resolved, {len(failures)} rejected before pricing")

    log("[2/7] price (float64 scalar engine, full cash-flow audit)")
    priced = price_rows(resolved, market, engine="scalar", audit=True)
    dump(out / "prices.json", priced)
    write_csv(out / "prices.csv", priced, PRICE_COLS)
    cf_rows = [{"bond_id": p["bond_id"], **cf} for p in priced if p["status"] == "OK" for cf in p["cashflows"]]
    write_csv(out / "cashflows.csv", cf_rows, CASHFLOW_COLS)
    ok = [p for p in priced if p["status"] == "OK"]
    bad = [p for p in priced if p["status"] != "OK"]
    log(f"      {len(ok)} priced, {len(bad)} rejected, {len(cf_rows)} cash-flow rows written")
    for p in bad:
        log(f"        rejected {p['bond_id']}: {p.get('error_type')}: {str(p.get('message'))[:80]}")
    recon = reconcile_rows(rows, priced, expected_invalid)
    for m in recon:
        problem(m)
    ok_expected = [f for f in failures if expected_invalid.get(f.bond_id or "") == f.error.error_type]
    if not recon:
        log(
            f"      reconciled with the inputs and expected_invalid.json: {len(priced)} rows, {len(ok)} priced, "
            f"{len(bad)} rejected exactly as expected"
        )

    if ok:
        log("[3/7] verify (float64 vs 50-digit Decimal reference, invariants)")
        checks = run_verification(resolved, market, cals, expected_rejected=set(expected_invalid))
        npass, nfail, nrun = summarize(checks)
        dump(out / "verify.json", verification_report(checks))
        for c in checks:
            log(f"      {c.status:<7} {c.check_id:<4} {c.name}  {c.detail}")
        outcome = overall_outcome(checks)
        log(f"      overall: {outcome}")
        if outcome != "PASS":
            problem(f"verification outcome is {outcome}, not PASS ({nfail} failed, {nrun} not run)")
    else:
        checks = []
        log("[3/7] verify: skipped, nothing was priced")

    risk_rows: list[dict[str, Any]] = []
    scen_rows: list[dict[str, Any]] = []
    el: dict[str, Any] | None = None
    mini: dict[str, Any] | None = None
    if ok:
        log("[4/7] risk (YTM, yield and curve duration/convexity/DV01, 9-point curve scenarios)")
        risk_rows, scen_rows, risk_errors = risk_tables(resolved, market)
        for msg in risk_errors:
            problem(msg)
        if risk_rows:
            write_csv(out / "risk.csv", risk_rows, list(risk_rows[0]))
            write_csv(out / "scenarios.csv", scen_rows, list(scen_rows[0]))
        else:
            problem("risk stage produced no rows")
        log(f"      {len(risk_rows)} bonds, {len(scen_rows)} scenario rows")

        log(f"[5/7] explain one long-stub ICMA bond ({TRACE_BOND})")
        rb = next((r for r in resolved if isinstance(r, ResolvedBond) and r.contract.spec.bond_id == TRACE_BOND), None)
        if rb is None:
            problem(f"sample trace bond {TRACE_BOND} is missing or was not resolved")
        else:
            try:
                text = explain_bond(rb, market.curve(rb.contract.spec.curve_id))
                (out / f"explain_{TRACE_BOND}.txt").write_text(text + "\n", encoding="utf-8")
                log(f"      wrote explain_{TRACE_BOND}.txt")
            except BondforgeError as e:
                problem(f"explain {TRACE_BOND}: {e.error_type}: {e.message}")

        log("[6/7] demand elasticity")
        try:
            el = elasticity_report(str(d / "demand.csv"), ("market_rate", "liquidity_score"), resolved, market)
            dump(out / "elasticity.json", el)
            log(
                f"      beta = {el['elasticity']:.4f}  (HC3 se {el['standard_error_hc3']:.4f}, 95% CI "
                f"[{el['ci_95'][0]:.3f}, {el['ci_95'][1]:.3f}], n = {el['n_used']}, df = {el['df']})"
            )
            log("      NOTE: synthetic data; an association unless price variation is exogenous")
        except BondforgeError as e:
            problem(f"elasticity stage: {e.error_type}: {e.message}")

        log(
            "[7/7] throughput check (10,000 generated bonds, in-process; isolated peak RSS comes from `make benchmark`)"
        )
        from bondforge import bench

        mini = bench.run_workload(10_000, 20261210, reps=5, scalar_reps=2, sample=300)
        dump(out / "benchmark_mini.json", mini)
        tp = mini["throughput"]
        log(
            f"      cold {mini['cold']['total_s']:.2f}s; warm reprice {mini['warm']['batch_price']['median_s'] * 1e3:.1f} ms (batch) "
            f"vs {mini['warm']['packed_scalar_price']['median_s'] * 1e3:.0f} ms (scalar, same arrays) = "
            f"{tp['speedup_batch_vs_packed_scalar']:.0f}x; max |float64 - Decimal| per 100 = "
            f"{mini['reference']['dirty_per_100_abs_error']['max']:.1e}, {mini['reference']['exceeding_tolerance']} exceeding tolerance"
        )
        if mini["reference"]["exceeding_tolerance"]:
            problem(f"{mini['reference']['exceeding_tolerance']} sampled bonds exceed the float64-vs-Decimal tolerance")
    else:
        log("[4/7]-[7/7] skipped: no bond was priced")

    seconds = time.perf_counter() - t0
    if not problems and el is not None and mini is not None and risk_rows:  # no report.md for a failed run
        write_report(out, priced, checks, risk_rows, el, ok_expected, seconds, mini)
    if problems:
        (out / "DEMO_FAILED.txt").write_text("\n".join(problems) + "\n", encoding="utf-8")
        log(
            f"FAILED: {len(problems)} problem(s) in {seconds:.2f}s; partial evidence in {out}/ ; unexpected failures: {len(problems)}"
        )
        for m in problems:
            log(f"  - {m}")
        return 1
    log(f"done in {seconds:.2f}s; outputs in {out}/ ; unexpected failures: 0")
    return 0


def write_report(
    out: Path,
    priced: list[dict[str, Any]],
    checks: list[Any],
    risk: list[dict[str, Any]],
    el: dict[str, Any],
    rejected: list[Any],
    seconds: float,
    mini: dict[str, Any],
) -> None:
    ok = [p for p in priced if p["status"] == "OK"]
    L = [
        "# bondforge demo report",
        "",
        "Generated from `results/*.json`; synthetic inputs only.",
        "",
        f"- bonds in input: {len(priced)}; priced: {len(ok)}; rejected as expected: {len(rejected)}",
        f"- demo wall time (this machine): {seconds:.2f}s",
        "",
        "## Prices (per 100 of face)",
        "",
        "| bond | settlement | clean | dirty | accrued |",
        "|---|---|---:|---:|---:|",
    ]
    for p in ok:
        L.append(
            f"| {p['bond_id']} | {p['settlement_date']} | {p['clean_price_per_100']:.6f} | "
            f"{p['dirty_price_per_100']:.6f} | {p['accrued_amount']:,.4f} |"
        )
    L += ["", "## Rejected rows", ""] + [f"- `{f.bond_id}`: {f.error.error_type}: {f.error.message}" for f in rejected]
    L += ["", "## Verification", "", "| id | status | check | detail |", "|---|---|---|---|"]
    L += [f"| {c.check_id} | {c.status} | {c.name} | {c.detail} |" for c in checks]
    L += [
        "",
        "## Risk (yield: ACT365F_PERIODIC at the model clean price; curve: parallel continuous zero-rate shift)",
        "",
        "| bond | YTM | yield mod. duration | yield DV01 | curve duration (y) | curve convexity | curve DV01 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in risk:
        if r["ytm"] is None:
            y = ("n/a", "n/a", "n/a")
        else:
            y = (
                f"{r['ytm'] * 100:.4f}%",
                f"{r['yield_modified_duration_years']:.4f}",
                f"{r['yield_dv01_amount']:,.4f}",
            )
        L.append(
            f"| {r['bond_id']} | {y[0]} | {y[1]} | {y[2]} | {r['curve_duration_years']:.4f} | "
            f"{r['curve_convexity']:.3f} | {r['curve_dv01_amount']:,.4f} |"
        )
    mw = mini["warm"]
    L += [
        "",
        "## Throughput (10,000 generated bonds, measured in this process)",
        "",
        f"- cold end-to-end: {mini['cold']['total_s']:.2f} s ({mini['bonds_priced']:,} priced, {mini['cash_flows']:,} cash flows)",
        f"- warm reprice, batch: {mw['batch_price']['median_s'] * 1e3:.1f} ms median over {mw['batch_price']['n']} snapshots; "
        f"scalar on the same arrays: {mw['packed_scalar_price']['median_s'] * 1e3:.0f} ms (n={mw['packed_scalar_price']['n']})",
        f"- float64 vs 50-digit Decimal on {mini['reference']['sample_size']} bonds: max abs error per 100 = "
        f"{mini['reference']['dirty_per_100_abs_error']['max']:.2e}; {mini['reference']['exceeding_tolerance']} exceed the tolerance",
        "- full workloads W1-W3 with p95 and isolated peak RSS: `make benchmark`",
    ]
    L += [
        "",
        "## Price elasticity of demand",
        "",
        f"- beta = **{el['elasticity']:.4f}**, HC3 se {el['standard_error_hc3']:.4f}, 95% CI "
        f"[{el['ci_95'][0]:.4f}, {el['ci_95'][1]:.4f}], n = {el['n_used']}, df = {el['df']}, R2 = {el['r_squared']:.3f}",
        f"- {el['identification_assumption']}",
        "",
        "| bond | demand change per +1 bp curve rate | duration used |",
        "|---|---:|---:|",
    ]
    L += [
        f"| {b['bond_id']} | {b['demand_change_pct_linear']:+.4f}% | {b['duration_used']:.3f} |"
        for b in el["rate_bridge"]
    ]
    if el.get("bridge_unavailable"):
        L += ["", "Rate bridge unavailable for:"] + [
            f"- `{u['bond_id']}` ({u['bridge']}): {u['reason']}" for u in el["bridge_unavailable"]
        ]
    L += ["", "| bond | demand change per +1 bp YTM | yield duration used |", "|---|---:|---:|"]
    L += [
        f"| {b['bond_id']} | {b['demand_change_pct_linear']:+.4f}% | {b['duration_used']:.3f} |"
        for b in el["yield_bridge"]
    ]
    (out / "report.md").write_text("\n".join(L) + "\n", encoding="utf-8")
