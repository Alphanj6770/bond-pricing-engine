# BondForge Technical Defense Guide

An interview-oriented reference for defending the mathematics, implementation choices, and empirical evidence of `bondforge` (Problem 1 — High-Precision Bond Pricing Engine).

---

## 1. Hand-Worked Bond Valuation Example (`HAND2`)

- **Math:** Consider `HAND2` from `tests/integration/test_hand_calculated_bonds.py`: face `N = 100`, coupon rate `c = 0.08`, semi-annual (`f = 2`), `ACT_ACT_ICMA`, accrual start `2026-10-01`, `first_coupon_date = 2027-06-15`, maturity `2029-06-15`, valuation `2026-12-10`, T+1 settlement `s = 2026-12-11`, flat continuous zero rate `r = 0.06` (`D_v(d) = exp(-0.06 * days(v, d) / 365)`).
  1. Maturity-anchored quasi-coupon grid steps back 6 months from `2029-06-15`: `..., 2026-06-15, 2026-12-15, 2027-06-15, ...`.
  2. First period `[2026-10-01, 2027-06-15)` is a long front stub spanning `[2026-06-15, 2026-12-15)` (183 days) and `[2026-12-15, 2027-06-15)` (182 days). Overlaps: `75` days (`2026-10-01..2026-12-15`) + `182` days (`2026-12-15..2027-06-15`). So `α_1 = 75/(2*183) + 182/(2*182) = 75/366 + 1/2 = 43/61 ≈ 0.704918`, and `CF_1 = 100 * 0.08 * (43/61) ≈ 5.639344`. Regular coupons: `4.0`; final flow: `104.0`.
  3. Accrued to settlement `2026-12-11` (`71` days from `2026-10-01`, inside `[2026-06-15, 2026-12-15)`): `accrued = 100 * 0.08 * 71 / 366 = 1.5519125683060109...`.
  4. Settlement-relative discounting (`D_s(d) = D_v(d) / D_v(s)` with `s = 1` day from valuation; `d ∈ {187, 370, 553, 736, 918}`):
     `dirty = sum(CF_i * exp(-0.06 * d_i / 365)) / exp(-0.06 * 1 / 365) = 105.87933769231914` (scalar) / `105.87933769231911` (batch) / `105.879337692319129895958...` (50-digit Decimal).
     `clean = dirty - accrued = 104.32742512401313` (scalar).
- **Where in code:** `tests/integration/test_hand_calculated_bonds.py`, `src/bondforge/explain.py`, `src/bondforge/pricing/scalar.py`.
- **Why this design:** Separating exact contract fractions from floating-point curve evaluation lets us audit every intermediate step (`explain` prints exact fractions like `75/366`).
- **Limitation:** Unadjusted payment dates here; business-day adjustment shifts payment date `d_i` (for discounting) without altering accrual boundaries.
- **Likely follow-ups:**
  - *Why divide by `D_v(s)` instead of discounting directly from valuation?* Settlement occurs at `s`, so cash paid on `s` has PV `1` at `s`, not `D_v(s)`.
  - *What if `s` equals a coupon payment date?* `CF_i` with `payment_date <= s` is excluded (already paid / ex-entitlement).

---

## 2. Accrued Interest and Clean vs Dirty Price

- **Math:** `dirty(s) = Σ_{d_i > s} CF_i * D_v(d_i) / D_v(s)`. `accrued(s) = N * c * α(accrual_start_k, s)` for the active period `k` containing `s`. `clean(s) = dirty(s) - accrued(s)`.
- **Where in code:** `src/bondforge/contract/settlement.py` (`resolve_settlement`), `src/bondforge/pricing/common.py`.
- **Why this design:** Clean price strips out deterministic coupon buildup so quotes stay smooth across coupon dates; dirty price is the actual cash settled.
- **Limitation:** Ex-coupon trading (`ex_coupon_days != 0`) and settlements inside a payment/accrual gap (where `payment_date` shifted past `accrual_end`) are rejected with typed errors rather than guessing local market rules.
- **Likely follow-ups:**
  - *Can clean price be negative?* Yes, when rates are high enough that `dirty < accrued` (e.g., deep discount); the pricer allows it, while the log-price demand bridge skips non-positive clean prices under `bridge_unavailable`.

---

## 3. Day-Count Conventions

