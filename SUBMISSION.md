**Submission Header:** Problem 1 – High-Precision Bond Pricing Engine
**Candidate Name:** Nigam Jee
**Institution & Roll Identifier:** IIT Delhi 2023MT10985
**GitHub Repository Link:** https://github.com/Alphanj6770/bond-pricing-engine
**Target Commit Hash:** `594601c31d5146bacb66a5bc03d993925143ab48` (validated implementation, CI run 49017172222); the submission message names the frozen final commit (see `FINAL_SUBMISSION_CHECK.md`).

## 1. Problem Definition
Turn bond term sheets and a market snapshot into dated cash flows, accrued interest, clean/dirty prices and rate risk, with explicit day-count, stub, calendar and settlement conventions; separately, estimate price elasticity of demand with honest uncertainty. Unsupported contracts get typed errors, never approximations.

## 2. Solution Approach with use case
An analyst with an unseen portfolio runs `make evaluate-all IN=<dir>`: one offline container parses inputs strictly (decimals become exact rationals), compiles each contract, resolves settlement, prices, verifies against a Decimal reference, computes risk, hand-traces one bond, fits elasticity if `demand.csv` exists, and writes `manifest.json` last so partial output never looks successful.

## 3. User Interface Design
A CLI (`price`, `verify`, `explain`, `evaluate-all`) emits JSON/CSV/Markdown and typed per-row errors. An optional localhost API and React workbench show pricing, traces, scenarios and elasticity; evaluation needs neither.

## 4. System Architecture & Technical Approach
Dirty(s) = Σ CFᵢ·D(dᵢ)/D(s) over payments after settlement s; clean = dirty − accrued. Coupons are N·c·α with α an exact `Fraction`; ICMA reference periods come from one maturity-anchored grid. Curves are log-linear in discount factor, never extrapolated, optionally bootstrapped from market quotes.

Three engines share compiled inputs: 50-digit Decimal reference, float64 scalar loop, and a NumPy kernel over packed ragged arrays evaluating each unique date's discount factor once. YTM uses Brent's method with sign-checked brackets, including negative yields; Z-spreads and key-rate durations reuse the kernel.

Elasticity: ln Q = β·ln P + bond fixed effects + controls, OLS with HC3 errors. For endogenous prices, 2SLS (HC1 or bond-clustered errors) reports first-stage strength, Durbin–Wu–Hausman, Sargan/Hansen J and Anderson–Rubin weak-instrument-robust sets. No diagnostic proves instrument exclusion; it remains an assumption.

## 5. Invariants, Concurrency & Edge Conditions
Tested: periods partition the accrual horizon; principal paid once; clean + accrued = dirty; price linear in notional and falling as rates rise; batch = scalar = Decimal within 1e-9 + 1e-10·|ref|; output independent of chunking and input order.
Compiled arrays are read-only; `price --workers N` matches serial byte for byte; a crashed or timed-out worker raises `ExecutionError`, never partial output. Memory is checked before allocation.
Edge tests: leap days, month-ends, stubs, negative rates, curve bounds, weak or rank-deficient designs; undefined statistics become null with a reason.
CI at the target commit: 770 engine + 19 QuantLib-oracle tests passed, 12 API, 11 frontend. QuantLib, rebuilt from raw term sheets, matches 288/288 comparable checks plus one documented ICMA stub difference.

## 6. Empirical Benchmarks & Performance Metrics
**Cold:** `make run` on a fresh hosted x86-64 runner (empty cache): 43.5 s including build; custom-input `evaluate` 1.04 s.

**Portfolio processing** (Apple M4, one thread, synthetic):

| inputs | cash flows | cold | warm median (p95) | vs scalar | peak RSS |
|---|---:|---:|---:|---:|---:|
| 10k | 0.66M | 3.56 s | 2.2 ms | 76× | 533 MiB |
| 100k | 6.7M | 37.97 s | 16.8 ms (17.6) | 102× | 3.1 GiB |

Warm = repricing a compiled portfolio, not end-to-end. Float64 vs Decimal: max error 8.53e-14 per 100, zero breaches.

**Parallel** (separate Linux machine, 4 CPUs): 50,000 bonds end to end, 47.74 s → 13.66 s with four workers (3.49×), byte-identical.

**Elasticity Monte Carlo** (500 seeds, confounded design, n=1,000): OLS bias +0.34, 95% coverage 0.70; 2SLS bias +0.0085, coverage 0.958. The simulated instrument is valid by construction; this proves nothing causal about markets.

## 7. Trade-Off Analysis & Scalability Limits
Exact rationals make coupons auditable but cost CPU: compilation takes 70% of cold time. Compiling once pays off: repricing is 2,000× faster than cold processing; workers parallelise compilation.
At 1M bonds, compilation (~6 min single-threaded) and memory fail first; 31 GiB is extrapolated, not measured. Next: partition by curve, integer contracts, streamed output.
Not built: ex-coupon, floating, amortizing, callable bonds. Data are synthetic except three RBI Treasury bills; coupon-bond market validation remains open.

## 8. AI Assistance Audit Log
Claude Code, Codex and Antigravity assisted across code, tests and review; changes had to pass tests or an oracle. AI errors caught: (1) ICMA stubs re-anchored at a clamped first coupon (11/93 vs 23/186), now a regression test; (2) ambient Decimal context leaking into `verify`; (3) YTM brackets missing yields below −50%; (4) vacuous tests; (5) oracle teardown overwriting evidence; (6) API/UI context mismatches; (7) unbounded Anderson–Rubin sets serialised as infinity, crashing JSON. Details: `AI_AUDIT.md`.
