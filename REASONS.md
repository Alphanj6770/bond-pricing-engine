# Decisions on the design review

This file records what happened to each recommendation from the earlier design review (`PLAN2.md` vs the local design spec, local planning drafts excluded from the public git checkout):
- whether its claimed errors were reproduced,
- which recommendations were adopted,
- and, **for each idea that was discarded or modified, the reason.**

## 1. Were the claimed errors in PLAN.md real?

Each one was reproduced with standalone Python arithmetic on 10 Dec 2026. These are checks of the specification only, not of any engine code.

| Finding | Claim | Reproduced result | Verdict |
|---|---|---|---|
| R1 | ICMA refs regenerated from the clamped `first_coupon_date` give a wrong stub factor | maturity 2027-05-30, monthly, eom=false: maturity grid gives refs 2026-12-30 / 2027-01-30, factor **23/186**. Re-anchoring at 2027-02-28 gives 2026-12-28 / 2027-01-28, factor **11/93** | **Real bug in my pseudocode** (§7.3 of PLAN.md). It also omitted the `eom` argument, and the `first_coupon − 2*tenor` bound wasn't executable. |
| R2 | G10 "c = y gives clean 100" is false under `ACT365F_PERIODIC` | semiannual 2027-01-01 → 2028-01-01: `4/1.04^(2·181/365) + 104/1.04²` = **100.00124005380822** | **Real error.** The first coupon time is 181/365, not 1/2. Annual 2025 → 2027 gives exactly 100 (τ = 1, 2). |
| R3 | Curve-shock Taylor estimates need curve duration, not YTM duration | follows from the definitions: a parallel shift in continuous zero rates is not a change in the periodic YTM | **Real inconsistency.** PLAN.md said "duration+convexity" without saying which. |
| R4 | The demand bridge had no defined price basis | numerical derivative of `β·ln(P_d − AI)` = 3.710384129718, formula `−β·D·P_d/P_c` = 3.710384129492 | **Real gap.** The plain `−β·D` holds only for dirty-price elasticity. |
| R5 | Decimal amounts could be rounded before the reference engine | PLAN.md stored `flows: (date, Decimal)` with no stated context, and the default Decimal precision is 28 digits | **Real risk.** |
| R6 | Lifetimes and calendar ownership underspecified | calendars lived inside `market.json` while contracts are compiled against calendars | **Real.** A new snapshot could silently change payment dates. |
| R7 | Memory: 7 × 36M flows ≈ 2.016 GB | 7 × 100,000 × 360 × 8 B = 2.016e9 | **Correct.** Chunking by bond count alone is insufficient. |
| R8 | HC3 assumptions, FE definition, zero-SE handling missing | inspection | **Real omissions.** |
| R9 | Two conflicting parity tolerances (1e-9 absolute vs abs+rel) | inspection of PLAN.md §12 vs v1 §8.3 | **Real inconsistency.** |
| R10 | Saturday PM overloaded; "25 bonds, 21 accepted + 4 invalid" ambiguous | inspection | **Real.** 25 + 4 vs 21 + 4 was ambiguous. |

R1 and R2 are genuine AI-generated errors. Both are seeded into `AI_AUDIT.md` (see design spec §12).

## 2. Adopted as written

- **R1:** single maturity anchor with grid indices; long-stub bound `grid[k+2] ≤ start < grid[k]`; refs ordered, non-overlapping, exactly-once coverage; G3b–G3e fixtures.
- **R2:** par fixture moved to annual exact-τ dates, semiannual non-par counterexample added, and the "clean price is continuous" claim qualified.
- **R3:** separate yield and curve derivatives; ±1 bp in the scenario matrix (9 points); key-rate shocks defined as zero-rate bumps.
- **R5** in substance: see §3.4 for the simplification.
- **R6:** compile_contract / resolve_settlement / compile_portfolio / compile_market boundaries; sibling imports; tuples and defensive copies; a mutation test.
- **R7:** `CompiledGroup` shapes, unique/inverse at compile time, empty-portfolio path, chunk budget in cells (K × M), isolated-process RSS, same compilation boundary for scalar and batch.
- **R8:**
  - intercept + (B−1) dummies
  - Frisch–Waugh variation check
  - time-invariant controls raise an error
  - dense-design cap
  - `df = n − rank`
  - zero-SE null t-stat with reason
  - independence assumption stated
  - MC failure rates
  - 2SLS kept out
