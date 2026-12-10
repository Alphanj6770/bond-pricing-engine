# AI assistance audit

Every entry below is a defect that actually occurred and was reproduced; none are hypothetical.

## Tools used
- **Claude Code** (Anthropic CLI/IDE agent; Claude models) and **Codex**: specification drafting, core `bondforge` implementation, golden/property/oracle tests, and specification reviews (`PLAN2.md` / `CHECK1.md`).
- **Antigravity** (Google Deepmind IDE agent; Gemini models): thin `api/` HTTP wrapper, React + TypeScript + shadcn/ui workbench (`frontend/`), and full-stack review fixes (`REVIEW1.md`).
- Not used: any LLM or network call in the pricing path.

## Specification-phase errors (AI-written plan text, found by review and reproduced numerically)

### A1. ICMA stub re-anchored at a clamped date
- AI suggestion: derive ICMA reference periods by stepping back from `first_coupon_date`.
- Failure: monthly bond, maturity 2027-05-30, first coupon 2027-02-28 (clamped). Re-anchoring gives references on the 28th and factor `11/93`;
  the maturity-anchored grid gives references on the 30th and the correct `23/186`.
- Fix: one grid `add_months(maturity, -k*tenor, eom)`; reference dates are read off that grid by index.
- Regression: `tests/golden/test_schedule_golden.py::test_g3b_icma_anchor_is_the_maturity_grid_not_the_clamped_first_coupon`.

### A2. False par fixture
- AI suggestion: coupon = yield implies price 100 under the ACT/365F periodic-yield convention.
- Failure: semiannual bond from 2027-01-01 has first payment at 181/365 years, not 1/2; the price is `100.00124005380822`.
- Fix: par fixture moved to an annual bond with exact times 1 and 2; semiannual case kept as a non-par counterexample.
- Regression: `test_g10_par_bond_annual_exact_times`, `test_g10b_semiannual_is_not_exactly_par_under_act365f_periodic`.

### A3. YTM bracket only searched upward
- AI suggestion: `brentq` on a fixed lower bound of -0.5, expanding the upper bound only.
- Failure: a one-year zero on a -100% continuous rate costs 271.8281828 per 100 and has YTM -0.6321205588, below the bracket. Also, the direct
  formula `(1+y/m)^(-m*tau)` raises `OverflowError` near y -> -m.
- Fix (implemented in `analytics/yield_risk.py`): solve in log space and bracket towards -m as well as upwards.
- Regression: `test_gy_yield_below_minus_half_is_found`, `test_extreme_prices_do_not_overflow`.

### A4. Incomplete float64 overflow/underflow argument
- AI claim: intermediates stay below about 1e22. Wrong: settlement discounting uses a ratio D(d)/D(s) that DF quotes alone allow to reach 1e15.
  Positive coupon rates and redemption percentages had no minimum, so a redemption of `1e-404` converts to exactly 0.0.
- Fix: explicit input bounds (coupon >= 1e-8, redemption >= 1%, shift limits) and a recomputed bound; see the local design spec section 2.

## Implementation-phase errors (found by tests or the runtime verifier)

### B1. Ambient Decimal context leaked into a test and into `verify`
- AI-generated code: built an expected `Decimal` as `Decimal(n) / Decimal(d)` and checked `clean + accrued == dirty` in `verify.py`,
  both under Python's default 28-digit context.
- Observed: `test_g2_...` failed with a difference of `4.7e-26`, and `python -m bondforge demo` reported `FAIL I05` with residuals near `1e-22`
  on every bond. The engine was correct; the checks were rounding at 28 digits.
- Diagnosis: the reference engine runs in an explicit 50-digit context, but the surrounding checks did not.
- Fix: public `decimal_context(prec)`; tests and `verify` compute inside an explicit context and compare with a tolerance.
- Regression: `test_reference_ignores_ambient_decimal_context_and_is_stable_at_80_digits`; the I05 check in `verify`.

### B2. 100-year term limit not enforced at validation time
- Observed: `parse_bond` accepted a 104-year bond; the limit was only checked deep inside schedule compilation.
- Fix: `validate_spec` enforces the term. Regression: `test_malformed_values_rejected[maturity 2130-01-02]`.

### B3. Missing input file crashed the CLI with a traceback
- Observed: `FileNotFoundError` from `pathlib` escaped `main`. Fix: `load_json` wraps `OSError` in `ValidationError`; exit code 2.
- Regression: `test_price_cli_strict_and_exit_codes`.

### B4. Vacuous tests written by the AI
- `assert ... or True`, and `m.log_df(s) - m.log_df(s) == 0.0` (always true), and a weak `or` condition on the CI check in the elasticity test.
- Found on review; replaced with assertions that can fail (`test_settlement_normalised_df_is_the_ratio_of_valuation_dfs`, a fixed-seed coverage check).

### B5. Curve horizon vs leap days (test)
- A test used a node at +101 calendar years, which is 101.25 ACT/365F years and correctly rejected by the 101-year curve bound.
  The curve code was right; the test fixture was wrong. The fixture now uses a node at 36,800 days.

### B6. Property tests that were mostly vacuous
- AI-generated Hypothesis strategy drew accrual start dates from 2015-2060, so most contracts were not live at the valuation date.
- Observed with `--hypothesis-show-statistics`: `test_price_invariants_on_random_contracts` gave up on 80.6% of examples (`assume()` rejected them),
  so the invariants were barely exercised even though the test "passed".