- **Math:** `α(start, end) ∈ ℚ` is computed by exact integer arithmetic (`Fraction`):
  - `ACT_360`: `days / 360`
  - `ACT_365F`: `days / 365`
  - `E30_360`: `(360*(y2-y1) + 30*(m2-m1) + (min(d2,30)-min(d1,30))) / 360`
  - `US_30_360`: 30U/360 bond basis (adjusts `d1=31->30`, and `d2=31->30` iff `d1>=30`)
  - `ACT_ACT_ISDA`: splits across calendar years, dividing leap-year days by `366` and non-leap days by `365`
  - `ACT_ACT_ICMA`: `Σ overlap(start..end, u..v) / (freq * days(u, v))` over reference periods `(u, v)`
  - `ACT_ACT_AFB`: strips whole years from `end` backward (dividing by `366` only if Feb 29 falls inside that year) + remainder `/ 365` (or `/ 366` if Feb 29 in remainder span).
- **Where in code:** `src/bondforge/conventions/daycount.py` (`DAY_COUNTS` registry).
- **Why this design:** Ambiguous names (`"30/360"`, `"ACT/ACT"`) are rejected with `UnsupportedConventionError`; every supported convention maps 1-to-1 to an unambiguous rule.
- **Limitation:** `30E/360 ISDA` and `ACT/365L` depend on full contract termination/coupon-period context and are not in the two-date registry.
- **Likely follow-ups:**
  - *How hard is it to add a convention?* One pure `Fraction` function + one entry in `DAY_COUNTS` + golden and QuantLib parity tests.

---

## 4. Irregular Coupons & Maturity-Anchored ICMA Schedules

- **Math:** Quasi-coupon dates are generated backward from `maturity` in steps of `12 / freq` months (`add_months(maturity, -k * step, eom)`). For a long front stub (`first_coupon_date` on the maturity grid, `<= 2` tenors), the stub spans two quasi-coupon reference periods; `act_act_icma` sums exact overlaps across those reference periods.
- **Where in code:** `src/bondforge/contract/schedule.py`, `src/bondforge/conventions/dates.py`.
- **Why this design:** Re-anchoring the grid at a clamped `first_coupon_date` (e.g., `2026-11-30` when maturity is the 31st) shifts all prior reference boundaries and gives the wrong fraction (`11/93` vs `23/186` — the `G3b` case).
- **Limitation:** Back stubs and stubs longer than 2 tenors are rejected; QuantLib projects back from a clamped `first_coupon_date`, creating the single documented `UNSUPPORTED_BY_COMPARISON` difference (`G3b`) in `results/oracle_matrix.csv`.
- **Likely follow-ups:**
  - *Why no roll drift?* `add_months` always computes from the anchor date + `k * months`, never iteratively month-by-month.

---

## 5. Discount-Factor Interpolation & Curve Bootstrapping

- **Math:** Curves store `ln D_v(t)` at nodes sorted by `t = days(v, d) / 365` with `(0, 0)` anchored. Between nodes `(t_0, y_0)` and `(t_1, y_1)`, `ln D(t)` is linear, meaning `D(t)` is log-linear (constant instantaneous forward rate between nodes). No extrapolation beyond `t_max` (`CurveDomainError`). `bootstrap` solves deposits (`1 / (1 + r*α)`), zeros, discount factors, and par coupon bonds sequentially in increasing maturity (`brentq`).
- **Where in code:** `src/bondforge/market/curve.py`, `src/bondforge/market/bootstrap.py`.
- **Why this design:** Log-linear `DF` guarantees `D(t) > 0` everywhere inside the domain, matches QuantLib's `LogLinear` discount curve, and supports vectorized `np.interp`.
- **Limitation:** Piecewise flat forward rates jump at node dates; monotone convex / cubic spline interpolation is not implemented.
- **Likely follow-ups:**
  - *Why reject extrapolation?* Extending the last forward rate silently masks missing long-dated market quotes.

---

## 6. YTM, Duration, Convexity, DV01, Z-Spread & Key-Rate Risk

- **Math:**
  - YTM (`ACT365F_PERIODIC`, frequency `m`): solves `Σ CF_i * (1 + y/m)^(-m * t_i) = dirty(s)` via `brentq` in log-rate space `u = ln(1 + y/m)` on `y ∈ [-m(1 - 1e-12), 1e4]`, allowing negative yields down to nearly `-m`.
  - Yield duration / convexity: `- (1/P) dP/dy` and `(1/P) d^2P/dy^2`; `DV01 = -(1/10000) dP/dy`.
  - Curve risk: analytic derivatives of `Σ CF_i * exp(ln D_v(d_i) - ln D_v(s) - δ*(t_i - t_s))` w.r.t. parallel continuous shift `δ` at `δ = 0`, plus 9-point scenario Taylor comparison.
  - Z-spread: solves `P(curve, shift=z) = dirty_quote` via `brentq` on `|z| <= 1.05`.
  - Key-rate duration (`key_rate.py`): bumps each curve node `ln D` by ±1 bp in log-DF / zero-rate terms and sums to parallel curve duration.