- **R9:**
  - combined abs/rel tolerance, all thresholds in one `tolerances.py`
  - finiteness checks after exp and sum
  - coverage to the last *adjusted* payment
  - anchor DF = 1
  - bounded loops
  - clean→dirty target conversion and solver residual check
  - oracle statuses, with MISMATCH failing
  - runtime `verify` reports PASS/FAIL/NOT_RUN and returns a non-zero exit on FAIL
- **R10:**
  - full pricing + elasticity demo before batch and optional analytics
  - packaging: `__init__`, `__main__`, build backend, explicit local-package install
  - architecture claims limited to architectures actually built
  - 25 rows = 21 valid + 4 expected-invalid
  - `--spread-bp` actually implemented
  - explicit input paths for `explain`/`verify`
  - deadline date flagged as an assumption

## 3. Discarded or modified PLAN2 ideas, and why

### 3.1 R4: supporting both `CLEAN_PER_100` and `DIRTY_PER_100` demand data → **only clean**
PLAN2 proposed a `price_basis` metadata field with two allowed values. **Discarded in favour of a single basis.**
- Secondary-market bond quotes are clean prices, and so is what an investor sees on a platform screen, so clean is the natural input.
- Two bases mean two bridge formulas, two test sets and a validation rule against mixing them in one fit. That is more to defend for no extra marks.
- The column is named `clean_price_per_100`, so the ambiguity PLAN2 identified cannot occur. A file with a `price_per_100` or dirty column is rejected explicitly.
- Adding dirty later is a local change: the bridge factor `P_d/P_c` becomes 1.

### 3.2 R6: content fingerprints / canonical-value comparison for reuse → **fingerprints optional; explicit compatibility checks instead**
PLAN2 suggested storing fingerprints so that changed inputs are never served from stale state. **Fingerprints are not built.
The reuse hazard is handled by explicit checks.**
- *Correction (second review):* an earlier version of this section said "there is no cache, so stale reuse cannot happen." **That was too strong.**
  A caller can still pass a portfolio resolved for yesterday's settlement together with today's market.
- So the caller is responsible for rebuilding objects, and the engine checks compatibility at price time. A `CompiledPortfolio` records
  `settlement_mode`, `resolved_for_valuation_date`, and each group's settlement, currency and last payment.
  `price_*` then raises `SettlementError` / `CurveDomainError` on:
  - a valuation-date mismatch (AUTO mode)
  - settlement before valuation (EXPLICIT mode)
  - a missing or short curve, or a currency mismatch

  The full table is in design spec §4.1, and the tests are under I19.
- Keeping calendars in `calendars.json` removes the snapshot/calendar hazard but not the other reuse hazards. `compile_portfolio` also rejects
  contracts compiled against different `Calendar` values under the same id.
- Fingerprints become necessary only if a cross-request cache is added. These checks cover the explicit-object API without them.

### 3.3 R7: aggregating coincident payment dates → **not done**
PLAN2 allowed coincident payments to be aggregated for pricing while keeping audit records.
**Discarded.**
- `unique`/`inverse` already discounts each distinct date once, so aggregation would save only a few multiplications.
- It would add a second index mapping between pricing rows and audit rows, which is extra state to keep consistent.
- One packed row per contractual flow keeps `explain` and the batch arrays aligned one-to-one.

### 3.4 R5: rebuild Decimal ingredients "at requested precision" from decimal strings → **simplified to exact `Fraction` everywhere upstream**
PLAN2 suggested keeping Decimal-string notional/rate plus Fraction factors and rebuilding coupons inside the reference context.
**Modified.**
- Decimal strings are parsed directly into `Fraction`. That parse is exact: `Fraction("0.08") == 2/25`.
- Coupons, redemption and accrued are then stored as exact Fractions in the contract.
- Decimal is used only in `reference.py`, for the transcendental curve operations (ln/exp), under an explicit local context.

This satisfies PLAN2's requirement, which is that no rounding happens before the reference and changing the ambient context changes nothing. It also removes a category of bugs: there is no "which Decimal context was this built in" question, because no Decimal exists upstream. The 80-digit check starts from the same Fractions.

### 3.5 R8: cluster/block-robust uncertainty → **disclosed, not implemented**
PLAN2 offered two options: implement a cluster/block method, or state that HC3 assumes independent errors. **We take the
disclosure option.**
- The synthetic DGPs are independent by construction, so HC3 is valid for the experiments we actually run.
- A cluster-robust estimator needs enough clusters (bonds) to be reliable. Validating that takes another MC study, and there isn't time for one.
- The output field `identification_assumption` and the README both state the limitation.

