**Submission Header:** Problem 1 – High-Precision Bond Pricing Engine
**Candidate Name:** Nigam Jee
**Institution & Roll Identifier:** IIT Delhi 2023MT10985
**GitHub Repository Link:** https://github.com/Alphanj6770/bond-pricing-engine
**Target Commit Hash:** `991d916f17b357b46e1f62cd3d9fdd248c1f2db8` (validated implementation, hosted CI run 48992850867). The external submission supplies the frozen report commit.

## 1. Problem Definition
Build a deterministic, high-throughput fixed-income pricer: term sheet plus market snapshot to dated cash flows, accrued interest, clean/dirty price and rate risk, with explicit day-count, stub, calendar and settlement conventions. Separately estimate price elasticity of demand with honest uncertainty. Correctness over breadth: unsupported contracts are rejected, never approximated.

## 2. Solution Approach with use case
A risk analyst runs `make run` or `python -m bondforge price`:
1. Strictly parse bonds, calendars and a curve snapshot (decimal strings become exact rationals).
2. Compile each contract once (periods, exact coupons), resolve settlement (eligibility, accrued), then price against any snapshot.
3. `explain` hand-traces one bond; `verify` audits the engine on the analyst's own data.
4. Fit demand elasticity and convert it to demand per bp of rate move.

## 3. User Interface Design
The CLI emits JSON/CSV/Markdown and typed row errors. A localhost HTTP API and React workbench provide uploads, portfolio pricing, cash-flow traces, rate shifts, verification, elasticity, and benchmark evidence. Verification uses the base curve.

## 4. System Architecture & Technical Approach
Dirty = Σ CF_i · D(d_i)/D(s): payments are discounted from settlement, not valuation. Curves are log-linear in discount factors on ACT/365F time with no extrapolation. Coupons are N·c·α with α an exact `Fraction`; ICMA reference periods come from one grid anchored at maturity (re-anchoring at a clamped first coupon gives wrong stubs).

Three engines share compiled inputs: a 50-digit Decimal reference (explicit context), a float64 scalar baseline, and a packed ragged-array NumPy kernel (`offsets`, `np.add.reduceat`, unique-date dedup, bond-aligned chunks, K-shock matrix). YTM uses Brent in log space with two-sided bracketing. Elasticity is log-log OLS via QR with bond fixed effects and HC3 errors. Demand bridge: d ln Q = −β·D·P_dirty/P_clean per unit rate.

## 5. Invariants, Concurrency & Edge Conditions
Tested: periods partition the accrual horizon; principal paid once; clean + accrued = dirty; D_s(s)=1; price linear in notional; rate rise lowers price; batch = scalar = reference within 1e-9 + 1e-10·|ref|; results are bit-identical across chunk sizes and input permutations.
Concurrency: compiled objects are immutable (read-only owned arrays, no globals, no caches); four snapshots priced in threads equal sequential runs. Stale portfolios (wrong valuation date, short curve, wrong currency) raise explicit errors.
Edge tests cover leap days, month-end rolls, entitlement gaps, stubs, negative rates, interpolation bounds, and extreme yields. Evidence: 395 engine tests (plus 9 API and 10 frontend tests) and a QuantLib oracle rebuilt from raw term sheets: 288 of 288 comparable checks match, plus one documented ICMA clamped-stub difference (asserted, not a failure).

## 6. Empirical Benchmarks & Performance Metrics
Benchmarks used Apple M4, 16 GB, Python 3.12.16, NumPy 2.5.5, and one thread per isolated synthetic workload. The scalar baseline loops over the same compiled arrays.

| inputs (priced) | cash flows | cold | warm reprice (median, n=30) | speedup vs scalar (n=3 at 100k) | peak RSS |
|---|---:|---:|---:|---:|---:|
| 10k (9,972) | 0.66M | 3.56 s | 2.2 ms | 76.4× | 533 MiB |
| 100k (99,733) | 6.7M | 37.97 s | 16.8 ms (p95 17.6) | 101.8× | 3.1 GiB |

Max float64-vs-Decimal error 8.5e-14 per 100 (2,000 sampled bonds), zero tolerance exceedances. Elasticity, 500 held-out seeds: exogenous 95% CI coverage 0.952–0.968; endogenous design biased +0.34 with coverage 0.70. Cold `make run` completed in **48.91 s** on native Linux AMD64 (4 CPUs, 15,983 MB RAM, Docker 29.4.2). The offline demo and mounted-input check reused the image. [Hosted validation](https://github.com/Alphanj6770/bond-pricing-engine/actions/runs/48905062104)

## 7. Trade-Off Analysis & Scalability Limits
Exact rationals buy auditability and cost speed and memory. At 10× (1M bonds), contract compilation (70% of cold time) and extrapolated 31 GiB of memory saturate first. Partition by curve and settlement, store contracts as integer arrays, and stream output. Nine shocks in one pass give no gain at 100k. Not built: ex-coupon, floating, amortizing bonds, cluster-robust estimation. Benchmarks and demand use synthetic data. Three RBI auction bills check quote conversion; β is an association unless prices are exogenous.

## 8. AI Assistance Audit Log
Claude Code, Codex, and Antigravity assisted with specification, implementation, tests, web workbench, and review. Genuine flaws caught by review/tests: (1) ICMA stub references re-anchored at a clamped first coupon (11/93 vs 23/186), fixed with a regression fixture; (2) ambient 28-digit Decimal context leaking into `verify`; (3) YTM bracket missing yields below −50%; (4) vacuous tests; (5) oracle teardown overwrite and API/UI context mismatch. Details in `AI_AUDIT.md`.