- **Where in code:** `src/bondforge/analytics/yield_risk.py`, `src/bondforge/analytics/spread.py`, `src/bondforge/analytics/key_rate.py`.
- **Why this design:** Solving YTM in `u = ln(1 + y/m)` avoids overflow/branch errors near `-m`, and analytic curve derivatives have zero finite-difference step noise.
- **Limitation:** `ACT365F_PERIODIC` YTM differs slightly from street ICMA yield when periods are irregular.
- **Likely follow-ups:**
  - *What if a bond's clean quote implies a spread outside ±105%?* Raises `SpreadOutOfDomainError`.

---

## 7. Why Exact Rationals (`Fraction`) and 50-Digit `Decimal` Are Used

- **Math:** Day-count fractions and coupon cash flows are exact rational numbers `Fraction(p, q)` — e.g. `72/91` has no binary rounding error. The reference engine evaluates `exp` and powers at `prec = 50` inside an explicit `decimal.localcontext()` (never mutating the ambient 28-digit thread context).
- **Where in code:** `src/bondforge/conventions/daycount.py`, `src/bondforge/contract/schedule.py`, `src/bondforge/pricing/reference.py`.
- **Why this design:** Separates contractual exactness (zero rounding drift in schedules/coupons) from numerical discounting (`float64` verified within `1e-9 + 1e-10*|ref|` against 50-digit Decimal; measured max error `8.53e-14` per 100).
- **Limitation:** `Fraction` allocation/GCD arithmetic dominates cold compilation time (~70% of 37.97 s at 100k bonds).
- **Likely follow-ups:**
  - *Why not use float64 everywhere?* Float64 accumulates representation errors in `30/360` and `ICMA` fractions before discounting even starts, breaking exact `explain` auditability.

---

## 8. Packed Ragged Arrays, `np.add.reduceat`, and Unique-Date DF Dedup

- **Math:** Variable-length cash-flow schedules per bond are flattened into contiguous 1D arrays (`flow_amounts`, `flow_days`, `offsets`) where bond `i` owns `offsets[i]..offsets[i+1]`. Unique payment day-offsets across the portfolio are deduplicated once via `np.unique`, interpolated once against the curve (`np.interp` + `np.exp`), gathered back per flow, multiplied by `flow_amounts`, and summed per bond via `np.add.reduceat(pvs, offsets[:-1])`.
- **Where in code:** `src/bondforge/pricing/batch.py` (`compile_portfolio`, `price_batch`, `iter_scenario_tiles`).
- **Why this design:** Eliminates Python per-flow loops (`101.8×` faster than packed scalar at 100k bonds: `16.8 ms` vs `1,705 ms`) and cuts `exp`/`interp` calls (`2.61×` at 100k vs raw vectorized).
- **Limitation:** Dedup is slightly slower at 1k bonds (`0.96×`), and 9-shock one-pass matrix pricing hits memory bandwidth at 100k (`0.98×` vs 9 single passes); `iter_scenario_tiles` bounds memory via `estimate_memory` (`8 GiB` default cap).
- **Likely follow-ups:**
  - *Does chunking change float64 summation order?* Bonds are chunked at bond boundaries (`bond-aligned`), so `np.add.reduceat` sums the exact same flows in the exact same order per bond.

---

## 9. Cold vs Warm Execution Complexity

- **Math:** Cold pipeline: `O(N * F)` pure-Python `Fraction` & `date` work for `compile_contract` (`26.5 s` at 100k) + `resolve_settlement` (`7.8 s`) + `compile_portfolio` (`3.6 s`) = `37.97 s` total (`results/benchmark.md`, Apple M4). Warm repricing: `O(U log M + N * F)` in C/NumPy where `U` is unique dates (`16.8 ms` median, `17.6 ms` p95 at 100k — over `2,000×` faster than cold).
- **Where in code:** `src/bondforge/bench.py`, `src/bondforge/contract/schedule.py`, `src/bondforge/pricing/batch.py`.
- **Why this design:** Compiling immutable contracts once amortizes Python overhead across unlimited curve updates, scenario sweeps, and Z-spread solves.
- **Limitation:** A single-shot cold batch of 100k bonds still pays the 38 s Python compilation cost unless split across workers.
- **Likely follow-ups:**
  - *Never confuse warm kernel throughput (`~5.95M bonds/s` at 100k) with end-to-end cold throughput (`~2,630 bonds/s`).*

---

