# bondforge

**Yubi Engineering Campus Challenge — Problem 1: High-Precision Bond Pricing Engine.**
Deterministic fixed-income pricer (term sheets + calendars + zero/discount curve → dated cash flows, accrued interest, clean/dirty prices, YTM/duration/convexity/DV01, Z-spread, key-rate DV01) paired with a separate log-log & 2SLS demand-elasticity estimator. Three engines share compiled inputs: 50-digit `Decimal` reference, `float64` scalar, and a packed NumPy batch kernel cross-checked against QuantLib 1.44.

### Evaluator Quick-Run (No Servers, Databases, or Frontend Required)

```bash
make run                                             # cold Docker build + offline demo -> runs/demo-*/ (43.5 s on hosted x86-64 CI)
make evaluate IN=tests/fixtures/unseen_zero          # read-only custom portfolio pricing -> runs/evaluate-*/ (1.04 s on CI)
make evaluate-all IN=examples/valid/irregular_coupon # price + verify + risk + explain (+ manifest.json) -> runs/evaluate-all-*/
make check                                           # ruff + mypy + full pytest + API tests + frontend tests/build
make oracle                                          # QuantLib 1.44 parity suite (288/288 comparable checks + 1 documented ICMA stub diff)
```

- **Outputs:** `make run` writes `prices.json/.csv`, `cashflows.csv`, `risk.csv`, `scenarios.csv`, `verify.json`, `elasticity.json`, `explain_CORP-LONGSTUB.txt`, `benchmark_mini.json`, `report.md` into a fresh `runs/demo-*/` directory. `make evaluate-all` writes `prices.json/.csv`, `verify.json`, `risk.csv`, `scenarios.csv`, `explain_<bond_id>.txt` (plus `analytics.*`/`key_rates.csv` and `elasticity.json` when `quotes.csv`/`demand.csv` are present), and an atomic `manifest.json` last.
- **Supported conventions:** `FIXED_RATE_BULLET` & `ZERO_COUPON`; frequencies `1, 2, 4, 12`; day counts `ACT_360`, `ACT_365F`, `E30_360`, `US_30_360`, `ACT_ACT_ISDA`, `ACT_ACT_ICMA`, `ACT_ACT_AFB`; maturity-anchored backward schedules with EOM & short/long front stubs; `UNADJUSTED`, `FOLLOWING`, `MODIFIED_FOLLOWING`, `PRECEDING` payment rules; `CONTINUOUS_ZERO_RATE` & `DISCOUNT_FACTOR` curves (log-linear DF, no extrapolation). Unsupported contracts fail with typed errors.
- **Headline verified metrics (`6e27090`, Apple M4, single thread, synthetic):** 100k inputs (`6.7M` flows) → **37.97 s** cold, **16.8 ms** median warm batch reprice (**101.8×** vs packed scalar, **3.1 GiB** peak RSS, max reference diff **8.53e-14** per 100); 50k parallel on Linux 4-CPU: **47.74 s → 13.66 s** (**3.49×**, byte-identical).
- **Docs:** [SUBMISSION.md](SUBMISSION.md) · [docs/DATA_CONTRACT.md](docs/DATA_CONTRACT.md) · [docs/VALIDATION_EVIDENCE.md](docs/VALIDATION_EVIDENCE.md) · [docs/PERFORMANCE_NOTES.md](docs/PERFORMANCE_NOTES.md) · [docs/DEFENSE_GUIDE.md](docs/DEFENSE_GUIDE.md) · [AI_AUDIT.md](AI_AUDIT.md). The React workbench (`api/` + `frontend/`) is optional and not required for automated evaluation.

The demo, throughput benchmarks, and demand study use synthetic data. A separate regression checks three Government of India Treasury bills against an RBI auction.

## What it does, and what it deliberately does not

