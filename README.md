# bondforge

A deterministic fixed-income pricing engine (Yubi Engineering Campus Challenge, **Problem 1: High-Precision Bond Pricing Engine**).

It turns bond term sheets and a market snapshot into dated cash flows, accrued interest, clean/dirty prices and rate risk, and ships a separate, statistically honest estimator of the **price elasticity of demand**. Three numerical paths are cross-checked against each other and against QuantLib: a 50-digit Decimal reference, a plain-Python float64 baseline, and a packed NumPy batch kernel.

**All input data in this repository are synthetic.** Nothing here is observed Yubi or market data.

## What it does, and what it deliberately does not

| Supported | Rejected with a typed error (never silently approximated) |
|---|---|
| Fixed-rate bullet bonds and zero-coupon bonds | floating, callable/putable, inflation-linked, convertible, amortizing, negative coupons |
| Coupon frequency 1, 2, 4, 12 per year | any other frequency |
| Day counts `ACT_360`, `ACT_365F`, `E30_360`, `ACT_ACT_ISDA`, `ACT_ACT_ICMA` | `30/360`, `ACT/ACT` and any other name (ambiguous) |
| Backward schedules anchored at maturity; EOM; short front stub; long front stub (<= 2 tenors) via `first_coupon_date` | back stubs; a `first_coupon_date` that is not on the maturity-anchored roll grid; stubs longer than 2 tenors |
| Business-day rules `UNADJUSTED`, `FOLLOWING`, `MODIFIED_FOLLOWING`, `PRECEDING` for **payment** dates (accrual dates stay unadjusted) | adjusted-accrual contracts |
| Calendars as data (weekend set + holiday list) | unknown calendar ids |
| Settlement as T+n business days, or an explicit `--settlement-date` | settlement before accrual start, on/after the final payment (`MATURED`), or inside a payment/accrual gap (entitlement there is jurisdiction-specific); ex-coupon trading |
| Curves of `CONTINUOUS_ZERO_RATE` or `DISCOUNT_FACTOR` nodes, ACT/365F time, log-linear in discount factor | extrapolation beyond the last node, duplicate/unsorted nodes, curves that do not reach the last *adjusted* payment, currency mismatch |
| YTM (`ACT365F_PERIODIC`), yield and curve duration/convexity/DV01, 9-point curve scenarios, `--shift-bp` | non-positive dirty target, yields outside (-m, 1e4] |
| Demand elasticity: log-log OLS, bond fixed effects, HC3, diagnostics, scenarios, Monte Carlo calibration | constant price, rank-deficient or ill-conditioned designs, price/quantity <= 0 (reported as exclusions), < 10 residual d.o.f. |

Numeric domain bounds that keep float64 finite and nonzero (notional, coupon >= 1e-8, redemption >= 1%, curve horizon <= 101 years, total shift <= 1.05) are enforced in `src/bondforge/models.py` and `src/bondforge/market/curve.py` and covered by unit tests.

## Quickstart

```bash
make run          # builds the pinned image from the hashed lockfile, then runs the end-to-end demo
```

Measured on the author's machine (Apple M4, Colima/Docker VM, linux/arm64) **34.7 s** from a clean copy with an empty Docker build cache (about 29 s build + 5.3 s demo; an earlier run took 38.7 s), and all 197 engine tests pass inside the container. Build time depends on your network, because dependencies are downloaded. The measured cold run used linux/arm64. The Docker build and test workflow also passed in [GitHub Actions](https://github.com/Alphanj6770/bond-pricing-engine/actions/runs/48639663322).

No network access is needed at run time, and there are no secrets or API keys.