## 10. Process Parallelism & Concurrency Guarantees

- **Math / Mechanics:** Compiled objects are immutable (`read-only` NumPy flags, frozen dataclasses, no global caches). Threading across snapshots gives bit-identical results. For cold compilation (`--workers N`, `N > 1`, `len >= 2000`), `price_portfolio` uses `multiprocessing.get_context("spawn")` over contiguous slices, each worker compiling, resolving, and pricing end-to-end and returning JSON-ready dicts. On Linux 4-CPU (`results/parallel_scaling.md`), 50k bonds dropped from `47.74 s` (1 worker) to `13.66 s` (4 workers, `3.49×`), verified byte-identical to serial.
- **Where in code:** `src/bondforge/parallel.py`, `tests/unit/test_parallel.py`, `tests/unit/test_parallel_failures.py`.
- **Why this design:** Stage-wise multiprocessing failed earlier because pickling `Fraction` objects took longer than computing them (`27.0 s` vs `7.8 s` serial, `AI_AUDIT.md` E7). End-to-end slicing avoids pickling contracts.
- **Limitation:** Below 2,000 rows, process spawn overhead hurts, so it stays serial. Worker crashes/timeouts/unhandled exceptions snapshot `_processes`, terminate children (`SIGTERM`/`SIGKILL`), and raise `ExecutionError`.
- **Likely follow-ups:**
  - *Are read-only NumPy arrays cryptographically immutable?* No — `setflags(write=True)` is technically possible in CPython; the read-only flags guard against accidental mutation in normal use.

---

## 11. Log-Log Demand Elasticity & Price Endogeneity

- **Math:** `ln Q_{bt} = β ln P_{clean,bt} + α_b + γ' X_{bt} + ε_{bt}` (within-bond fixed effects `α_b`, standardized numeric controls `X`). Rate-to-demand bridge: `d ln Q / dy = -β * D * (P_dirty / P_clean)`.
- **Where in code:** `src/bondforge/demand/elasticity.py`, `src/bondforge/analytics/bridge.py`.
- **Why this design:** Double-log makes `β` dimensionless elasticity; bond fixed effects absorb time-invariant bond quality/coupon differences.
- **Limitation:** Non-positive `Q` or `P_clean` cannot enter `ln` (`n_excluded` reported; can introduce selection bias if zeros are informative). `β` is a conditional association, not causal, if unobserved demand shocks move both `P` and `Q` (confounding: OLS bias `+0.34` and 95% CI coverage `0.70` at `n=1000` in `results/montecarlo.md`).
- **Likely follow-ups:**
  - *Why not use dirty price?* Accrued interest rises mechanically between coupons regardless of valuation changes; clean price tracks market yield moves.

---

## 12. OLS vs 2SLS (HC3, HC1, Cluster-Robust, Fixed Effects)

- **Math:** OLS partials out bond fixed effects + controls via QR decomposition and computes HC3 leverage-adjusted covariance (`(X'X)^-1 (Σ h_i^-2 e_i^2 x_i x_i') (X'X)^-1`). 2SLS projects out FE + controls, runs first stage `p = Π z + v`, and estimates `β_2SLS = (p̂'p̂)^-1 p̂'q` using HC1 or one-way bond-clustered (`--cluster-by-bond`, `MIN_CLUSTERS = 10`) sandwich covariance.
- **Where in code:** `src/bondforge/demand/elasticity.py`, `src/bondforge/demand/iv.py`.
- **Why this design:** QR avoids normal-equation squaring of condition numbers (`cond > 1e10` rejected). In `results/montecarlo_iv.md` (500 seeds, valid synthetic instrument, `n=1000` endogenous), 2SLS cuts bias from `+0.34` to `+0.0085` and restores coverage from `0.70` to `0.958`.
- **Limitation:** 2SLS trades variance for bias (wider intervals than OLS when prices are truly exogenous) and requires `>= 10` clusters when clustering.
- **Likely follow-ups:**
  - *Why no HC3 in 2SLS?* Standardizing on HC1 / cluster-robust matches standard IV practice; small-sample cluster adjustments require many clusters.

---

## 13. Instrument Validity vs Weak Identification

- **Math:**
  - First-stage strength: robust Wald `F` (`< 10` flagged as weak heuristic).
  - Weak-IV-robust Anderson–Rubin (`AR(β_0)`) test inversion: tests `H_0: β = β_0` on `y - β_0 p` against `Z`. Exact quadratic solution for `1` instrument; analytic `±∞` tail check (`AR(±∞) = first-stage robust Wald`) + `tan(θ)` grid + Brent refinement (`exact=false`, `none_found_on_grid`) for `> 1` instruments. Unbounded endpoints serialize as `null` in JSON.
  - Durbin–Wu–Hausman (control-function test) compares OLS vs 2SLS.
  - Sargan (homoskedastic) and two-step GMM Hansen `J` (`df = #instruments - 1`) test overidentifying restrictions when `> 1` instrument exists.