| Supported | Rejected with a typed error (never silently approximated) |
|---|---|
| Fixed-rate bullet bonds and zero-coupon bonds | floating, callable/putable, inflation-linked, convertible, amortizing, negative coupons |
| Coupon frequency 1, 2, 4, 12 per year | any other frequency |
| Day counts `ACT_360`, `ACT_365F`, `E30_360`, `US_30_360` (30U/360 bond basis), `ACT_ACT_ISDA`, `ACT_ACT_ICMA`, `ACT_ACT_AFB` | `30/360`, `ACT/ACT`, 30E/360 ISDA, ACT/365L and any other name (ambiguous or context-dependent) |
| Backward schedules anchored at maturity; EOM; short front stub; long front stub (<= 2 tenors) via `first_coupon_date` | back stubs; a `first_coupon_date` that is not on the maturity-anchored roll grid; stubs longer than 2 tenors |
| Business-day rules `UNADJUSTED`, `FOLLOWING`, `MODIFIED_FOLLOWING`, `PRECEDING` for **payment** dates (accrual dates stay unadjusted) | adjusted-accrual contracts |
| Calendars as data (weekend set + holiday list) | unknown calendar ids |
| Settlement as T+n business days, or an explicit `--settlement-date` | settlement before accrual start, on/after the final payment (`MATURED`), or inside a payment/accrual gap (entitlement there is jurisdiction-specific); ex-coupon trading |
| Curves of `CONTINUOUS_ZERO_RATE` or `DISCOUNT_FACTOR` nodes, ACT/365F time, log-linear in discount factor | extrapolation beyond the last node, duplicate/unsorted nodes, curves that do not reach the last *adjusted* payment, currency mismatch |
| YTM (`ACT365F_PERIODIC`), yield and curve duration/convexity/DV01, 9-point curve scenarios, `--shift-bp` | non-positive dirty target, yields outside (-m, 1e4] |
| Z-spread over the bond's own curve from a clean quote; key-rate (node) durations and KR-DV01 with a portfolio ladder (`analyze`) | quotes needing a spread outside ±105% (`SpreadOutOfDomainError`), duplicate/non-positive quotes |
| Demand elasticity: log-log OLS, bond fixed effects, HC3, diagnostics, scenarios, Monte Carlo calibration | constant price, rank-deficient or ill-conditioned designs, price/quantity <= 0 (reported as exclusions), < 10 residual d.o.f. |
| 2SLS elasticity with instruments: HC1 (or cluster-robust by bond, >= 10 bonds), robust first-stage F (a heuristic: weak if < 10), Durbin-Wu-Hausman test, Sargan (homoskedastic) and Hansen J (robust, two-step GMM) over-identification, Anderson-Rubin weak-instrument-robust set (exact for one instrument; analytic tails plus a labelled numerical search for several) | instruments constant within bonds, a column used as both control and instrument, zero first-stage power, fewer than 10 clusters; undefined statistics are `null` with a reason, never `inf` or p = 0 |
| Curve bootstrapping (`bootstrap`): deposits, discount factors, zero rates, par coupons -> a log-linear DF curve, with repricing residuals and provenance | duplicate or conflicting maturities, quotes with no solution, other interpolation schemes |
| `evaluate-all`: price + verify + risk + explain (+ analytics, elasticity) on an unseen portfolio with an atomic, hashed `manifest.json` | a non-empty output directory |
| Process-parallel pricing (`price --workers N`), byte-identical to serial | (none: below 2,000 rows it stays serial) |

Numeric domain bounds that keep float64 finite and nonzero (notional, coupon >= 1e-8, redemption >= 1%, curve horizon <= 101 years, total shift <= 1.05) are enforced in `src/bondforge/models.py` and `src/bondforge/market/curve.py` and covered by unit tests.

### RBI Treasury-bill fixture

The 17 September 2025 auction supplies three cut-off yields and prices per INR 100. The issue and settlement date is 18 September 2025. The fixture converts each simple ACT/365 yield to a discount factor using `1 / (1 + yield × days / 365)` and reprices the 91-, 182-, and 364-day bills with all three engines. It checks agreement to four price decimals. The curve is derived from the same auction's yields, so this tests quote conversion and zero-coupon pricing. [RBI auction results](https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=61226) · [RBI 91-day issue table](https://www.rbi.org.in/Scripts/PublicationsView.aspx?id=24043) · [182-day table](https://www.rbi.org.in/Scripts/PublicationsView.aspx?id=24044) · [364-day table](https://www.rbi.org.in/Scripts/PublicationsView.aspx?id=24045)