- Fix: a `live_specs` strategy (start before, maturity after the valuation date) for the pricing invariants; `event()` markers keep the
  priced-versus-rejected split visible. Now 99.3% of examples reach the assertions.

### B7. Elasticity Monte Carlo: redundant cells and an unrealistic endogenous design
- Observed in the first 40-seed probe: bias and RMSE were identical for true beta of -0.5, -1.5 and -3.0, and the endogenous design gave bias of about +5
  (a sign-flipped, upward-sloping "demand curve").
- Diagnosis: for fixed noise, OLS in a log-linear model is shift-equivariant in beta (so three betas are one experiment, now proved by a test), and the
  default confounding strength (gamma = 3, sigma_u = 0.3) was far outside any plausible range.
- Fix: one true beta in the Monte Carlo; gamma = 1, sigma_u = 0.1 (bias about +0.34). The single-seed endogenous unit test, which became brittle, was
  replaced by multi-seed property tests (mean bias > 0.2 and coverage < 0.85).

### B8. Oracle fixture mislabelled as a documented skip
- The QuantLib test treated any `SettlementError` as the by-design entitlement gap. `X-ISDA-LEAP` was being skipped because its accrual start was after
  settlement, a different error, so a leap-year ISDA case silently went untested.
- Fix: the fixture's dates were corrected, and the test now asserts that only a "gap" error may be recorded as `ENTITLEMENT_GAP_REJECTED_BY_DESIGN`.

### B9. Variable shadowing in `verify.py`
- New I15/I17 code reused names (`a`, `b`, `big`) already bound to different types earlier in the same function. Runtime behaviour was unaffected, but mypy
  reported four type errors; renamed. (Type checking is part of `make check`.)

## Second review (CHECK1): defects found in the delivered build

### C1. `verify` discarded the errors it was meant to surface
- AI-written code caught `BondforgeError` around pricing and `continue`d, so a bond with a missing curve produced `I14 PASS` over zero rows.
- Fix: a `PRICE` check fails and lists the typed errors; every check reports how many bonds it covered; checks with nothing to test are `NOT_RUN`.
- Regression: `test_verify_fails_loudly_when_a_resolved_bond_cannot_be_priced`, `test_verify_with_nothing_priceable_is_not_a_pass`, `test_verify_cli_exit_code_reflects_unpriceable_rows`.

### C2. Two `verify` checks could not fail or broke at a boundary
- I04 computed `log_df(s) - log_df(s) != 0` (a tautology). I07 multiplied the notional by 3 even at the 1e15 upper bound, leaving the supported domain.
- Fix: I04 now compares the float discount factors with the Decimal reference built from the exact quotes and checks the carry identity; I07 picks x3 or x1/3,
  whichever stays inside the bounds. Regression: `test_verify_i04_is_a_real_check_and_would_catch_a_wrong_curve_discount` (monkeypatched corrupt curve makes it FAIL),
  `test_verify_notional_linearity_uses_a_scale_valid_at_each_boundary`.

### C3. The batch engine was not reachable from the advertised `price` command
- Only the benchmark could select it. Fix: `price --engine batch` (input order, per-row errors, shifts, `--strict`); regression `test_price_cli_batch_engine_matches_scalar_on_mixed_rows`.

### C4. Discount-factor anchor validated after float rounding
- A DF of 1.000000000000000000001 rounds to 1.0 and passed. Fix: compare the input rational. Regression: `test_discount_factor_anchor_is_checked_exactly_not_after_float_rounding`.

### C5. One unusable bond aborted the whole demand report
- A non-positive model clean price (valid dirty price, accrued larger than dirty) raised inside `elasticity_report`; the yield branch swallowed errors silently.
- Fix: per-bond `bridge_unavailable` entries with reasons; fitted model, quote scenarios and other bonds survive. Regression: `test_negative_clean_price_does_not_discard_the_fitted_report`.

### C6. Specification claimed unconditional sign equality on clean price
- Floating-point cancellation makes that false for tiny positive clean prices; the spec now uses the per-100 tolerance there and keeps exact checks only for structural zeros
  and strict positivity only for amounts, PVs and dirty prices.

## Third review (`REVIEW1`): API wrapper and frontend defects

### D1. Single oracle test overwrote `results/oracle_matrix.csv`
- AI-written module fixture unconditionally overwrote `results/oracle_matrix.csv` on teardown with CRLF line endings; running a single `-k` test reduced the 290-line tracked matrix to 2 lines.
- Fix: persist the matrix only on full-module runs (`len(MATRIX) >= 280`) with `lineterminator="\n"`.

### D2. Calculation context mismatch between Price and Explain/Risk/Elasticity
- Reproduced: `/api/price` used `settlement_date=2026-12-14` and `+50 bp` shift while `/api/explain` used the session's default settlement (`2026-12-11`) and `0 bp`, and `/api/risk` omitted `settlement_date`.
- Fix: shared `(settlement_date, shift_bp)` context across `price`, `explain`, `risk`, `verify`, and `elasticity`, verified by `test_04_explain_curve_risk_verify_elasticity_and_context_alignment`.

### D3. Sample-data identifiers hardcoded in UI logic
- Portfolio analytics filtered out `"BIG-NOTIONAL"` and hardcoded `"Hand-trace CORP-LONGSTUB"`.
- Fix: generic `firstStubBond` detection from `cashflows`, rank DV01 as returned, and group scatter series dynamically by `curve_id`.

### D4. Expired session returned HTTP 422 instead of 404
- An unknown or evicted session ID raised `ValidationError` (422). Fix: return HTTP `404` with `error_type: "SessionNotFoundError"`.