Without Docker (Python 3.12 and [uv](https://docs.astral.sh/uv/)):

```bash
make venv         # creates .venv from requirements.lock (hash-checked)
make run-local    # the same demo, about 5 s
make test         # unit, golden, property and integration tests (oracle excluded)
make test-api     # HTTP API wrapper endpoint tests (6 tests)
make test-frontend # frontend unit tests (Vitest) + TypeScript/Vite build
make oracle       # QuantLib parity; fails if QuantLib is missing
make check        # ruff + mypy + full pytest + API tests + frontend test/build
make benchmark    # W1-W3, each in an isolated process (about 1 minute)
make montecarlo   # 500-seed elasticity calibration (a few seconds)
```

## Web Workbench (`api/` + `frontend/`)

A thin pure-stdlib HTTP wrapper (`api/`) and a React 18 + TypeScript workbench (`frontend/`) wrap the library without duplicating pricing math:

```bash
# Terminal 1: API wrapper on http://127.0.0.1:8000 (localhost only, no auth; CORS restricted to http://localhost:5173)
make serve

# Terminal 2: install pinned frontend deps with npm ci and start Vite on http://localhost:5173
cd frontend && npm ci
make web
```

The API wrapper enforces a 64 MB upload cap, keeps up to 8 compiled sessions in memory (returning `404 SessionNotFoundError` when unknown or expired), and routes `price`, `explain`, `risk`, `verify`, and `elasticity` through a shared `(settlement_date, shift_bp)` context.

## Using the CLI

```bash
python -m bondforge price --bonds sample_data/bonds.json --calendars sample_data/calendars.json \
    --market sample_data/market.json --output results/prices.json --csv results/prices.csv \
    [--settlement-date 2026-12-14] [--engine scalar|reference|batch] [--shift-bp 50] [--audit-cashflows] [--strict]
python -m bondforge explain --bond-id CORP-LONGSTUB  <same three inputs>
python -m bondforge verify  <same three inputs>
python -m bondforge elasticity --input sample_data/demand.csv --controls market_rate,liquidity_score \
    [--bonds ... --calendars ... --market ...]     # optional: adds the rate bridge
```

`--engine batch` runs the packed kernel and returns the same row-by-row output in input order; with `--audit-cashflows` the per-flow table is produced by the scalar path (the batch kernel does not emit one) and labelled `cashflows_source`.

Exit codes: `0` success; `1` partial failure under `--strict` or any failed `verify` check; `2` structural error (unreadable file, bad snapshot, settlement before valuation). Invalid bond rows never abort a batch: each is returned in input order with `status`, `error_type` and `message`.

### Input formats (schema version 1)

* `bonds.json`: `bonds[]` with `bond_id, instrument_type, currency, notional, coupon_rate, issue_date, accrual_start_date, maturity_date, coupon_frequency, day_count, calendar_id, payment_convention, curve_id`; optional `end_of_month` (false), `first_coupon_date` (null), `settlement_lag_business_days` (1), `redemption_percent` (100), `ex_coupon_days` (0, other values rejected). Zero-coupon bonds omit `coupon_rate`, `coupon_frequency` and `day_count`.
* `calendars.json`: `calendars[]` of `{calendar_id, weekend_days (Mon=0), holidays[]}`. Kept separate from market data so a new snapshot cannot change payment dates.
* `market.json`: `snapshot_id`, `valuation_date`, `curves[]` of `{curve_id, currency, quote_type, nodes[{date, value}]}`.
* `demand.csv`: `observation_id, bond_id, observed_at (timezone required), clean_price_per_100, quantity_demanded`, plus numeric control columns. Only clean prices are accepted; a `price_per_100` or dirty-price column is rejected.
* All dates are `YYYY-MM-DD`. Rates are decimals (`0.08` = 8%). Prices and amounts are exact: decimal strings are parsed into rationals, never through floats.

## Sample run

`make run` prints the stages below and writes `results/` (`prices.json/.csv`, `cashflows.csv`, `risk.csv`, `scenarios.csv`, `verify.json`, `elasticity.json`, `explain_CORP-LONGSTUB.txt`, `benchmark_mini.json`, `report.md`). Excerpt of a real run:

```
[1/7] load & validate
      25 rows: 21 accepted, 4 rejected as expected, 0 unexpected failures, 0 expected rejections missing
[3/7] verify
      PASS    I14  float64 vs 50-digit Decimal reference (per 100)  21 bonds, max |dirty diff| = 1.421e-14
      PASS    I15  batch engine equals scalar engine (per 100)  21 bonds
      PASS    I17  chunk-size independence (bit-for-bit)
[6/7] demand elasticity
      beta = -1.2845  (HC3 se 0.3321, 95% CI [-1.937, -0.632], n = 400, df = 393)
[7/7] throughput check (10,000 generated bonds)
      warm reprice 2.2 ms (batch) vs 168 ms (scalar, same arrays); max |float64 - Decimal| per 100 = 4.3e-14
```

The sample demand data were generated with a true elasticity of -1.5; the estimate above is one noisy draw. `python -m bondforge explain --bond-id CORP-LONGSTUB ...` prints a full hand-trace of a long-stub ICMA bond (schedule with exact fractions such as `72/91`, accrued derivation, discount factors, PVs and the Decimal cross-check).

## Architecture

```mermaid
flowchart LR
    B[bonds.json + calendars.json] --> C[compile_contract: periods, exact amounts]
    C --> S[resolve_settlement: eligibility, accrued]
    S --> P[compile_portfolio: packed groups]
    M[market.json] --> K[compile_market: curves]
    P --> E[price: reference / scalar / batch]
    K --> E
    E --> A[curve + yield risk, scenarios]
    D[demand.csv] --> F[elasticity fit]
    F --> J[bridge]
    A --> J
```

| Module | Role |
|---|---|
| `conventions/` | month arithmetic (no roll drift), business-day calendars, day counts returning exact `Fraction`s |
| `contract/schedule.py`, `settlement.py` | maturity-anchored schedule, stubs, ICMA reference periods, eligibility, accrued, entitlement-gap rule |
| `market/curve.py` | curve compilation, log-linear interpolation, explicit domain checks |
| `pricing/reference.py` | Decimal reference, explicit context (never the ambient one) |
| `pricing/scalar.py`, `batch.py` | float64 baseline; packed ragged-array kernel (`offsets`, `np.add.reduceat`, unique-date dedup, bond-aligned chunks, scenario matrix) |
| `analytics/` | YTM (log-space Brent), yield risk, curve risk, demand bridge |
| `demand/` | elasticity (QR, HC3), seeded synthetic data, Monte Carlo |
| `verify.py`, `explain.py`, `bench.py`, `demo.py`, `cli.py` | runtime checks, hand-trace, benchmarks, orchestration |

Three lifetimes are explicit: **contract** (market-independent), **settlement** (eligibility and accrued) and **market** (curves). There is no cache. The caller rebuilds whichever object changed, and the engine refuses incompatible reuse (for example a portfolio resolved for one valuation date priced against a market valued on another) with a `SettlementError`.

## Verification

* **197 tests in the local engine suite** (`tests/`, plus 6 HTTP wrapper tests in `api/test_endpoints.py` and 5 frontend unit tests in `frontend/src/`): hand-derived golden fixtures (`tests/golden`), unit, deterministic Hypothesis property tests (`derandomize=True`; random contracts must price with invariants intact or fail with a typed error), CLI/integration, and the QuantLib oracle.
* **QuantLib oracle** (`make oracle`, writes `results/oracle_matrix.csv`): bonds are rebuilt from the raw term sheet. 288 of the 288 comparable checks match across 32 fixtures, plus one documented convention difference: unadjusted schedule dates, payment dates, coupon amounts, settlement dates, accrued, clean/dirty (<= 1e-8 per 100) and YTM (<= 1e-9). That difference, `G3b`, is classified `UNSUPPORTED_BY_COMPARISON` (not a failed test): for a first coupon clamped to a short month QuantLib projects the stub's ICMA reference period back from that clamped date, while this engine uses the maturity-anchored grid (`23/186` vs `11/93`). The test asserts QuantLib's actual behaviour so the difference cannot go stale.
* **Tolerance policy** (fixed before the held-out checks): float64 vs Decimal `|diff| <= 1e-9 + 1e-10*|ref|` per 100; day counts and schedules by exact equality. Measured errors are far inside this, see below.
* `python -m bondforge verify` runs the checks that make sense on *your* inputs and reports `PASS`/`FAIL`/`NOT_RUN` with the number of bonds each check covered (it is not the full regression suite). A resolved bond that cannot be priced (for example a missing curve) makes the `PRICE` check, and the exit code, fail; it is never dropped silently.

## Measured results

From `make benchmark` (`results/benchmark.md`): Apple M4, 10 cores, 16 GB, macOS, Python 3.12.16, NumPy 2.5.5, one thread, each workload in its own process; seeded synthetic portfolios with mixed frequencies, day counts, calendars, stubs and curves.

| workload | priced / input | cash flows | cold end-to-end | warm batch reprice (median, p95, n) | scalar on the same arrays | speedup | peak RSS |
|---|---:|---:|---:|---|---:|---:|---:|
| W1 | 999 / 1,000 | 66,759 | 0.30 s | 0.5 ms (0.5 ms, 50) | 16 ms | 33x | 85 MB |
| W2 | 9,972 / 10,000 | 664,778 | 3.60 s | 2.2 ms (2.4 ms, 30) | 169 ms | 78x | 529 MB |
| W3 | 99,733 / 100,000 | 6,714,089 | 35.56 s | 16.8 ms (18.1 ms, 30) | 1,739 ms (n=3, so no p95) | 103x | 4,018 MB |

* Accuracy vs the 50-digit reference (W3, 2,000 sampled bonds): max error **8.5e-14** per 100, median 3.6e-15; 0 exceed the tolerance. Batch and scalar agree to 7e-16 relative on every priced bond.
* Honest caveats: the "scalar" baseline is a straightforward Python loop over the same compiled arrays (no date dedup), so the speedup is mostly the cost of interpreting Python; unique-date dedup is *slower* at 1k bonds (0.85x) and 2.6x faster at 100k; pricing 9 shocks in one matrix pass is 2.1x faster at 1k but **1.0x at 100k** (memory-bound).
* Where the cold time goes at 100k: contract compilation 25.7 s, settlement resolution 6.6 s, packing 3.2 s, pricing 0.02 s. The exact-rational Python contract layer is the 10x bottleneck, and it is also why peak memory is about 4 GB.
* Decimal reference throughput is about 1,200 bonds/s.

**Elasticity estimator** (`make montecarlo`, 500 held-out seeds per cell, 0 failed fits, true beta -1.5, bond fixed effects and two controls):

| design | n | bias | RMSE | 95% CI coverage (MC SE) |
|---|---:|---:|---:|---:|
| exogenous | 200 / 1000 | -0.009 / -0.004 | 0.474 / 0.209 | 0.968 (0.008) / 0.952 (0.010) |
| heteroskedastic | 200 / 1000 | -0.025 / -0.023 | 1.370 / 0.629 | 0.960 (0.009) / 0.944 (0.010) |
| endogenous (unobserved demand shock moves price) | 200 / 1000 | +0.349 / +0.339 | 0.656 / 0.412 | 0.902 (0.013) / **0.698** (0.021) |

When price variation is exogenous the intervals are calibrated (slightly conservative at n=200). When an unobserved shock moves both price and quantity, OLS is biased and the interval's coverage collapses as n grows: a narrow interval is not evidence of causality.

## Demand elasticity: what the number means

`beta` is the conditional association between log quantity and log **clean** price, given bond fixed effects and controls. It is a causal demand elasticity only if price variation is exogenous (for example randomised quotes). HC3 assumes independent errors and does not address serial or cross-sectional dependence or endogeneity. The synthetic experiments validate the *estimator*; they say nothing about real market demand. The demand-to-rate bridge reports the model-implied `% change in demand per +1 bp` as `-beta * D * P_dirty / P_clean * 1e-4`, separately for a curve shock (curve duration) and a yield shock (yield duration), and carries the same caveat.

## Known limitations and extension points

* **Clean price can be negative.** `clean = dirty - accrued` is a valid curve-pricing result even when it is not positive, but the log-price demand response is undefined there. The demand report keeps the fitted model and other bonds' results and lists that bond under `bridge_unavailable` with the reason.

* Scope is as tabulated above. Adding a day count is one function plus one registry entry in `conventions/daycount.py` with independent fixtures; calendars are data; settlement and spread are flags.
* The entitlement-gap rule rejects some settlement dates a market might accept; this is deliberate.
* YTM is the explicitly named `ACT365F_PERIODIC` convention, not the street ICMA yield; the two differ for irregular periods.
* HC3 intervals are validated only for independent errors. Cluster-robust and instrumental-variable estimation are not implemented.
* Single process. Process-level parallelism by `(curve, settlement)` group is the intended scaling step but is not built (see `SUBMISSION.md`).
* Tested on macOS arm64 (local venv) and linux/arm64 (container). Not tested on amd64.

## Repository

`REASONS.md` records which design review items were adopted or declined and why; `AI_AUDIT.md` logs the AI-generated defects that actually occurred. Local planning drafts (`FINAL_PLAN.md`, `PLAN.md`, `PLAN2.md`, `YUBI_BOND_PRICING_PLAN.md`) are git-ignored.