Each bill has one INR 100 redemption on maturity, no coupon, and zero accrued interest. All three selected bills passed. The batch and QuantLib 1.44 values agree within INR 1e-12 per 100. The independent calculation used QuantLib’s simple-compounded ACT/365F `InterestRate.discountFactor`. Government coupon bonds and corporate bonds were excluded from this fixture because their exact payment, holiday, and accrual conventions were outside the verified source set.

| Bill | Maturity | BondForge and QuantLib per 100 | RBI cut-off per 100 | Model minus cut-off |
|---|---|---:|---:|---:|
| 91-day | 2025-12-18 | 98.647897858161 | 98.6479 | −0.00000214 |
| 182-day | 2026-03-19 | 97.281400630421 | 97.2814 | +0.00000063 |
| 364-day | 2026-09-17 | 94.679520406778 | 94.6795 | +0.00002041 |

```bash
.venv/bin/python -m pytest -q tests/integration/test_rbi_tbill_auction.py
```

## Quickstart

Reference: [docs/DATA_CONTRACT.md](docs/DATA_CONTRACT.md) (units, schemas, command matrix, limits), [docs/VALIDATION_EVIDENCE.md](docs/VALIDATION_EVIDENCE.md) (what each test proves and what is not covered), [docs/PERFORMANCE_NOTES.md](docs/PERFORMANCE_NOTES.md) (profile and what was deliberately left alone).

```bash
make run          # builds the pinned image from the hashed lockfile, then runs the end-to-end demo OFFLINE
```

`make run` = `docker build`, then `docker run --network none` with a fresh writable mount. Each invocation creates a **new** directory `runs/demo-<UTC time>.<random>/` (gitignored; the exact absolute host path is printed on the last line, and paths containing spaces work). A failed run exits nonzero, keeps its own directory with a `DEMO_FAILED.txt` that lists the problems, writes no `report.md`, and cannot be mistaken for an earlier success. The demo exits 0 only if the final 25 pricing rows reconcile one-for-one with the inputs and the trusted `sample_data/expected_invalid.json` (21 priced; 4 rejected with the expected error types), the verifier outcome is `PASS`, and every stage ran. Artifacts per run: `prices.json/.csv`, `cashflows.csv`, `risk.csv`, `scenarios.csv`, `verify.json`, `elasticity.json`, `explain_CORP-LONGSTUB.txt`, `benchmark_mini.json`, `report.md`. To check them: `python3 scripts/check_run_artifacts.py demo runs/demo-...`.

Tested on Apple M4, Colima (linux/arm64), Docker server 29.5.2, from a clean copy whose path contains spaces:

| What | Result |
|---|---|
| `timeout 180s make run`, empty build cache (build + offline demo) | **82.5 s**, exit 0, artifacts check OK (an earlier no-cache run of the previous revision: 49 s; build time varies with the network, and one attempt failed with a PyPI read timeout, which is not a code failure) |
| Same image, default command, `docker run --network none bondforge:latest` | 10.1 s demo, `unexpected failures: 0` |
| Warm kernel / sample process / cold build+run | separate numbers: see `results/benchmark.md` (warm), the demo log (process, about 10 s here) and the first row (cold build+run) |
| Damaged sample (a bond pointing at a missing curve) | `make run` exits 2 (docker exit 1), new directory with `DEMO_FAILED.txt`, earlier run directory untouched |
| In-image tests (earlier ARM64 rehearsal) | 379 passed, 1 skipped (`make`/Makefile are not in the image); API tests 8 passed, 1 skipped (committed `results/` evidence is not in the image) |

