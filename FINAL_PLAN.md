# bondforge: Final Implementation Plan

**Problem 1: High-Precision Bond Pricing Engine.** Yubi Engineering Campus Challenge.
**Cutoff:** "Sunday 17:00 IST" (PDF). We assume this is **Sun 13 Dec 2026**; confirm with the coordinator. **Internal freeze:** Sun 14:00 IST.
**Status (13 Dec 2026 release note):** This file is preserved as the original Gate 4 design specification (11 Dec 2026). Subsequent commits through `594601c` implemented Z-spread (`analytics/spread.py`), key-rate durations (`analytics/key_rate.py`), 2SLS elasticity with HC1/cluster-robust SEs, Hansen J, and Anderson–Rubin sets (`demand/iv.py`), curve bootstrapping (`market/bootstrap.py`), `US_30_360` and `ACT_ACT_AFB` day counts, process parallelism (`parallel.py`), `evaluate-all` with atomic `manifest.json`, the `--shift-bp` CLI flag (written as `--spread-bp` in the early plan), the optional `api/` + `frontend/` workbench, and hosted Linux amd64 CI ([run 49017172222](https://github.com/Alphanj6770/bond-pricing-engine/actions/runs/49017172222)). The India/SEBI preset, standalone W5 workload, and amortizing/floating/callable bonds remain unimplemented. Original Gate 4 notes below:
- The calendar module is `conventions/calendars.py` (renamed from `calendar.py` to avoid shadowing the standard library).
- **Not implemented** (cut order, as planned): z-spread, key-rate DV01, 2SLS, India preset, process parallelism, W5 as a separate workload
  (the 20-snapshot repricing total is recorded inside W3).
- `price` output carries prices only; YTM, yield and curve risk are written to `risk.csv` by `demo` and bridge outputs by `elasticity`.
- `price --engine batch` exposes the packed engine through the normal entry point (per-flow audit, if requested, comes from the scalar path and is labelled so).
- `verify` reports unpriceable resolved rows (check `PRICE` fails), counts rows per check, and marks inapplicable checks `NOT_RUN`.
- The Monte Carlo uses a single true beta (-1.5): the estimation error is provably beta-invariant for fixed noise (tested). The endogenous design
  uses gamma = 1, sigma_u = 0.1 (an earlier, much stronger setting gave an implausible sign-flipped bias).
- One hashed lock (runtime + test + oracle + build backend) and one image, as decided during design review (kept locally).
- Built and tested on macOS arm64 (venv) and linux/arm64 (Docker via Colima) only. The CI workflow has not run.

**This is the single source of truth for implementation.** It merges the earlier plan drafts with the corrections from the
design reviews (R1–R10). Earlier drafts and review notes (including the reasons for declined recommendations) are kept locally
and are not part of this repository; the defects they found are logged in `AI_AUDIT.md`.

---

## 0. Pitch (your opening line in the defense)

> bondforge compiles each term sheet **once** into an exact, auditable contract (rational day-count factors, exact
> coupon amounts), resolves it at a settlement date, then reprices whole portfolios against any market snapshot through
> a **vectorised NumPy kernel** that is checked against a **50-digit Decimal reference**, **hand-derived fixtures**
> and **QuantLib**. Every supported convention is named and tested, and anything unsupported fails with a typed error.
> A separate demand module estimates **price elasticity of demand** with HC3 uncertainty, Monte Carlo calibration
> evidence and explicit identification caveats, and connects to the pricer through an explicitly defined duration bridge.

---

## 1. Rubric → evidence

| Pillar | Evidence | Command |
|---|---|---|
| Correctness & invariants (35) | Hand-derived golden fixtures; QuantLib parity matrix (MATCH / MISMATCH / UNSUPPORTED with reasons; MISMATCH fails); invariant + property tests; adversarial suite; typed errors | `make test`, `make oracle`, `python -m bondforge verify --bonds … --market … --calendars …` |
| Engineering rigor (25) | Layered package with sibling dependencies, immutable compiled objects, hashed lock, digest-pinned image, CI, README, ruff + mypy | `make run` (fresh clone), `make check` |
| Performance & quant depth (20) | Cold/warm/kernel benchmarks (median, p95, n stated), parity error distribution, isolated-process RSS; elasticity bias/RMSE/coverage over 500 seeds with failure rate | `make benchmark`, `make montecarlo` |
| Defense (20) | `explain` hand-trace, decision log (§9), live drills (§13) | you + `explain` |

---

## 2. Scope

| Area | Supported | Rejected with a typed error |
|---|---|---|
| Instruments | `FIXED_RATE_BULLET`, `ZERO_COUPON` | floating, callable/putable, inflation-linked, convertible, amortizing, negative coupon |
| Frequency | 1, 2, 4, 12 (zero coupon: none) | anything else |
| Day count | `ACT_360`, `ACT_365F`, `E30_360`, `ACT_ACT_ISDA`, `ACT_ACT_ICMA` | unknown/ambiguous names (`30/360`, `ACT/ACT`) |
| Schedule | backward from maturity; optional `first_coupon_date` on the maturity roll grid (regular, short, or long ≤ 2 tenors); EOM flag | stub date off the grid, long stub > 2 tenors, back stubs |
| Business days | `UNADJUSTED`, `FOLLOWING`, `MODIFIED_FOLLOWING`, `PRECEDING`; payment adjusted, accrual unadjusted | adjusted-accrual contracts |
| Calendars | separate reference-data file `calendars.json`: weekend set + holidays per id | unknown id, no working weekday |
| Settlement | T+n business days from valuation, or explicit `--settlement-date` (explicit wins) | before valuation or accrual start; on/after the final payment (status `MATURED`); inside a payment/accrual gap; `ex_coupon_days ≠ 0` |
| Curves | `CONTINUOUS_ZERO_RATE` or `DISCOUNT_FACTOR` nodes, ACT/365F time, log-linear DF, anchor `(0, logDF=0)` | coverage short of the **last adjusted payment**, extrapolation, duplicate/unsorted/conflicting nodes, explicit anchor DF ≠ 1, DF ≤ 0, non-finite values, currency mismatch |
| Analytics | YTM `ACT365F_PERIODIC`; yield duration/convexity/DV01; curve duration/convexity/DV01; 9-point curve scenarios; `--spread-bp` | non-positive dirty target; YTM outside (−m, 1e4]; \|spread\| > 10,000 bp; total applied shift > 1.05 |
| Demand | log-log OLS, intercept + (B−1) bond dummies, optional numeric controls, HC3, diagnostics, finite scenarios, bridge, MC validation | constant price after projection, rank deficiency, time-invariant controls collinear with FE, price/qty ≤ 0, df < 10, > 500 bonds in dense design |
| Stretch (only after Gate 4) | z-spread, key-rate DV01 | — |
| Out | 2SLS, India/SEBI preset, REST/UI, process parallelism, amortizers | — |

**Input domain bounds.** These keep the float64 path representable. They are documented scope limits, not market claims:
- notional ∈ [0.01, 1e15]
- coupon_rate = 0 or coupon_rate ∈ [1e-8, 1)
  - the lower limit is there so positive coupons cannot underflow
  - the error hint reads "rates are decimals: 0.08 = 8%; use 0 for no coupon"
- redemption % ∈ [1, 1000]: a fixed-rate bullet redeeming below 1% of par is out of scope, and this also prevents underflow (e.g. a redemption of `1e-404` parses to float 0.0)
- dates in 1900–2200, maturity ≤ 100 y after accrual start
- curve value: |zero rate| ≤ 1, or DF ∈ (1e-12, 1e3); curve nodes ≤ 101 y after valuation
- **total curve shift:** |spread + scenario shock + key-rate bump| ≤ 1.05, checked at runtime for every shock that is actually applied
  - `--spread-bp` alone is limited to |spread| ≤ 10,000 bp (= 1.00)
  - the scenario set adds ≤ 200 bp and key-rate bumps add 1 bp
  - z-spread (stretch) searches only within |z| ≤ 1.0
- ≤ 100k holidays per calendar
- ≤ 1,201 packed flows per bond (≤ 1,200 periods over 100 y; redemption is paid together with the final coupon)

**Why these bounds keep float64 finite and nonzero.** This is the proof. The constants were computed in a standalone script, and the runtime checks stay in place regardless.
1. **Accrual factor of any period.** A period is at most 2 tenors (a long stub), so it lasts at most 24 months, which is at most 732 days.
   - Upper bound: across all five day counts the factor is ≤ 732/360 ≈ **2.034** (ACT/360 is the worst case; ICMA long stubs are ≤ 2/f ≤ 2).
   - Lower bound: the smallest *positive* factor is ≥ **1/372** (a 1-day ICMA monthly period with a 31-day reference; ACT/ACT ISDA, ACT/365F, ACT/360 and 30E/360 give 1/366, 1/365, 1/360 and 1/360).
   - Special case: 30E/360 can give an **exact zero** for a real period (30th → 31st). That is a genuine zero cash flow, not underflow. It is kept as exactly 0.0 and skipped by the log-space YTM.
2. **Largest flow** ≤ N·c·2.034 + N·R/100 < 1e15·2.034 + 1e15·10 ≈ **1.204e16**.
3. **Smallest positive flow** ≥ min(0.01·1e-8·(1/372), 0.01·1/100) ≈ **2.69e-13**.
4. **Discount exponent.**
   - Every node and interpolated value satisfies |logDF| ≤ 101: zero rates give |r·t| ≤ 101, and DF quotes give |ln DF| ≤ 27.7.
   - The settlement ratio D(d)/D(s) therefore has |log| ≤ 202. DF quotes alone can push the ratio to 1e15; an earlier "~1e22" bound ignored this and was wrong.
   - The combined shift adds |δ_total·(t_d − t_s)| ≤ 1.05·101.
   - In total, |exponent| ≤ **L = 308.05**, so e^L ≈ 6.09e133.
5. **Upper bound:** |PV sum| ≤ 1,201 · 1.204e16 · e^L ≈ **8.8e152**, and per 100 ≤ 8.8e156. Both are below the float64 maximum of 1.8e308. Curve-risk sums multiply by τ ≤ 101 or τ² ≤ 1.02e4, which is still far from overflow.
6. **Lower bound:** the smallest nonzero PV term is ≥ 2.69e-13 · e^−L ≈ **4.4e-147**. That is above the smallest normal float64 (2.2e-308), so no positive amount or PV underflows or turns subnormal.

The bounds make overflow and underflow impossible in curve pricing and curve risk. The runtime checks are still kept:
- `compile_portfolio` asserts that every exact amount > 0 converts to a float > 0. Exact zeros are legitimate and pass through as 0.0.
- `NumericalError` is raised after `exp`, after the sums, and on the outputs

They are needed because the yield solver (§5.7), the scenario combinations and future changes can leave this envelope.

---

## 3. Data contracts

All dates are ISO `YYYY-MM-DD`. Rates are decimals. Every numeric field that is an input to pricing is a **decimal string**, parsed into `Fraction`
exactly. Unknown fields that affect valuation are errors. JSON is written with `allow_nan=False`.

- **`bonds.json`**: `schema_version`, `bonds[]` with the v1 §5.1 fields (`bond_id, instrument_type, currency, notional,
  coupon_rate, issue_date, accrual_start_date, maturity_date, coupon_frequency, day_count, calendar_id,
  payment_convention, end_of_month, first_coupon_date, settlement_lag_business_days, redemption_percent, curve_id,
  ex_coupon_days`). `schedule_direction` and `penultimate_coupon_date` are **removed**: they are not supported and must not be present.
- **`calendars.json`**: `schema_version`, `calendars[]` of `{calendar_id, weekend_days[0..6], holidays[]}`.
  This is reference data kept **separate from market snapshots**, so a new snapshot cannot change the calendar used to compile payment dates (R6).
- **`market.json`**: `schema_version, snapshot_id, valuation_date, curves[]` (v1 §5.2 curve fields, without calendars).
- **`demand.csv`**: `observation_id, bond_id, observed_at (tz-aware), clean_price_per_100, quantity_demanded,
  [numeric controls…], source`. Only one price basis exists: **clean per 100**. A `price_per_100`/`dirty` column is rejected (R4).
- **`quotes.csv`** (stretch, z-spread): `bond_id, clean_price_per_100`.
- **Pricing result**: v1 §5.3 shape plus `status ∈ {OK, MATURED, ERROR}` with `error_type` and `message`, `engine`, and conventions echoed.
  Optional analytics are `null` with a `*_reason` field.

Sample data: `sample_data/bonds.json` = **25 rows: 21 valid + 4 deliberately invalid** (each has an `expected_error`
tag in a sidecar `sample_data/expected_invalid.json`, so the demo can tell expected rejections from unexpected failures).

---

## 4. Architecture

### 4.1 Data flow and lifetimes (R6)

```mermaid
flowchart LR
    B[bonds.json + calendars.json] --> C[compile_contract: periods, exact amounts]
    C --> S[resolve_settlement: eligibility, accrued]
    S --> P[compile_portfolio: groups of packed arrays]
    M[market.json] --> K[compile_market: curves]
    P --> E[price: reference / scalar / batch]
    K --> E
    E --> A[analytics: yield + curve risk, scenarios]
    D[demand.csv] --> F[elasticity fit]
    F --> J[bridge]
    A --> J
```

```python
compile_contract(spec: BondSpec, cal: Calendar) -> CompiledContract       # market-independent
resolve_settlement(c: CompiledContract, s: date) -> ResolvedBond           # settlement-dependent
compile_portfolio(rows: Sequence[ResolvedBond | RowError]) -> CompiledPortfolio
compile_market(snap: MarketSnapshot) -> CompiledMarket
price_batch(p: CompiledPortfolio, m: CompiledMarket, *, shifts_bp=(0,), chunk_cells=2**24) -> BatchResult
```

**Reuse rules.** There is no shared cache. Callers hold explicit objects and are **responsible for rebuilding** them when inputs change.
Having no cache does not make misuse impossible: a caller can still pass a portfolio resolved for yesterday's settlement together
with today's market. The engine therefore **detects incompatibility at price time and raises an error; it never repairs silently.**

Each `CompiledPortfolio` records its settlement provenance:
- `settlement_mode ∈ {AUTO_T_PLUS_N, EXPLICIT}`
- `resolved_for_valuation_date` (AUTO mode only)
- per group: `settlement`, `currency`, `last_payment_ord`

Each `CompiledContract` stores the `Calendar` value it was compiled against.

| Change | Caller must redo | Check at price time that catches an omitted rebuild |
|---|---|---|
| New rates, same valuation date | `compile_market` | — (valid reuse) |
| New valuation date, auto T+n | `resolve_settlement` + `compile_portfolio` (contracts reused) | AUTO mode: `portfolio.resolved_for_valuation_date ≠ market.valuation_date` → `SettlementError("portfolio resolved for <d1>, market valued <d2>; re-resolve")` |
| Explicit settlement change | `resolve_settlement` + `compile_portfolio` | EXPLICIT mode: every group needs `settlement ≥ market.valuation_date`, else `SettlementError` |
| Any new market | — | per group: curve exists, currency matches, curve covers `settlement` and `last_payment_ord`, else `CurveDomainError` |
| Calendar or term change | `compile_contract` onward | `compile_portfolio` rejects contracts compiled against different `Calendar` values for the same `calendar_id` |

Tests (part of I19):
- yesterday's AUTO portfolio priced with today's market raises an error
- an EXPLICIT portfolio with settlement before the new valuation date raises an error
- a new market with a shorter curve raises an error
- valid reuse (new rates only) reprices correctly

Content fingerprints remain optional and are needed only if a cross-request cache is ever added.

### 4.2 Package (sibling dependencies, no cycles)

```
src/bondforge/
  __init__.py  __main__.py
  errors.py        BondforgeError → ValidationError, UnsupportedConventionError, CurveDomainError,
                   SettlementError, NumericalError, SolverError, IdentificationError (bond_id/field/reason)
  tolerances.py    the one numerical policy (§7)
  models.py        frozen dataclasses (tuples only, inputs copied) + enums + domain validation
  io.py            parse JSON/CSV → models; serialize results; preserve input order
  conventions/     dates.py (add_months, month-end), calendar.py, daycount.py (registry → Fraction)
  contract/        schedule.py (compile_contract), settlement.py (resolve_settlement)
  market/          curve.py (compile_market, float + Decimal evaluation, shift/bump)
  pricing/         reference.py, scalar.py, batch.py
  analytics/       yield_risk.py (YTM, yield D/C/DV01), curve_risk.py (curve D/C/DV01, scenarios), bridge.py
  demand/          elasticity.py (fit, HC3, diagnostics, scenarios), synth.py (seeded DGPs), montecarlo.py
  verify.py        runtime checks with PASS/FAIL/NOT_RUN
  cli.py           demo | price | explain | verify | elasticity | benchmark | generate
```

Allowed imports: `conventions ← contract`, `conventions ← market`; `pricing ← contract, market`; `analytics ← pricing`;
`demand` is independent; `bridge` imports `analytics` + `demand` results (data only); `cli` imports everything.

### 4.3 Core types

```python
@dataclass(frozen=True)
class Period:
    accrual_start: date; accrual_end: date; payment_date: date      # accrual unadjusted, payment adjusted
    refs: tuple[tuple[date, date], ...]                              # ICMA reference intervals, () otherwise
    factor: Fraction                                                 # exact
    kind: Literal["REGULAR", "SHORT_STUB", "LONG_STUB", "ZERO"]

@dataclass(frozen=True)
class CompiledContract:
    spec: BondSpec                          # notional, rate, redemption as Fraction (exact from decimal strings)
    periods: tuple[Period, ...]
    coupons: tuple[Fraction, ...]           # N·c·factor, exact
    redemption: Fraction                    # N·redemption%/100, exact, paid with final period

@dataclass(frozen=True)
class ResolvedBond:
    contract: CompiledContract; settlement: date
    first_live: int                         # index of first period with payment_date > settlement
    accrued: Fraction                       # exact
    flows: tuple[tuple[date, Fraction], ...]  # eligible, per period (no same-date aggregation)

@dataclass(frozen=True)
class CompiledGroup:                        # one (curve_id, settlement); arrays copied + setflags(write=False)
    curve_id: str; settlement: date; currency: str
    offsets: np.ndarray        # (B+1,) int64; [0]=0, [-1]=M, strictly increasing
    pay_ord: np.ndarray        # (M,) int64
    amounts: np.ndarray        # (M,) float64
    uniq_ord: np.ndarray       # (U,) int64      — computed at compile time
    inverse: np.ndarray        # (M,) int64      — computed at compile time
    accrued, notional: np.ndarray               # (B,) float64
    row_index: np.ndarray      # (B,) int64 → input row

@dataclass(frozen=True)
class CompiledPortfolio:
    groups: tuple[CompiledGroup, ...]
    row_status: tuple[RowStatus, ...]       # one per input row (OK / MATURED / ERROR)
    input_count: int
```

**Exactness rule (R5).** Contractual quantities are `Fraction` from term sheet to result. Decimal appears only
inside `reference.py` under an explicit `localcontext(prec=P, rounding=ROUND_HALF_EVEN)`, which converts each Fraction as
`Decimal(num)/Decimal(den)` *inside* that context and rebuilds the curve logs/interpolation there. The float path converts
each Fraction once in `compile_portfolio`. The 80-digit check reruns from the same Fractions.

---

## 5. Financial mathematics

### 5.1 Dates and calendar
- `add_months(anchor, n, eom)`: clamp the day to the month length. If `eom` is set and `anchor` is a month-end, return the month-end.
- `adjust(d, rule)`: FOLLOWING / PRECEDING / MODIFIED_FOLLOWING (falls back to preceding when the next business day is in the next month) / UNADJUSTED.
- `add_business_days(d, n)`. Every loop is bounded (≤ 366 calendar steps per business day), otherwise `ValidationError`.
- T+0 rolls valuation FOLLOWING (documented).

### 5.2 Day counts: `fn(start, end, *, refs=(), freq=None) -> Fraction`
- ACT/360 = days/360; ACT/365F = days/365.
- 30E/360: `D1=min(D1,30)`, `D2=min(D2,30)`, then `(360ΔY+30ΔM+ΔD)/360`.
- ACT/ACT ISDA: split at 1 Jan, days/365 or days/366 for each year.
- ACT/ACT ICMA: `Σ_{(u,v)∈refs} days(overlap([start,end),[u,v))) / (freq·days(u,v))`. The refs must be ordered, non-overlapping,
  and their intersections must cover `[start, end)` **exactly once**, otherwise `ValidationError`.
- Equal dates give 0; reversed dates are an error.

### 5.3 Schedule (R1: single maturity anchor)
```
tenor = 12 // freq
grid[k] = add_months(maturity, -k*tenor, eom)  for k = 0, 1, 2, ...     # NEVER re-anchor at a clamped date
if first_coupon_date given:
    k* = index with grid[k*] == first_coupon_date, else UnsupportedConvention("first coupon not on roll grid")
else:
    k* = largest k with grid[k] > accrual_start
regular boundaries = grid[k*], grid[k*-1], ..., grid[0]=maturity
front period = [accrual_start, grid[k*]):
    accrual_start == grid[k*+1]                     → REGULAR, refs = ((grid[k*+1], grid[k*]),)
    grid[k*+1] < accrual_start < grid[k*]           → SHORT_STUB, refs = ((grid[k*+1], grid[k*]),)
    grid[k*+2] <= accrual_start < grid[k*+1]        → LONG_STUB (explicit first_coupon only),
                                                       refs = ((grid[k*+2], grid[k*+1]), (grid[k*+1], grid[k*]))
    otherwise                                       → UnsupportedConvention("stub > 2 tenors")
    (no first_coupon given and accrual_start < grid[k*+1] is impossible by the choice of k*)
regular period [grid[j+1], grid[j]) → refs = ((grid[j+1], grid[j]),), factor exactly 1/freq under ICMA
payment_date = cal.adjust(accrual_end, payment_convention); require payment_date ≥ accrual_start
zero coupon: one period [accrual_start, maturity), no coupon, redemption only
```
Checks: periods partition `[accrual_start, maturity)` (I01); boundaries strictly increasing; maturity appears once.

### 5.4 Cash flows, accrued, entitlement
- coupon_i = N·c·factor_i; redemption = N·R/100, paid on the final payment date. All exact.
- Eligible: `payment_date > settlement`. A payment on the settlement date goes to the seller.
- Accrued: for the period with `accrual_start ≤ s < accrual_end`, `AI = N·c·yf(accrual_start, s, refs)`. ICMA uses the same
  refs with overlap clipped to `[accrual_start, s)`. Zero coupon: AI = 0.
- **Gap rule:** if `payment_date ≠ accrual_end`, settlement in `[min(p,e), max(p,e))` raises `SettlementError` (both
  FOLLOWING and PRECEDING cases are tested and disclosed).
- Outstanding notional = N (bullets). Per 100 = 100·amount/N.

### 5.5 Curve
- `t = Fraction(days(v,d), 365)`; zero: `logDF = −r·t`; DF: `logDF = ln DF`; anchor `(0, 0)`. A node dated
  on the valuation date is accepted only if it implies logDF = 0 (DF = 1, or any zero rate since t = 0). It replaces the implicit anchor; duplicate or conflicting anchors are rejected.
- **Coverage:** every curve must cover the latest *adjusted* payment of any bond priced on it, as well as the settlement date.
- Float: domain check first, then `searchsorted` + linear interpolation in logDF (`np.interp` clamps silently, so it is never used without the check).
- `D_s(d) = exp(logDF(d) − logDF(s))`. After exponentiation and summation, check for finiteness and DF > 0 (`NumericalError`).
- Parallel shift δ (continuous): `logDF'(t) = logDF(t) − δ·t`. `--spread-bp` applies this before pricing.
- Key-rate (stretch): bump node j's zero rate, `logDF_j −= δ·t_j`, then re-interpolate; use central ±1 bp.

### 5.6 Pricing
`Dirty(s) = Σ eligible CF_i · D_s(d_i)`; `Clean = Dirty − AI`; per-100 values divide by the outstanding notional.
Rounding happens only at serialisation (documented decimals). PVs are never rounded before summation.

### 5.7 Yield risk (convention `ACT365F_PERIODIC`)
- `τ_i = days(s, pay_i)/365`, m = coupon frequency (1 for zeros), `P(y) = Σ CF_i·exp(−m·τ_i·log1p(y/m))`, domain y > −m.
- Target dirty = `N·clean_per_100/100 + AI`, which must be > 0.
- **Solve in log space.** The direct formula overflows near y → −m: for m = 12, τ = 100 and y = −m + 1e-8, `(1+y/m)^(−mτ)` raises `OverflowError`. Instead define
  `g(y) = logsumexp_i(ln CF_i − m·τ_i·log1p(y/m)) − ln(target)`. It is strictly decreasing, finite on the whole domain, and its root is the YTM.
  Zero-amount flows (0% coupons) are skipped, since ln 0 is undefined; every remaining CF is > 0 and τ is > 0 because payments are strictly after settlement.
  The bracket and log-space evaluation were checked in a standalone script: the −1 continuous-rate zero below, a 100-year monthly bond priced at
  1e60 (YTM ≈ −1.263), and the same bond at 1e-3 (YTM ≈ 6000). None of them overflowed.
- **Bracket in both directions.** Start from `lo = −0.5·m`, `hi = 1.0`; if `−0.5·m ≥ 1.0`, use `lo = 0.5`.
  - While `g(lo) < 0`: move `lo` halfway towards the bound, `lo ← −m + (lo + m)/2`. Stop with `SolverError("yield below supported domain")`
    once `lo + m < 1e-12·m`.
  - While `g(hi) > 0`: double `hi`, up to `hi ≤ 1e4`, otherwise `SolverError("yield above supported domain")`.
  - Then run `brentq(g, lo, hi, xtol=1e-15, rtol=4·eps)`.
- **Acceptance:** `|exp(g(y*)) − 1| ≤ 1e-12` (the relative price residual), otherwise `SolverError`. No clipping and no silent defaults.
- Example the bracket must handle: a 1-year zero (m = 1) on a continuous rate of −1 has price 271.8281828 per 100 and YTM = e⁻¹ − 1 =
  **−0.6321205588**. A fixed lower bound of −0.5 misses this root.
- **Risk numbers, also overflow-free:** with weights `w_i = softmax_i(ln CF_i − m·τ_i·log1p(y/m))` and `a = 1 + y/m`,
  - `D_yield = Σ w_i·τ_i / a`
  - `C_yield = Σ w_i·τ_i·(τ_i + 1/m) / a²`
  - `yield_DV01 = D_yield·P·1e-4`

  These are algebraically equal to v1 §8.5, computed on the **dirty** price.

### 5.8 Curve risk (R3)
- `PV_i = CF_i·D_s(d_i)`, `P(δ) = Σ PV_i·e^{−δτ_i}`
- `D_curve = Σ τ_i·PV_i / P`, `C_curve = Σ τ_i²·PV_i / P`
- `curve_DV01 = (P(−1bp) − P(+1bp))/2`
- **Scenario set (9 points):** 0, ±1, ±25, ±100, ±200 bp, all computed in one matrix pass. The report compares the actual ΔP/P with the
  curve Taylor estimate `−D_curve·δ + ½C_curve·δ²`. Yield-derivative Taylor estimates are used only for YTM shocks.
- Every output field names its shocked variable (`yield_*` vs `curve_*`), its units, and the dirty denominator.

### 5.9 Batch kernel
1. Compile time: group by `(curve_id, settlement)`, pack `offsets/pay_ord/amounts`, compute `uniq_ord, inverse`. Matured
   and error rows never enter a group. An empty group or portfolio returns statuses without calling `reduceat`.
2. Price time, per group and per chunk: `t_u = (uniq_ord − v)/365` → domain check → logDF interpolation → subtract `logDF(s)` →
   for K shifts build a `(K, U)` matrix `exp(logDF_u − δ_k·(t_u − t_s))` → gather `[:, inverse]` → `× amounts` →
   `np.add.reduceat(…, offsets[:-1], axis=1)`.
3. **Chunking:** bond-aligned chunks such that `K × M_chunk ≤ chunk_cells` (default 2²⁴ ≈ 16.8M cells ≈ 134 MB per
   float64 temporary). The budget covers kernel temporaries, not total RSS. Example of why it is needed: 100k × 30y monthly = 36M flows, and a 7×M array would be 2.0 GB.
4. Restore input order via `row_index`. The scalar engine starts from the **same** `CompiledPortfolio` + `CompiledMarket` (fair comparison).

---

## 6. Demand elasticity (R4, R8)

- **Model:** `log Q_i = α + Σ_{b≠b0} γ_b·1[bond=b] + β·log P_clean,i + θ'·z_i + ε_i`, where z = centred and scaled numeric controls.
- **Solve:** `np.linalg.lstsq` / QR. Checks:
  - rank = p
  - condition number ≤ 1e10
  - `df = n − rank ≥ 10`
  - **residual variance of log P after projecting on the other regressors** > 1e-12 (Frisch–Waugh)
  - controls that are constant within every bond (collinear with FE) raise `IdentificationError` naming the control; nothing is silently dropped
  - dense dummy design capped at 500 bonds
- **Uncertainty:** HC3, `Cov = (X'X)⁻¹X' diag(e_i²/(1−h_i)²) X(X'X)⁻¹`, computed through QR (`h_i` = row norms² of Q). Raise an error if
  `max h_i > 1 − 1e-8`. Use a t(df) 95% CI. This is an approximation. **Assumption stated in output:** errors independent across observations.
  Not validated for serially or cross-sectionally dependent panels; cluster/block methods are listed as an extension.
- **Zero SE** (noiseless data): `se = 0`, `t_stat = null`, `t_stat_reason = "zero residual variance"`. The JSON stays finite.
- **Output:** `model, price_basis="CLEAN_PER_100", data_source, n_used, n_excluded{reason:count}, elasticity, se_hc3,
  ci_95, t_stat, df, r2, condition_number, max_leverage, identification_assumption, warnings, scenario_results`.
- **Finite scenarios:** `Q_new/Q_old = (P_new/P_old)^β`, with a warning when `P_new` lies outside the observed price range for that bond.
- **Bridge (`analytics/bridge.py`):** for a bond with dirty P_d, clean P_c > 0, and fixed settlement (AI is constant):
  - yield shock: `d ln Q/dy = −β·D_yield·P_d/P_c`
  - curve shock: `d ln Q/dδ = −β·D_curve·P_d/P_c`
  - displayed as "% change in demand for a +1 bp **yield** (or **curve**) increase" = `100·(d ln Q/dy)·1e-4`
  - finite shocks are repriced, then `(P_c,new/P_c,old)^β`
  - every bridge output carries the association/identification caveat
- **Synthetic DGPs (`synth.py`, seeded):**
  - exogenous homoskedastic
  - exogenous heteroskedastic
  - endogenous: an unobserved demand shock moves both price and quantity

  True β ∈ {−0.5, −1.5, −3.0}. These are experiment parameters, not claims about real demand.
- **Monte Carlo (`make montecarlo`, outside `make run`):** 500 seeds × n ∈ {200, 1000} × 3 DGPs. Reports:
  - bias, RMSE, mean CI width
  - coverage with MC SE `√(p̂(1−p̂)/n_ok)`
  - the **fit failure count**

  Every seed's status goes to `results/montecarlo.csv`. Held-out seed list is fixed in code.

---

## 7. Numerical & verification policy (R9): `tolerances.py`

| Check | Rule (fixed **before** running held-out tests) |
|---|---|
| Day counts, schedules, exact amounts | exact `Fraction` equality |
| batch/scalar vs reference, per 100 | `abs(Δ) ≤ 1e-9 + 1e-10·abs(ref)`; also publish max / p99 / median absolute error |
| amounts | the same check applied to per-100 values; report currency errors separately |
| reference 50 vs 80 digits | ≤ 1e-40 relative |
| QuantLib oracle, per 100 | ≤ 1e-8 absolute (QuantLib is double precision) |
| analytic vs central finite difference | relative ≤ 1e-6 (h = 1e-5) |
| solver residual | `|exp(g(y*)) − 1| ≤ 1e-12` (relative price residual) |
| key-rate Σ vs parallel DV01 (stretch) | relative ≤ 1e-4 (first-order agreement only) |

Changing any tolerance after seeing results requires an AI_AUDIT/decision-log entry explaining why.

**Oracle (QuantLib, `tests/oracle/`).**
- Build bonds from the **raw term sheet** using `ql.Schedule` (Unadjusted accrual, `paymentConvention` separate),
  `ql.DiscountCurve` (log-linear, Actual365Fixed) and `ActualActual(Bond)` for ICMA.
- Make settlement-date cash-flow inclusion explicit (`includeSettlementDateFlows=False`).
- Save and restore the evaluation date.
- Yield comparison uses Actual365Fixed + `Compounded` at frequency m, and includes one irregular (stub) bond.
- Status per fixture goes to `results/oracle_matrix.csv`:
  - `MISMATCH` fails the test.
  - `UNSUPPORTED_BY_COMPARISON` is allowed only with a reason drawn from a fixed enum (e.g. `QL_NO_E30_EOM_VARIANT`).
- `ORACLE_REQUIRED=1` (Docker, CI) means a missing QuantLib is a failure.

**Runtime `verify`.**
- Runs on user input: reference parity, I01–I07, I11, I15, I16 (shuffle), I17 (two chunk sizes).
- Statuses are `PASS` / `FAIL` / `NOT_RUN` (with reason).
- It says that it is *not* the full regression suite.
- Exit code ≠ 0 on any FAIL, independent of `--strict`.

---

## 8. Tests

### 8.1 Golden fixtures (expected values derived by hand; verified with standalone arithmetic)

| ID | Case | Expected |
|---|---|---|
| G1 | Cash flows 80, 80, 1080 at explicit τ = 1, 2, 3 (pure discounting function, no dates), flat 10% annual | 950.2629601803155 |
| G2 | DF(v→s)=0.98, DF(v→pay)=0.90, redemption 1000 | 918.3673469387755 (not 900) |
| G3 | ICMA long front stub: start 2026-03-01, first coupon 2026-12-15, semiannual, maturity 2029-06-15, 8%, face 1000 | factor **72/91**, coupon **5760/91** |
| G3b | ICMA anchor (R1): monthly, maturity 2027-05-30, eom=false, start 2027-01-15, first coupon 2027-02-28 | factor **23/186** (re-anchoring would give 11/93) |
| G3c | **EOM long stub:** monthly, ICMA, 8%, face 1000, maturity 2027-04-30, accrual start 2027-01-15, first coupon 2027-02-28, **eom=true** | grid …2026-12-31, 2027-01-31, 02-28, **03-31**, 04-30; LONG_STUB refs (12-31, 01-31), (01-31, 02-28); factor **47/372**, coupon **940/93** ≈ 10.10753; [02-28, 03-31) factor exactly 1/12 |
| G3c′ | Same inputs, **eom=false** | grid …2026-12-30, 2027-01-30, 02-28, **03-30**, 04-30; factor **23/186**, coupon **920/93** ≈ 9.89247. The EOM flag changes both payment dates and the stub factor. |
| G-Y | YTM lower bracket: 1-year zero, continuous zero rate −1 | dirty 271.8281828459045 per 100 → YTM −0.6321205588285577 (= e⁻¹ − 1) |
| G3d | Explicit first_coupon equal to a regular grid date with start one tenor earlier | `REGULAR`, factor 1/f |
| G3e | Short stub (no first_coupon given) | one ref period, factor < 1/f |
| G4 | ACT/ACT ISDA 2027-12-15 → 2028-03-15 | 17/365 + 74/366 |
| G5 | 30E/360 2026-02-28 → 2026-08-31 | 182/360 |
| G6 | ACT/360, ACT/365F over 90 days | 1/4, 90/365 |
| G7 | Monthly EOM from 31 Jan 2027 | 28 Feb → **31 Mar** |
| G8 | 31 Aug 2030 (Sat) MODIFIED_FOLLOWING / FOLLOWING | 30 Aug / 2 Sep |
| G9 | Zero coupon | redemption × D_s(maturity) |
| G10 | **Par (R2):** annual ICMA, 2025-01-01 → 2027-01-01, unadjusted, c = y = 8%, settle 2025-01-01 | clean = 100 (τ = 1, 2 exactly) |
| G10b | Non-par counterexample: semiannual, 2027-01-01 → 2028-01-01, c = y = 8% | 100.00124005380822 (≠ 100), YTM round trip still exact |

> G1 is a pure discounting fixture (explicit τ). Calendar dates are not used because ACT/365F times spanning
> leap years are not integers.

### 8.2 Invariants
v1 I01–I23. The clarifications that still apply:
- I05 (clean + accrued = dirty) holds by definition for **every** valid settlement in the supported domain.
- I06 (accrued resets to 0 and the previous coupon is not double-counted) is asserted at aligned accrual/payment boundaries. Gap settlements are rejected (§5.4), so no other boundary case exists.
- I10 is G10.
- I09 requires positive CFs.
- I19 becomes "a new `CompiledMarket` with changed rates under the same curve_id gives new prices; mutating caller-owned input lists or arrays after compilation does not change results".
- I23: 4 snapshots priced concurrently in a `ThreadPoolExecutor` equal sequential results **in the same environment** (no claims about speed or cross-platform bitwise equality).

Property tests (Hypothesis, 5): I01/I02/I05; I03/I04/I09; I16; I17; I12.

### 8.3 Adversarial suite
v1 §11.3, plus:
- coupon_rate = 8 (unit hint)
- **envelope boundary tests (§2 bounds):** for each bound, a value just inside is accepted and a value just outside is rejected:
  - coupon 1e-8 vs 9e-9
  - redemption 1% vs 0.99%
  - notional 0.01 / 1e15
  - total shift 1.05
  - 101-year nodes
- **corner test:** 1e15 notional, coupon 0.99999999, redemption 1000%, long ACT/360 stub, 100-year monthly, zero rates ±1, spread ±10,000 bp plus ±200 bp scenario. Every output must be finite. Strict positivity is required only for quantities that are contractually or mathematically positive and are not differences: an exact amount > 0 must convert to a float > 0, and so must its PV and the dirty price. Structural zeros stay valid and are tested exactly: zero coupons (rate 0 or a 30E/360 zero-day period), zero accrued (settlement on an accrual start, or zero-coupon bonds), and the price change under the 0 bp scenario. **Clean price and scenario differences suffer floating-point cancellation** (a clean reference of 1e-21 was observed to come out as about -4.4e-16 in float64), so they are compared to the reference with the per-100 tolerance (1e-9 + 1e-10*|ref|), and sign agreement is required only when |reference| exceeds that error budget. A clean price that is not positive is a valid curve-pricing result, but the log-price demand response is undefined there and is reported as unavailable (never as a number).
- **minimum-amount test:** notional 0.01, coupon 1e-8, 1-day ICMA monthly stub, redemption 1%. All positive flows survive the float conversion
- 30E/360 period from the 30th to the 31st gives an exact 0 coupon. The YTM skips it, and it is not flagged as underflow
- 1-day stub
- maturity tomorrow
- 100-year bond
- single-node curve (valid)
- negative rates with DF > 1
- 10 consecutive holidays
- FOLLOWING payment past the last curve node (coverage error)
- duplicate bond_id, NaN, unknown field, empty portfolio, all-invalid portfolio
- control collinear with FE
- constant within-portfolio price
- demand file with a dirty-price column

---

## 9. Decision log (defense answers)

| # | Decision | Why |
|---|---|---|
| D1 | Contract amounts are exact `Fraction` | Precision is never lost before the reference engine runs; rounding is never context-dependent |
| D2 | compile contract → resolve settlement → pack; market compiled separately | A rate update redoes only market work, and each stage has an obvious lifetime |
| D3 | Unadjusted accrual, adjusted payment | Holidays move cash, not interest |
| D4 | Single maturity anchor with grid indices | No roll drift and no stub re-anchoring (the R1 bug) |
| D5 | No stub inference | Long stubs only when explicitly requested |
| D6 | Log-linear DF, ACT/365F time | DFs stay positive, forwards are flat between nodes, and it matches `ql.DiscountCurve` |
| D7 | `D(d)/D(s)` | Dirty price is a settlement-date value |
| D8 | No extrapolation; coverage to the last adjusted payment | Fail closed |
| D9 | Reject settlement in a payment/accrual gap | Entitlement there is jurisdiction-specific |
| D10 | Three engines | Decimal = numerical reference, scalar = fair baseline, batch = production |
| D11 | Packed ragged arrays, unique-date dedup at compile time, cell-budget chunks | No padding, no Python loop per flow, bounded memory |
| D12 | YTM `ACT365F_PERIODIC` | One explicitly named convention that QuantLib can replicate |
| D13 | Separate yield and curve risk | A shock to y is not a shock to the curve; each has its own derivatives |
| D14 | Brent + bracket expansion + residual check | Price is monotone, so the root is guaranteed with no hidden clipping |
| D15 | Clean-price-only demand data | One basis, one bridge formula |
| D16 | OLS + bond FE + HC3 via QR; independence assumption stated | Stable and robust to heteroskedasticity, with honest limits |
| D17 | Snapshot isolation, immutable objects, no caches | Correct under concurrency by construction |
| D18 | Calendars as reference data, separate from market snapshots | A snapshot cannot change payment dates behind the compiler's back |

---

## 10. Reproducibility & packaging (R10)

- **Python 3.12** in Docker: `python:3.12-slim-bookworm@sha256:<digest resolved at setup>`. Locally use `uv` with Python 3.12
  (the host has 3.15.2; recheck at setup whether QuantLib/NumPy wheels exist).
- `pyproject.toml` uses the `hatchling` build backend with `src/` package discovery.
- **One lock** for the single evaluation image (runtime + test + oracle + build backend):
  `uv pip compile pyproject.toml --extra dev --python-version 3.12 --generate-hashes -o requirements.lock`.
- Docker:
  - `pip install --require-hashes -r requirements.lock`
  - then `pip install --no-deps --no-build-isolation .` (the build backend is already installed from the lock)
- Env: `PYTHONHASHSEED=0 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 ORACLE_REQUIRED=1`.
- Verify at setup: Docker runtime present, host architecture, and wheel availability for that architecture. Claim support **only for the
  architecture(s) actually built** (likely arm64 locally, amd64 in GitHub CI).
- Makefile targets:

  | Target | What it does |
  |---|---|
  | `run` | docker build + demo |
  | `run-local` | demo without Docker |
  | `test` | test suite |
  | `oracle` | QuantLib parity |
  | `benchmark` | full benchmark set |
  | `montecarlo` | elasticity MC experiments |
  | `check` | ruff + mypy + tests |
  | `clean` | remove generated outputs |

- **`make run` (demo):** validate all 25 sample rows (4 expected rejections reported separately), price, reference parity on all valid
  bonds, risk + 9 scenarios, `explain` one stub bond, elasticity on `sample_data/demand.csv` (+ bridge), 10k mini-benchmark
  (5 reps), then write `results/` + `report.md`. Exit code is 0 only if there are no *unexpected* failures. The total time including the build,
  measured from a fresh clone, is recorded in the README.
- CI: GitHub Actions runs docker build → `make test` + `make oracle` in the container.

---

## 11. Benchmarks

| Layer | Timed | Compared |
|---|---|---|
| Cold | parse → validate → compile → price → serialize | batch |
| Warm | `compile_market` + price on an already-compiled portfolio (both paths include market compile equally) | scalar vs batch |
| Kernel | DF + PV + reduce | scalar vs batch; batch with/without unique-date dedup |
| Scenarios | 9 shocks in one pass vs 9 separate passes | batch |
| Reference | Decimal throughput (justifies D10) | reference |

- Workloads:
  - W1 = 1k, W2 = 10k, W3 = 100k heterogeneous (mixed freq/day count/stubs/calendars, 1–30 y)
  - W5 = W3 × 20 snapshots
- Each workload runs in its **own subprocess**, so peak RSS (`ru_maxrss`, normalised to bytes for macOS vs Linux) belongs to that workload.
- Report:
  - median and p95 with n ≥ 30 stated
  - bonds/s and flows/s
  - parity error stats on a disclosed sample (2,000 bonds)
  - environment: CPU, RAM, OS, Python, NumPy, lock hash, git SHA, thread env
- If numbers are weak, report them as they are and name the bottleneck.

---

## 12. Gates and schedule

| When | Gate | Deliverable | Exit evidence |
|---|---|---|---|
| Thu night | **0** | Docker + uv installed; skeleton, `python -m bondforge`, lock, Dockerfile, Makefile, CI, smoke test; `conventions/` + G4–G8 | `docker build` + smoke test pass from a clean clone |
| Fri | **1** | models/io, schedule (R1), settlement, curves, reference + scalar, `price` CLI | G1–G10b, negative tests, oracle parity on day counts/schedules/prices |
| Sat AM | **2** | elasticity core + synth + `explain` + `demo` | **tag v0.2**: one command covers pricing + elasticity end to end (fallback submission) |
| Sat PM | **3** | batch, groups, chunks, `verify`, 10k benchmark | parity, I16/I17/I19/I23, measured 10k numbers |
| Sat night | **4** | YTM, yield + curve risk, 9 scenarios, bridge, MC, W3/W5 benchmarks | FD checks, round trip, MC tables with failure rates |
| Sun AM | **5** | README, SUBMISSION (8 sections, ≤ 800 words counted), AI_AUDIT, 2 fresh-clone runs | **freeze 14:00**, push, verify reviewer access, submit by 16:00 |

**Cut order if behind:** key-rate DV01 → z-spread → W5 → Hypothesis count → W3 reduced to 50k (disclosed) → CI.
**Never cut:** elasticity + HC3, Decimal parity, golden fixtures, oracle, Docker run, SUBMISSION, AI audit.

**SUBMISSION.md:** headers copied verbatim from PDF p. 3. Test counts and metrics are pasted from `results/`. Record the implementation SHA in the report,
submit the final frozen SHA to the coordinator, and say that they differ (no claim of coordinator approval).

**AI_AUDIT.md:** log entries as they happen. Seed entries from this planning phase (real, and reproduced by the computations in `REASONS.md`):
- R1, the ICMA re-anchor bug in the AI-written v2 pseudocode
- R2, the false par fixture
- the YTM solver that bracketed only upward, missing roots below −0.5 (fixture G-Y), together with the direct-formula overflow near −m

Add implementation-time bugs only if they actually occur.

---

## 13. Live-defense drills

| Ask | Change | Time |
|---|---|---|
| Add a holiday on a coupon date | `calendars.json` (payment moves, accrual doesn't) | 1 min |
| Support 30/360 US | one function + registry entry + 2 golden tests | 10 min |
| +50 bp credit spread | `--spread-bp 50` | 1 min |
| T+2 settlement | `settlement_lag_business_days` / `--settlement-date` | 1 min |
| Curve too short | shows the `CurveDomainError` for the last adjusted payment | 2 min |
| Dirty price drops overnight | `explain` across the coupon date: dirty drops by the coupon; clean is continuous *for aligned boundaries and fixed market* | 3 min |
| 10× scale | the measured bottleneck → caching compiled contracts, process partitioning by group | talk |
| Is β causal? | endogenous MC table: biased β, overconfident CI | talk |

Prepare by hand on paper: G3 (72/91), G3b (23/186), G10 vs G10b, and the clean-price bridge derivation
`d ln P_c/dy = (dP_d/dy)/P_c = −D_yield·P_d/P_c`.