### 3.6 R9: unit-hint *warning* instead of rejecting `coupon_rate ≥ 1` → **keep rejection, documented as a scope bound**
PLAN2 preferred a warning, or else documenting the cap consistently as unsupported scope. **We take the second option.**
- The engine is fail-closed. With only a warning, `coupon_rate = 8` would make every **coupon** cash flow 100× too large. The redemption
  would be unchanged, so the price would be grossly wrong but not exactly 100× wrong. In batch output, warnings are easy to miss.
- Fixed coupons of 100% p.a. or more are outside any fixed-rate market this engine targets, so rejecting them costs no real coverage.
- The bound sits in the documented **input domain** table (design spec §2) next to the other float64 representability limits. The error message carries the unit hint.

### 3.7 R9: reordering per-100 normalisation to avoid intermediate overflow → **replaced by input bounds**
**Discarded, but the justification has been rewritten.**
- *Correction (second review):* the earlier claim that intermediates stay "below ~1e22" was **wrong**. It ignored the fact that settlement
  discounting uses the *ratio* D(d)/D(s). DF quotes in (1e-12, 1e3) allow that ratio to reach 1e15. Zero-rate quotes and `--spread-bp`
  have their own bounds, and the spread had no bound at all.
- *Third review:* the corrected argument was still incomplete.
  - Positive coupon rates and redemption percentages had no minimum, so they could underflow (a redemption of `1e-404` becomes float 0.0).
  - The upper bound ignored long-stub coupons (factor up to about 2.03, not 1).
  - It also ignored spread and scenario shocks applied together.
- Complete argument (design spec §2).
  - New minimums: coupon_rate = 0 or ≥ 1e-8; redemption ≥ 1%.
  - New runtime limit on the total applied shift: |spread + scenario + key-rate| ≤ 1.05.
  - Period factors are bounded in [1/372, 2.034] when positive; an exact zero from 30E/360 is a real zero flow.
  - Exponent L ≤ 308.05.
  - PV sum ≤ **8.8e152**.
  - Smallest positive PV term ≥ **4.4e-147**, above the smallest normal float64.

  Reordering the per-100 arithmetic is therefore still unnecessary.
- The runtime `NumericalError` checks after `exp`, sums and outputs are **kept**. They are defence in depth, and they are the only guard for code
  outside the pricing envelope, notably the yield solver. That solver now runs in log space, because the direct formula overflows near y → −m (§6).

### 3.8 R10: separately locking runtime and evaluation/test environments → **one lock, one image**
PLAN2 asked for the environments to be locked "deliberately" and noted that QuantLib must be in the evaluation image.
**Modified to a single lock.**
- The assignment's evaluators build one container and run our command. Two locks would mean two images or two install modes, and those can drift apart.
- One hashed lock that includes runtime, test, oracle and build-backend packages gives exactly one reproducible environment.
- The cost is a larger image, about 30–60 MB more for QuantLib and the test tools. That is acceptable for a challenge submission.

### 3.9 R3: a separate 7-scenario benchmark alongside the 9-scenario risk set → **one 9-scenario set**
PLAN2 allowed the old 7-shock benchmark to remain as a separate workload. **Dropped.** Benchmarking the same 9-point matrix that
produces DV01 and the scenario report measures the code path users actually run.

### 3.10 R1: list "an EOM-enabled case" generically → **made concrete**
Not a rejection, just made specific. *Correction (second review):* the first version said "same as G3", which inherited G3's 15 December
first coupon, and that date is not on a monthly 30th/31st grid. G3c now has complete inputs:
- monthly, ICMA, 8%, face 1000
- maturity 2027-04-30, accrual start 2027-01-15, first coupon 2027-02-28

With eom=true it is a LONG_STUB, factor **47/372** (coupon 940/93), with payments on 03-31. Its twin G3c′ (eom=false) gives **23/186**
(coupon 920/93), with payments on 03-30. Both were computed in a standalone script. The pair shows the EOM flag changing both payment dates and the stub factor.

## 4. Ideas from my own PLAN.md that are now dropped