On the native x64 GitHub runner at `594601c` ([run 49017172222](https://github.com/Alphanj6770/bond-pricing-engine/actions/runs/49017172222)), a cold `make run` built a Linux AMD64 image and completed in **43.5 s** (8.22 s in-container demo), followed by mounted-input `make evaluate` (1.04 s) and `make evaluate-all` on the same image. Earlier historical measurement at `b77e304` ([48905062104](https://github.com/Alphanj6770/bond-pricing-engine/actions/runs/48905062104)): 48.91 s cold `make run`.

**Failure semantics of the demo.** Three outcomes, so a failure is never mistaken for success:

* *Input cannot be loaded* (missing or malformed `bonds.json`, `calendars.json`, `market.json` or `expected_invalid.json`): a typed `error [...]` on stderr and exit **2**, before any stage runs.
* *A stage fails or the results do not reconcile* (a priced/rejected row that differs from `expected_invalid.json` by id, error type **or count**, no priced bond, verifier outcome not `PASS`, a risk or explain failure, an unreadable or damaged `demand.csv`): the demo keeps the valid partial evidence, prints `FAILED:` with each problem, writes **`DEMO_FAILED.txt`** (the collected stage failures), writes no `report.md`, and exits **1**.
* *Everything reconciles*: exit **0**, a single `done in ...; unexpected failures: 0` line, and `report.md`.

`scripts/check_run_artifacts.py demo RUN_DIR --log LOG` is the strict check CI uses: all ten files present and non-empty, no `DEMO_FAILED.txt`, 25 rows with 21 priced and the four expected rejection types, exactly one completion line ending in `unexpected failures: 0`, and a `verify.json` envelope with outcome `PASS`, non-empty checks whose counts match the envelope, every mandatory check (taken from `bondforge.verify.MANDATORY`, so run it where `bondforge` is installed, as CI does inside the image) passing, and the expected-rejection check passing.

### Price your own inputs (mounted, read-only)

The same image prices any `bonds.json` / `calendars.json` / `market.json` (schema version 1) with the existing `price` command. Only a fresh output directory is writable:

```bash
make evaluate IN=tests/fixtures/unseen_zero      # builds the image if it is missing; REFUSES a stale image (ALLOW_STALE=1 overrides)
make evaluate-fresh IN=...                        # rebuild from the current tree first
make evaluate-all IN=examples/valid/irregular_coupon   # the general evaluator: manifest.json, optional quotes.csv / demand.csv in IN
```

which is, with the host paths resolved by the shell:

```bash
out=$(scripts/new_run_dir.sh runs evaluate)       # fresh directory, absolute path
docker run --rm --network none --user "$(id -u):$(id -g)" \
  --mount "type=bind,source=$(cd tests/fixtures/unseen_zero && pwd -P),target=/input,readonly" \
  --mount "type=bind,source=$out,target=/out" \
  bondforge:latest python -m bondforge price \
  --bonds /input/bonds.json --calendars /input/calendars.json --market /input/market.json \
  --engine batch --strict --output /out/prices.json --csv /out/prices.csv
```

`tests/fixtures/unseen_zero` is a one-year INR 1,000 zero-coupon with a discount factor of 0.95. Observed (tested on the image above): 1 priced, settlement 2027-01-01, clean = dirty = 950, accrued 0, clean price per 100 = 95, exit 0; `python3 scripts/check_run_artifacts.py custom runs/evaluate-...` re-checks it. Exit codes: `0` every row priced; `1` any row not priced, or an empty portfolio (`--strict`); `2` unreadable or malformed input. Use `--shift-bp`/`--settlement-date` as usual. Other commands take the same three inputs as separate invocations: `verify` (`--strict`, `--expect-rejected`), `explain --bond-id ID`, and `elasticity --input demand.csv [--bonds --calendars --market]`; the three bridge flags are all-or-none (a partial set exits 2 before anything is fitted or written). No sidecar file, sample bond id or demand data is needed to price your own portfolio.

The demo's artifacts live under `runs/`, not `results/`. `results/` holds committed evidence (`benchmark.*`, `montecarlo.*`, `oracle_matrix.csv`), which `make clean` never deletes (it removes `runs/` and the demo files listed in the Makefile's `GENERATED`). The workbench and `npm run sync-mocks` read the demo files from `results/`: produce them with `make run-local` (or `python -m bondforge demo`, whose default output directory is `results`), then run `npm run sync-mocks`.

Without Docker (Python 3.12 and [uv](https://docs.astral.sh/uv/)):

```bash
make venv         # creates .venv from requirements.lock (hash-checked)
make run-local    # the same demo, about 5 s
make test         # unit, golden, property and integration tests (oracle excluded)
make test-api     # HTTP API wrapper endpoint tests
make test-frontend # frontend unit tests (Vitest) + TypeScript/Vite build
make oracle       # QuantLib parity; fails if QuantLib is missing
make check        # ruff + mypy + full pytest + API tests + frontend test/build
make benchmark    # W1-W3, each in an isolated process (about 1 minute)
make montecarlo   # 500-seed elasticity calibration, OLS and 2SLS (about 10 s)
make analyze      # YTM, Z-spread and key-rate risk for the sample portfolio and sample_data/quotes.csv
make bench-parallel # 1/2/4-worker end-to-end pricing, checked identical to serial (several minutes)
```

## Web Workbench (`api/` + `frontend/`)

A thin pure-stdlib HTTP wrapper (`api/`) and a React 18 + TypeScript workbench (`frontend/`) wrap the library without duplicating pricing math:

```bash
# Terminal 1: API wrapper on http://127.0.0.1:8000 (localhost only, no auth; CORS restricted to http://localhost:5173)
make serve

# Terminal 2: install pinned frontend deps with npm ci and start Vite on http://localhost:5173
(cd frontend && npm ci)
make web
```

The API wrapper enforces a 64 MB upload cap, a 100,000-bond session limit, and a 1,000,000 bond-scenario response limit. It keeps up to 8 compiled sessions in memory (returning `404 SessionNotFoundError` when unknown or expired), and passes settlement and shift to pricing, explain, risk, and elasticity. Verification uses the session and settlement override on the base curve (0 bp). The workbench shows the context and verification outcome. Uploads preserve the original file bytes, and bundled evidence is labelled when used offline.

## Using the CLI

```bash
python -m bondforge price --bonds sample_data/bonds.json --calendars sample_data/calendars.json \
    --market sample_data/market.json --output results/prices.json --csv results/prices.csv \
    [--settlement-date 2026-12-14] [--engine scalar|reference|batch] [--shift-bp 50] [--audit-cashflows] [--strict]
python -m bondforge explain --bond-id CORP-LONGSTUB  <same three inputs>
python -m bondforge verify  <same three inputs>
python -m bondforge elasticity --input sample_data/demand.csv --controls market_rate,liquidity_score \
    [--instruments cost_shifter] [--bonds ... --calendars ... --market ...]     # optional: 2SLS; rate bridge
python -m bondforge analyze <same three inputs> [--quotes sample_data/quotes.csv] [--output results/analytics.json] \
    [--csv results/analytics.csv] [--key-rates-csv results/key_rates.csv] [--strict]
python -m bondforge price <same three inputs> --engine batch --workers 4   # large books; output identical to --workers 1
```

### Relative value and key-rate risk (`analyze`)

Given clean quotes (`bond_id,clean_price_per_100`), each bond gets: model vs market clean price, **Z-spread** (the continuously compounded spread over its own curve that reprices the quote, the same term `--shift-bp` applies, so feeding it back reprices the quote to 1e-12), YTM and modified duration at the quote, curve duration/convexity/DV01 and **key-rate durations** at each curve node. Risk is measured at the Z-spread when quoted. Key-rate durations are analytic in the curve's own log-linear interpolation weights, so `sum(KRD) == curve duration` holds exactly (tested on every sample bond, and each KRD is checked against a finite difference on a bumped curve). The report adds a portfolio KR-DV01 ladder per `(curve, node)`. `sample_data/quotes.csv` is synthetic: the model price plus a known spread per bond, so the solver can be checked end to end. Also available as `POST /api/analyze`.

### Causal elasticity with instruments (2SLS)

OLS is biased when an unobserved demand shock also moves price. The Monte Carlo below shows this: coverage falls to 0.70. With `--instruments col` (a cost or supply shifter that moves price but not demand), the report adds an `iv_2sls` block with the 2SLS estimate, HC1 errors, a robust first-stage F (weak below 10), a Durbin-Wu-Hausman endogeneity test, Sargan (if over-identified) and OLS for comparison. `sample_data/demand_endogenous.csv` is a confounded synthetic panel with an instrument column. Calibration over 500 seeds is in [`results/montecarlo_iv.md`](results/montecarlo_iv.md): in the endogenous design at n=1000, 2SLS has bias +0.009 and coverage 0.958, against +0.339 and 0.698 for OLS.

`--engine batch` runs the packed kernel and returns the same row-by-row output in input order; with `--audit-cashflows` the per-flow table is produced by the scalar path (the batch kernel does not emit one) and labelled `cashflows_source`.

Exit codes: `0` success; `1` partial failure under `--strict`, or `verify` outcome `FAIL` or `INCOMPLETE`; `2` structural error (unreadable or oversized file, malformed JSON, bad snapshot, settlement before valuation). Invalid bond rows never abort a batch: each is returned in input order with `status`, `error_type` and `message`.

### Input formats (schema version 1)

* `bonds.json`: `bonds[]` with `bond_id, instrument_type, currency, notional, coupon_rate, issue_date, accrual_start_date, maturity_date, coupon_frequency, day_count, calendar_id, payment_convention, curve_id`; optional `end_of_month` (false), `first_coupon_date` (null), `settlement_lag_business_days` (1), `redemption_percent` (100), `ex_coupon_days` (0, other values rejected). Zero-coupon bonds omit `coupon_rate`, `coupon_frequency` and `day_count`.
* `calendars.json`: `calendars[]` of `{calendar_id, weekend_days (Mon=0), holidays[]}`. Kept separate from market data so a new snapshot cannot change payment dates.
* `market.json`: `snapshot_id`, `valuation_date`, `curves[]` of `{curve_id, currency, quote_type, nodes[{date, value}]}`.
* `demand.csv`: `observation_id, bond_id, observed_at (timezone required), clean_price_per_100, quantity_demanded`, plus numeric control columns. Only clean prices are accepted; a `price_per_100` or dirty-price column is rejected.
* All dates are `YYYY-MM-DD`. Rates are decimals (`0.08` = 8%). Prices and amounts are exact: decimal strings are parsed into rationals, never through floats.

## Sample run

`make run` prints the stages below and writes them to the fresh `runs/demo-<time>.<id>/` directory it names on its last line; `make run-local` (or `python -m bondforge demo`) writes the same files to `results/`, which is where the workbench and `npm run sync-mocks` look. Files: `prices.json/.csv`, `cashflows.csv`, `risk.csv`, `scenarios.csv`, `verify.json`, `elasticity.json`, `explain_CORP-LONGSTUB.txt`, `benchmark_mini.json`, `report.md`. Excerpt of a real run:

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
| `market/curve.py`, `bootstrap.py` | curve compilation, log-linear interpolation, explicit domain checks, curve bootstrapping from quotes |
| `pricing/reference.py` | Decimal reference, explicit context (never the ambient one) |
| `pricing/scalar.py`, `batch.py` | float64 baseline; packed ragged-array kernel (`offsets`, `np.add.reduceat`, unique-date dedup, bond-aligned chunks, scenario matrix) |
| `analytics/` | YTM (log-space Brent), yield risk, curve risk, Z-spread (`spread.py`), key-rate durations (`key_rate.py`), demand bridge |
| `demand/` | elasticity (QR, HC3), 2SLS (`iv.py`: HC1, cluster-robust, Hansen J, Anderson-Rubin), seeded synthetic data, Monte Carlo (OLS and IV) |
| `parallel.py`, `analyze.py`, `evaluate.py` | deterministic process-parallel pricing; relative-value/key-rate report; `evaluate-all` with completion manifest |
| `verify.py`, `explain.py`, `bench.py`, `demo.py`, `cli.py` | runtime checks, hand-trace, benchmarks, orchestration |

Three lifetimes are explicit: **contract** (market-independent), **settlement** (eligibility and accrued) and **market** (curves). There is no cache. The caller rebuilds whichever object changed, and the engine refuses incompatible reuse (for example a portfolio resolved for one valuation date priced against a market valued on another) with a `SettlementError`.

## Verification

* Hosted CI at `594601c` ([run 49017172222](https://github.com/Alphanj6770/bond-pricing-engine/actions/runs/49017172222), linux/amd64 container): **770 non-oracle engine tests passed** (12 skipped), **19 oracle tests passed**, **12 API tests passed** (1 skipped, 14 subtests), **11 frontend tests passed** (3 files) + production build, `ruff` + `mypy` clean, `make run` **43.5 s** (8.22 s in-container demo), `make evaluate` **1.04 s**, `make evaluate-all` passed, and `check_submission.py` passed.
* Historical milestone commits: at `f3e78c8`, 395 local engine tests (393 in container [48907124058](https://github.com/Alphanj6770/bond-pricing-engine/actions/runs/48907124058)), 9 API, 10 frontend; at `84c2d61` ([48993036206](https://github.com/Alphanj6770/bond-pricing-engine/actions/runs/48993036206)), 450 non-oracle + 3 oracle engine tests, 9 API (1 skipped), 10 frontend, 58.97 s `make run`.
* Release freeze (local, macOS arm64, Python 3.12, `ORACLE_REQUIRED=1`): full `make check` and `make oracle` results are recorded in `FINAL_SUBMISSION_CHECK.md` (including the 4 release-audit regression tests added after `594601c`). Note: the 2SLS QR-based covariance leaves `results/montecarlo_iv.md` and `montecarlo.md` tables unchanged while `montecarlo_iv.json` differs from a fresh run in the 11th–12th significant digit; committed evidence is preserved with provenance.
* **QuantLib oracle** (`make oracle`, writes `results/oracle_matrix.csv`): bonds are rebuilt from the raw term sheet. 288 of the 288 comparable checks match across 32 fixtures, plus one documented convention difference: unadjusted schedule dates, payment dates, coupon amounts, settlement dates, accrued, clean/dirty (<= 1e-8 per 100) and YTM (<= 1e-9). That difference, `G3b`, is classified `UNSUPPORTED_BY_COMPARISON` (not a failed test): for a first coupon clamped to a short month QuantLib projects the stub's ICMA reference period back from that clamped date, while this engine uses the maturity-anchored grid (`23/186` vs `11/93`). The test asserts QuantLib's actual behaviour so the difference cannot go stale.
* **Tolerance policy** (fixed before the held-out checks): float64 vs Decimal `|diff| <= 1e-9 + 1e-10*|ref|` per 100; day counts and schedules by exact equality. Measured errors are far inside this, see below.
* `python -m bondforge verify` runs the checks that make sense on *your* inputs and reports `PASS`/`FAIL`/`NOT_RUN` per check, with the number of bonds each covered (it is not the full regression suite), and an overall outcome: `FAIL` if any check failed; `INCOMPLETE` if nothing failed but a mandatory check did not run (an empty, all-invalid or all-matured portfolio verifies nothing); `PASS` only when every mandatory check ran and passed. Only `PASS` exits 0. A resolved bond that cannot be priced makes `PRICE` fail; a batch-engine error is a `FAIL`, never `NOT_RUN`. `--strict` also fails on any row rejected before pricing, and `--expect-rejected ID,ID` demands exactly those rejections (the demo uses this for its deliberately invalid fixtures). `/api/verify` returns `{outcome, pass, fail, not_run, scope, checks}`; HTTP 200 does not mean `PASS`, and verification runs on the base curve (`scope` says so).

## Measured results

The [benchmark report](results/benchmark.md) and [raw JSON](results/benchmark.json) record the clean implementation SHA, seed, workloads, excluded rows, samples, and timings. The run used `make benchmark` on an Apple M4 (10 cores, 16 GB) with Python 3.12.16, NumPy 2.5.5, SciPy 1.18.1, and QuantLib 1.44. Each workload ran in an isolated process with OMP, OpenBLAS, and MKL set to one thread. The lockfile SHA-256 was `94575757bba5ad04ac7d0f2e6869e6a5a6274959e85ed496b74e9697b9c0f22f`.

Cold timings start from generated typed bond specs and exclude input generation and file parsing. They include contract compilation, settlement, packing, market compilation, pricing, and serialization. Warm timings reprice the same compiled arrays and curve. Peak RSS covers the isolated worker.

| workload | priced / input | cash flows | cold end-to-end | warm batch reprice (median, p95, n) | scalar on the same arrays | speedup | peak RSS |
|---|---:|---:|---:|---|---:|---:|---:|
| W1 | 999 / 1,000 | 66,759 | 0.30 s | 0.5 ms (0.5 ms, 50) | 17 ms | 33.4x | 85 MiB |
| W2 | 9,972 / 10,000 | 664,778 | 3.56 s | 2.2 ms (2.3 ms, 30) | 171 ms | 76.4x | 533 MiB |
| W3 | 99,733 / 100,000 | 6,714,089 | 37.97 s | 16.8 ms (17.6 ms, 30) | 1,705 ms (n=3) | 101.8x | 3,149 MiB |

* Accuracy vs the 50-digit reference (W3, 2,000 sampled bonds): max error **8.5e-14** per 100, median 3.6e-15; 0 exceed the tolerance. Batch and scalar agree to 7e-16 relative on every priced bond.
* Honest caveats: the "scalar" baseline is a straightforward Python loop over the same compiled arrays (no date dedup), so the speedup is mostly the cost of interpreting Python; unique-date dedup is *slower* at 1k bonds (0.96x) and 2.6x faster at 100k; pricing 9 shocks in one matrix pass is 2.04x faster at 1k and **0.98x at 100k** (memory-bound).
* Where the cold time goes at 100k: contract compilation 26.5 s, settlement resolution 7.8 s, packing 3.6 s, pricing 0.02 s. The exact-rational Python contract layer is the 10x bottleneck, and it is also why peak memory is about 3.1 GiB.
* Decimal reference throughput at 100k is about 1,100 bonds/s.

**Parallel pricing** (`make bench-parallel`, [report](results/parallel_scaling.md), contributor's Linux x86-64, 4 logical CPUs, batch engine; each result is checked byte-identical to serial before it is timed):

| bonds | 1 worker | 2 workers | 4 workers |
|---:|---:|---:|---:|
| 10,000 | 8.15 s | 5.48 s (1.49x) | 2.40 s (3.40x) |
| 50,000 | 47.74 s | 25.67 s (1.86x) | 13.66 s (3.49x) |

Re-measured on macOS arm64 (10 logical CPUs), 10,000 bonds, one run, outputs byte-identical: 9.74 s, 5.79 s (1.68x), 3.06 s (3.19x) for 1, 2 and 4 workers.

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
* YTM is the explicitly named `ACT365F_PERIODIC` convention, not the street ICMA yield; the two differ for irregular periods. The solver supports yields in `[-m(1 - 1e-12), 1e4]` (inclusive); a target outside that raises `YieldOutOfDomainError`.
* A bond is priced only on the curve it names; passing another curve is an error unless `allow_curve_substitution=True` is given explicitly.
* Input limits (engineering limits, not financial standards): numeric tokens <= 512 characters, <= 128 significant digits, |exponent| <= 256; files <= 64 MB; duplicate JSON keys, NaN/Infinity and unknown fields are rejected. JSON numbers are read as exact decimal lexemes (decimal strings are still preferred).
* HC3/HC1 intervals are validated for independent errors. `--cluster-by-bond` gives cluster-robust 2SLS errors but is refused below 10 bonds (the 4-bond sample cannot use it, on purpose). The seeded experiments in `tests/unit/test_iv_experiments.py` show the direction of each claim (within-bond serial correlation: HC1 coverage 0.64 vs 0.98 clustered; a weak instrument: Anderson-Rubin keeps coverage where the Wald interval loses it; Hansen J rejects an invalid instrument 100% vs 6% for a valid one), with generous bounds; the calibration tables above remain the evidence for the independent-error case. 2SLS needs an instrument you can defend: exclusion cannot be tested.
* `price --workers N` and `evaluate-all --workers N` run contiguous slices in worker processes (end to end: compile, resolve, price). Other commands are single-process. Contract compilation in exact rationals remains the dominant cost.
* Tested on macOS arm64 (local venv), linux/arm64 (Colima container), and linux/amd64 (hosted CI, e.g. `594601c` at [49017172222](https://github.com/Alphanj6770/bond-pricing-engine/actions/runs/49017172222)). Local release-freeze verification beyond `594601c` is logged in `FINAL_SUBMISSION_CHECK.md`.
* No independent public coupon-bond fixture, ex-coupon trading, amortizing/floating/callable instruments, alternative interpolation or 30E/360 ISDA: see [docs/VALIDATION_EVIDENCE.md](docs/VALIDATION_EVIDENCE.md) for why each was left out.

## Repository

`FINAL_PLAN.md` is the design specification; `AI_AUDIT.md` logs the AI-generated defects that actually occurred and how each was fixed. Earlier planning drafts and review notes are kept locally and are not part of the repository.
