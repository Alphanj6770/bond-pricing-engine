"""Command-line interface. Thin orchestration only; no maths lives here."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from bondforge import __version__
from bondforge.errors import BondforgeError, ValidationError
from bondforge.io import parse_date


def _inputs(p: argparse.ArgumentParser) -> None:
    p.add_argument("--bonds", required=True)
    p.add_argument("--calendars", required=True)
    p.add_argument("--market", required=True)
    p.add_argument("--settlement-date", help="explicit settlement date (YYYY-MM-DD); overrides T+n")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bondforge", description="Deterministic bond pricing engine")
    p.add_argument("--version", action="version", version=f"bondforge {__version__}")
    sub = p.add_subparsers(dest="command")
    bm = sub.add_parser("benchmark", help="run the benchmark workloads (each in an isolated process)")
    bm.add_argument("--workloads", default="W1,W2,W3")
    bm.add_argument("--out", default="results")
    bm.add_argument("--seed", type=int, default=20261210)
    bm.add_argument("--worker", help="internal: run one workload in this process and print JSON")
    mc = sub.add_parser("montecarlo", help="elasticity estimator calibration over many seeds")
    mc.add_argument("--seeds", type=int, default=500)
    mc.add_argument("--out", default="results")
    sub.add_parser("smoke", help="one-line health check")
    d = sub.add_parser("demo", help="end-to-end demo on sample data")
    d.add_argument("--data", default="sample_data")
    d.add_argument("--out", default="results")
    pr = sub.add_parser("price", help="price a portfolio")
    _inputs(pr)
    pr.add_argument("--output", default="results/prices.json")
    pr.add_argument("--csv", help="also write a CSV summary")
    pr.add_argument("--engine", choices=["scalar", "reference", "batch"], default="scalar")
    pr.add_argument(
        "--shift-bp", type=int, default=0, help="parallel continuous zero-rate shift in bp (e.g. credit spread)"
    )
    pr.add_argument("--audit-cashflows", action="store_true")
    pr.add_argument("--strict", action="store_true", help="non-zero exit if any row fails")
    pr.add_argument(
        "--workers",
        type=int,
        default=1,
        help="worker processes for large portfolios (>= 2,000 rows); output is identical to --workers 1",
    )
    an = sub.add_parser("analyze", help="relative value and risk: YTM, Z-spread, parallel and key-rate durations")
    _inputs(an)
    an.add_argument("--quotes", help="CSV with bond_id,clean_price_per_100 (market quotes); optional")
    an.add_argument("--output", default="results/analytics.json")
    an.add_argument("--csv", help="also write a one-row-per-bond CSV summary")
    an.add_argument("--key-rates-csv", help="also write the long-format key-rate table")
    an.add_argument("--strict", action="store_true", help="non-zero exit if any row or quote could not be analysed")
    ea = sub.add_parser(
        "evaluate-all", help="price, verify, risk, explain (+ optional analytics/elasticity) into a new directory"
    )
    from bondforge.evaluate import add_arguments as _evaluate_arguments

    _evaluate_arguments(ea)
    bs = sub.add_parser(
        "bootstrap", help="build a discount curve from deposits / discount factors / zero rates / par-coupon quotes"
    )
    bs.add_argument("--quotes", required=True, help="JSON file of instruments (see examples/valid/bootstrap)")
    bs.add_argument("--market-out", required=True, help="market.json-compatible snapshot holding the curve")
    bs.add_argument("--report", help="also write the bootstrap report (nodes, residuals, provenance)")
    bs.add_argument("--snapshot-id", default="bootstrapped")
    ex = sub.add_parser("explain", help="hand-trace one bond")
    _inputs(ex)
    ex.add_argument("--bond-id", required=True)
    v = sub.add_parser("verify", help="runtime invariant and reference-parity checks on your inputs")
    _inputs(v)
    v.add_argument("--strict", action="store_true", help="any row rejected before pricing is a failure")
    v.add_argument(
        "--expect-rejected",
        default=None,
        help="comma-separated bond_ids that MUST be rejected (and no others); implies --strict",
    )
    e = sub.add_parser("elasticity", help="fit price elasticity of demand")
    e.add_argument("--input", required=True)
    e.add_argument("--controls", default="", help="comma-separated numeric control columns")
    e.add_argument(
        "--instruments",
        default="",
        help="comma-separated instrument columns: also fit 2SLS with first-stage F, endogeneity and Sargan tests",
    )
    e.add_argument(
        "--cluster-by-bond",
        action="store_true",
        help="with --instruments: cluster-robust 2SLS standard errors by bond (needs at least 10 bonds)",
    )
    e.add_argument("--output", default="results/elasticity.json")
    e.add_argument("--bonds"), e.add_argument("--calendars"), e.add_argument("--market")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return _run(args, parser)
    except BondforgeError as e:
        print(f"error [{e.error_type}]: {e.message}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "smoke":
        print(f"bondforge {__version__} ok")
        return 0
    if args.command == "benchmark":
        from bondforge import bench

        if args.worker:
            n, reps, sreps, sample = bench.WORKLOADS[args.worker]
            print(json.dumps(bench.run_workload(n, args.seed, reps, sreps, sample), allow_nan=False))
            return 0
        names = [w for w in args.workloads.split(",") if w]
        unknown = [w for w in names if w not in bench.WORKLOADS]
        if unknown:
            print(f"error: unknown workloads {unknown}; choose from {sorted(bench.WORKLOADS)}", file=sys.stderr)
            return 2
        report = bench.run_all(names, args.out, args.seed)
        print((Path(args.out) / "benchmark.md").read_text())
        return 0 if all(w["reference"]["exceeding_tolerance"] == 0 for w in report["workloads"].values()) else 1
    if args.command == "montecarlo":
        from bondforge.demand import montecarlo

        montecarlo.run_and_write(args.seeds, args.out)
        return 0
    if args.command == "bootstrap":
        from bondforge import demo as D
        from bondforge.io import load_json
        from bondforge.market.bootstrap import bootstrap, parse_bootstrap_input

        valuation, quote_set, meta = parse_bootstrap_input(load_json(args.quotes))
        curve = bootstrap(valuation, quote_set, **meta)  # type: ignore[arg-type]
        Path(args.market_out).parent.mkdir(parents=True, exist_ok=True)
        D.dump(Path(args.market_out), curve.market_document(args.snapshot_id))
        if args.report:
            Path(args.report).parent.mkdir(parents=True, exist_ok=True)
            D.dump(Path(args.report), curve.to_dict())
        print(
            f"bootstrapped {len(curve.nodes)} nodes for {curve.curve_id}; max repricing residual "
            f"{curve.max_abs_residual:.1e}; wrote {args.market_out}"
        )
        for w in curve.warnings:
            print(f"  warning: {w}", file=sys.stderr)
        return 0
    if args.command == "evaluate-all":
        from bondforge.evaluate import evaluate_all

        return evaluate_all(args)
    from bondforge import demo as D
    from bondforge.pipeline import compile_rows, resolve_rows

    if args.command == "demo":
        return D.run_demo(args.data, args.out)
    if args.command == "elasticity":
        rows = market = None
        given = [f for f in ("bonds", "calendars", "market") if getattr(args, f)]
        if given and len(given) != 3:  # the bridge needs all three inputs; refuse before fitting or writing anything
            missing = [f"--{f}" for f in ("bonds", "calendars", "market") if f not in given]
            raise ValidationError(
                "the demand-to-rate bridge needs all three of --bonds, --calendars and --market (or none of them "
                f"for a demand-only fit); missing {', '.join(missing)}"
            )
        if given:
            specs, cals, market = D.load_inputs(args.bonds, args.calendars, args.market)
            rows = resolve_rows(compile_rows(specs, cals), market)
        controls = tuple(c for c in args.controls.split(",") if c)
        instruments = tuple(c for c in args.instruments.split(",") if c)
        report = D.elasticity_report(args.input, controls, rows, market, instruments, args.cluster_by_bond)
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        D.dump(Path(args.output), report)
        print(
            f"beta = {report['elasticity']:.4f} (HC3 se {report['standard_error_hc3']:.4f}), "
            f"n = {report['n_used']}; wrote {args.output}"
        )
        print("NOTE: association, not a causal estimate unless price variation is exogenous")
        if "iv_2sls" in report:
            iv = report["iv_2sls"]
            fs, en = iv["first_stage"], iv["endogeneity_test"]
            f_txt = "unavailable" if fs["robust_f"] is None else f"{fs['robust_f']:.1f}"
            p_txt = "unavailable" if en["p_value"] is None else f"{en['p_value']:.3g}"
            weak_txt = (
                " (WEAK)" if fs["weak_instrument"] else " (strength unknown)" if fs["weak_instrument"] is None else ""
            )
            print(
                f"2SLS beta = {iv['elasticity']:.4f} ({iv['covariance']} se {iv['standard_error_hc1']:.4f}, 95% CI "
                f"[{iv['ci_95'][0]:.3f}, {iv['ci_95'][1]:.3f}]); first-stage robust F = {f_txt}{weak_txt}; "
                f"endogeneity p = {p_txt}"
            )
            ar = iv["weak_iv_robust"]
            if ar["confidence_set_95"] is not None:
                print(f"Anderson-Rubin 95% set (weak-IV robust): {ar['confidence_set_95']} unbounded={ar['unbounded']}")
        return 0

    specs, cals, market = D.load_inputs(args.bonds, args.calendars, args.market)
    settle = parse_date(args.settlement_date, "settlement_date") if args.settlement_date else None
    if args.command == "price":
        from bondforge.parallel import price_portfolio

        priced = price_portfolio(
            specs,
            cals,
            market,
            settlement_date=settle,
            engine=args.engine,
            shift_bp=args.shift_bp,
            audit=args.audit_cashflows,
            workers=args.workers,
        )
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        D.dump(Path(args.output), priced)
        if args.csv:
            D.write_csv(Path(args.csv), priced, D.PRICE_COLS)
        bad = [r for r in priced if r["status"] != "OK"]
        print(f"{len(priced) - len(bad)} priced, {len(bad)} not priced; wrote {args.output}")
        for r in bad:
            print(f"  {r['bond_id']}: {r['status']} {r.get('error_type')}: {r.get('message')}", file=sys.stderr)
        if args.strict and not priced:
            print("error: --strict and the portfolio has no bond rows (nothing was priced)", file=sys.stderr)
            return 1
        return 1 if (bad and args.strict) else 0
    resolved = resolve_rows(compile_rows(specs, cals), market, settle)
    if args.command == "analyze":
        from bondforge.analyze import SUMMARY_COLS, analyze_rows, load_quotes, write_key_rates_csv

        quotes = load_quotes(args.quotes) if args.quotes else None
        report = analyze_rows(resolved, market, quotes)
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        D.dump(Path(args.output), report)
        if args.csv:
            D.write_csv(Path(args.csv), report["rows"], SUMMARY_COLS)
        if args.key_rates_csv:
            write_key_rates_csv(Path(args.key_rates_csv), report)
        rows = report["rows"]
        bad = [r for r in rows if r["status"] != "OK" or "quote_error" in r]
        print(
            f"{report['n_ok']} analysed ({report['n_quoted']} with a market quote), {len(rows) - report['n_ok']} not "
            f"analysed; wrote {args.output}"
        )
        for r in rows:
            if r["status"] == "OK" and "z_spread_bp" in r:
                print(
                    f"  {r['bond_id']:<18} clean {r['market_clean_per_100']:>10.4f}  model {r['model_clean_per_100']:>10.4f}  "
                    f"Z {r['z_spread_bp']:>8.2f} bp  YTM {100 * r['ytm']:>7.4f}%  KRD sum {r['krd_sum']:>7.4f}"
                )
        for r in bad:
            print(
                f"  {r['bond_id']}: {r.get('error_type') or ''} {r.get('message') or r.get('quote_error')}",
                file=sys.stderr,
            )
        for q in report["unmatched_quotes"]:
            print(f"  quote for unknown bond_id {q!r} ignored", file=sys.stderr)
        if args.strict and (bad or report["unmatched_quotes"] or not rows):
            return 1
        return 0
    if args.command == "explain":
        from bondforge.contract.settlement import ResolvedBond
        from bondforge.explain import explain_bond

        match = [
            x
            for x in resolved
            if (x.contract.spec.bond_id if isinstance(x, ResolvedBond) else x.bond_id) == args.bond_id
        ]
        if not match:
            print(f"error: bond_id {args.bond_id!r} not found", file=sys.stderr)
            return 2
        target = match[0]
        if not isinstance(target, ResolvedBond):
            print(f"error [{target.error.error_type}]: {target.error.message}", file=sys.stderr)
            return 2
        print(explain_bond(target, market.curve(target.contract.spec.curve_id)))
        return 0
    if args.command == "verify":
        from bondforge.verify import overall_outcome, run_verification, summarize

        expected = None
        if args.expect_rejected is not None:
            expected = {x.strip() for x in args.expect_rejected.split(",") if x.strip()}
        elif args.strict:
            expected = set()
        checks = run_verification(resolved, market, cals, expected_rejected=expected)
        for c in checks:
            print(f"{c.status:<7} {c.check_id:<4} {c.name}  {c.detail}")
        npass, nfail, nrun = summarize(checks)
        outcome = overall_outcome(checks)
        print(
            f"{npass} passed, {nfail} failed, {nrun} not run -> {outcome} "
            "(runtime checks only; see the test suite for the rest)"
        )
        return 0 if outcome == "PASS" else 1
    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