| Idea | Why dropped |
|---|---|
| A8 2SLS demo | PLAN2 R8 is right that a synthetic instrument's validity is assumed by the DGP, so it proves little. It also costs about 1.5 h. The endogenous-OLS MC table already makes the identification point. |
| A9 India/SEBI preset | It can't be verified against the primary circular in the time available, and an unverified "Indian convention" claim is a defense liability. |
| "Real bond demand is usually very price-elastic" | An unsupported empirical claim (PLAN2 R4). The yield semi-elasticity is still reported, justified as a unit conversion rather than as a market fact. |
| β = −20 synthetic case | It existed only to support the claim above. β ∈ {−0.5, −1.5, −3.0} is enough. |
| `coupon_rate ≥ 1` described as "probably a percentage" | It is a scope bound with a hint, not a diagnosis (see §3.6). |
| "Multi-arch wheels (amd64 + arm64)" as a mitigation | We claim only the architectures we actually build (PLAN2 R10). |
| Z-spread and key-rate DV01 as P1 | Demoted to stretch goals after Gate 4. They are not required functionality. |

## 5. Net effect

The architecture is unchanged. The corrections are:
- two mathematical bug fixes (R1, R2)
- two definition fixes (R3, R4)
- tighter state and memory contracts (R5–R7)
- explicit statistical and numerical policies (R8, R9)
- a safer build order (R10)

The discards in §3 all reduce surface area: one price basis, no cache, no aggregation, one lock, one scenario set. That fits
the goal of a system that is as strong as possible while still being something you can defend live.

## 6. Second review (11 Dec 2026): all four points accepted

Each point was reproduced before any edit was made. The table lists what was checked and what changed.

| # | Point | Reproduced | Change |
|---|---|---|---|
| 1 | "No cache means no stale reuse" is too strong | Yes. Nothing stopped a portfolio resolved for settlement s₁ being priced with a market valued on a later date. | design spec §4.1: settlement provenance stored on `CompiledPortfolio`, price-time compatibility checks, caller responsibility stated, I19 tests. REASONS §3.2 rewritten. |
| 2 | The overflow justification was wrong | Yes. DF ratio up to 1e3/1e-12 = **1e15**; the old "1e22" bound fails (true worst case under the old wording ≈ 1.2e34); spread was unbounded. | design spec §2: node horizon ≤ 101 y and \|spread\| ≤ 10,000 bp added, corrected proof (≤ 5.2e150), runtime checks kept. REASONS §3.7 rewritten. |
| 3 | YTM bracket expanded only upward | Yes. A 1-year zero at continuous −1 gives 271.8281828 per 100 and YTM **−0.6321205588**, below the fixed −0.5. Also found: the direct formula raises `OverflowError` near y → −m. | design spec §5.7: log-space objective (logsumexp), lower bracket halves its distance to −m, upper bracket doubles up to 1e4, relative residual check, softmax-weighted duration/convexity. Fixture G-Y added. Prototype checked on three edge cases, none of which overflowed. |
| 4 | G3c inputs were inconsistent | Yes. A 15 Dec first coupon is not on a monthly grid ending 30 April. | G3c / G3c′ fully specified with hand-checked factors (47/372, 23/186). |
| W1 | "8 instead of 0.08 → price 100× wrong" | Yes. Only the coupons scale; the redemption doesn't. | REASONS §3.6 reworded. |
| W2 | "clean + accrued = dirty only at aligned boundaries" | Yes. I05 holds by definition everywhere in the supported domain; only I06 (reset at a boundary) needs aligned dates. | design spec §8.2 split into separate I05 and I06 statements. |

**Third review (11 Dec 2026): numerical proof incomplete, accepted.**
- Reproduced: `float(Fraction(1, 10**404)) == 0.0`. Long-stub factors reach 732/360 ≈ 2.034. Spread and scenario shocks were never bounded together.
- Fixed in design spec §2:
  - minimum coupon rate 1e-8 (or exactly 0)
  - redemption ≥ 1%
  - total-shift limit ≤ 1.05 checked at runtime
  - factor bounds [1/372, 2.034] when positive
  - a recomputed proof: L = 308.05, max ≈ 8.8e152, min positive term ≈ 4.4e-147
  - a runtime assertion that every positive exact amount converts to a float > 0
- These stay tracked as **validation items**. At implementation time each bound gets a boundary test (value just inside is accepted, just outside is rejected),
  plus one test pricing a bond at the extreme corner of the envelope. That test asserts that every result is finite and that `sign(float) == sign(exact)`.
  Strict positivity is required only where the exact value is positive. Genuine zeros must remain valid: zero coupons, zero accrued, and the
  zero price change under a 0 bp shock (fourth-review clarification).

Points 1–3 of the second review are further genuine AI errors (my plan text). Point 3 is the best AI_AUDIT candidate, because it comes with a concrete failing input,
a numerical diagnosis, and a regression fixture (G-Y). Scope did not grow: no new features, only checks, bounds and corrected arithmetic.
