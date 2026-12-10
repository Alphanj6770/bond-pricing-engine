**Submission Header:** Problem 1 – High-Precision Bond Pricing Engine
**Candidate Name:** [FILL IN: full name]
**Institution & Roll Identifier:** [FILL IN: college | roll number]
**GitHub Repository Link:** https://github.com/Alphanj6770/bond-pricing-engine
**Target Commit Hash:** [FILL IN: SHA]

## 1. Problem Definition
Build a deterministic, high-throughput fixed-income pricer: term sheet plus market snapshot to dated cash flows, accrued interest, clean/dirty price and rate risk, with explicit day-count, stub, calendar and settlement conventions. Separately estimate price elasticity of demand with honest uncertainty. Correctness over breadth: unsupported contracts are rejected, never approximated.

## 2. Solution Approach with use case
A risk analyst runs `make run` or `python -m bondforge price`:
1. Strictly parse bonds, calendars and a curve snapshot (decimal strings become exact rationals).
2. Compile each contract once (periods, exact coupons), resolve settlement (eligibility, accrued), then price against any snapshot.
3. `explain` hand-traces one bond; `verify` audits the engine on the analyst's own data.
4. Fit demand elasticity and convert it to demand per bp of rate move.

## 3. User Interface Design
CLI (`price`, `explain`, `verify`, `elasticity`, `benchmark`) emits JSON/CSV/Markdown and typed row errors. A separate localhost-only HTTP wrapper (`api/`) and React + TypeScript + shadcn/ui workbench (`frontend/`) expose uploads, virtualised portfolio pricing, hand-trace drawer, live shift curves, verification, elasticity, and benchmark evidence using the same `(settlement_date, shift_bp)` context.

## 4. System Architecture & Technical Approach
Dirty = Σ CF_i · D(d_i)/D(s): payments are discounted from settlement, not valuation. Curves are log-linear in discount factors on ACT/365F time with no extrapolation. Coupons are N·c·α with α an exact `Fraction`; ICMA reference periods come from one grid anchored at maturity (re-anchoring at a clamped first coupon gives wrong stubs).

Three engines share compiled inputs: a 50-digit Decimal reference (explicit context), a float64 scalar baseline, and a packed ragged-array NumPy kernel (`offsets`, `np.add.reduceat`, unique-date dedup, bond-aligned chunks, K-shock matrix). YTM uses Brent in log space with two-sided bracketing. Elasticity is log-log OLS via QR with bond fixed effects and HC3 errors. Demand bridge: d ln Q = −β·D·P_dirty/P_clean per unit rate.

## 5. Invariants, Concurrency & Edge Conditions
Tested: periods partition the accrual horizon; principal paid once; clean + accrued = dirty; D_s(s)=1; price linear in notional; rate rise lowers price; batch = scalar = reference within 1e-9 + 1e-10·|ref|; results are bit-identical across chunk sizes and input permutations.
Concurrency: compiled objects are immutable (read-only owned arrays, no globals, no caches); four snapshots priced in threads equal sequential runs. Stale portfolios (wrong valuation date, short curve, wrong currency) raise explicit errors.
Edge cases: leap days, EOM roll drift, modified-following at month-end, holidays, short/long stubs, entitlement gaps, negative rates, `np.interp` clamping, `reduceat` empty segments, float64 bounds, YTM below −50%. Evidence: 197 deterministic engine tests (plus 6 API and 5 frontend tests) and a QuantLib oracle rebuilt from raw term sheets: 288 of 288 comparable checks match, plus one documented ICMA clamped-stub difference (asserted, not a failure).

## 6. Empirical Benchmarks & Performance Metrics
Apple M4, 16 GB, Python 3.12.16, NumPy 2.5.5, one thread, isolated process per workload, seeded synthetic portfolios. Scalar baseline is a Python loop over the same compiled arrays.

| inputs (priced) | cash flows | cold | warm reprice (median, n=30) | speedup vs scalar (n=3 at 100k) | peak RSS |
|---|---:|---:|---:|---:|---:|
| 10k (9,972) | 0.66M | 3.6 s | 2.2 ms | 78× | 529 MB |
| 100k (99,733) | 6.7M | 35.6 s | 16.8 ms (p95 18.1) | 103× | 4.0 GB |

Max float64-vs-Decimal error 8.5e-14 per 100 (2,000 sampled bonds), zero tolerance exceedances. Elasticity, 500 held-out seeds: exogenous 95% CI coverage 0.952–0.968; endogenous design biased +0.34 with coverage 0.70. Cold `make run` from a clean copy: 34.7 s (arm64 only).

## 7. Trade-Off Analysis & Scalability Limits
Exact rationals buy auditability and cost speed and memory. At 10× (1M bonds), contract compilation (72% of cold time) and about 40 GB of Python objects (extrapolated, not measured) saturate first. Remediation: partition by curve/settlement across processes, store contracts as integer arrays, cache compiled contracts by content fingerprint, stream output. The warm kernel is memory-bound: nine shocks in one pass give no gain at 100k. Not built: ex-coupon, floating, amortizing bonds, cluster-robust estimation. Data are synthetic; β is an association unless prices are exogenous.

## 8. AI Assistance Audit Log
Claude Code, Codex, and Antigravity assisted with specification, implementation, tests, web workbench, and review. Genuine flaws caught by review/tests: (1) ICMA stub references re-anchored at a clamped first coupon (11/93 vs 23/186), fixed with a regression fixture; (2) ambient 28-digit Decimal context leaking into `verify`; (3) YTM bracket missing yields below −50%; (4) vacuous tests; (5) oracle teardown overwrite and API/UI context mismatch. Details in `AI_AUDIT.md`.