- **Where in code:** `src/bondforge/demand/iv.py`.
- **Why this design:** When instruments are weak, Wald CIs fail; AR sets stay valid (going unbounded / whole-line when identification fails).
- **Limitation:** **No statistical test proves instrument exclusion.** Hansen `J` can only reject when multiple instruments disagree with each other; DWH has low power when confounded variance is small (`30.2%` rejection at `n=1000` in `montecarlo_iv.md`).
- **Likely follow-ups:**
  - *What if `AR` returns `unbounded`?* That is an honest statistical finding of weak identification, not an engine error.

---

## 14. QuantLib Validation Methodology

- **Math / Design:** Every fixture in `tests/oracle/` is rebuilt by QuantLib (`QuantLib 1.44`) from the **raw JSON term sheet** (never from BondForge's cash flows or schedules) and compared on unadjusted schedule dates, payment dates, coupon amounts, settlement date, accrued, clean/dirty prices (`<= 1e-8` per 100), and YTM (`<= 1e-9`).
- **Where in code:** `tests/oracle/test_quantlib_parity.py`, `tests/oracle/test_quantlib_grid.py`, `tests/oracle/test_quantlib_daycounts_extra.py`, `results/oracle_matrix.csv`.
- **Why this design:** Rebuilding from raw inputs avoids circular validation; `288/288` comparable checks match across 32 fixtures + 320 sampled grid combinations + 30U/360 & ACT/ACT AFB sweeps + bootstrap curves, with 1 documented `UNSUPPORTED_BY_COMPARISON` (`G3b`).
- **Limitation:** Both libraries could share an interpretation; QuantLib parity proves implementation fidelity, not real-market settlement conventions (for which only 3 RBI T-bills are checked).
- **Likely follow-ups:**
  - *How do you prevent stale oracle files?* `Makefile` `oracle` writes atomically via a temp file; single-test `-k` runs skip overwriting `results/oracle_matrix.csv`.

---

## 15. Failure Handling & Reproducibility

- **Design:**
  - `make evaluate-all` requires a fresh/empty output dir, writes all outputs atomically (temp + `os.replace`), and writes `manifest.json` **last** with a `deterministic` block (SHA-256 of inputs + outputs, configuration, row counts) and `deterministic_digest_sha256`.
  - Docker image pins `python:3.12-slim-bookworm` by SHA-256 digest, installs from hash-checked `requirements.lock`, runs offline (`--network none`), and `check-image` refuses stale images whose `bondforge.source_rev` label differs from the working tree (`-dirty-<hash>` for uncommitted states).
  - Demo/evaluation failures exit nonzero (`1` or `2`), write `DEMO_FAILED.txt` (demo), and never produce `report.md` or `manifest.json`.
- **Where in code:** `src/bondforge/evaluate.py`, `src/bondforge/demo.py`, `scripts/check_run_artifacts.py`, `Makefile`, `Dockerfile`.
- **Limitation:** Cross-CPU/BLAS bit-identity is not claimed for floating-point reductions (documented in `PERFORMANCE_NOTES.md`); `montecarlo_iv.json` differs in the 11th–12th sig digit across QR/BLAS revisions while `.md` tables match.

---

## 16. Scaling Bottlenecks & Architectural Trade-Offs

- **Design:**
  - At 100k bonds (`6.7M` flows): cold `37.97 s` (`26.5 s` compile, `7.8 s` resolve, `3.6 s` pack, `0.02 s` price), `3,149 MiB` (`3.08 GiB`) peak RSS.
  - At 1M bonds (`10×`): linear extrapolation gives `~6 min` single-threaded compilation and `~31 GiB` RSS (an extrapolation, not a measurement; sublinear 10k→100k scaling of `5.9×` RSS suggests actual may differ, but 16 GB laptops will OOM).
  - **Trade-off:** We kept exact `Fraction` contracts for auditability rather than pre-optimizing with template caches or integer-array contracts, using `price --workers N` (`3.49×` on 4 CPUs) and `estimate_memory` + `iter_scenario_tiles` (`8 GiB` budget) to stay safe.
- **Future path at 1M+:** Partition portfolios by `(curve_id, settlement_date)`, replace Python `Fraction` contract objects with packed `(num, den)` integer arrays, and stream CSV/JSON output per partition.
