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
- Fix: explicit input bounds (coupon >= 1e-8, redemption >= 1%, shift limits) and a recomputed bound; see FINAL_PLAN.md section 2.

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

## Fourth review (hardening review of commit `f2a3990`): source-level defects, each reproduced on that commit first

### E1. `verify` exited 0 when nothing had been verified
- Reproduced: an empty portfolio (and, by the same path, an all-invalid or all-matured one) printed a single `NOT_RUN` row and `python -m bondforge verify` returned 0, so an
  automated caller read it as success.
- Fix: an overall outcome `PASS | FAIL | INCOMPLETE`; a green result needs every mandatory check to have run (`verify.MANDATORY`). Exit 0 only on `PASS`. `--strict` and
  `--expect-rejected IDS` judge rows rejected before pricing; the demo states its expected rejections explicitly. `/api/verify` returns the same `outcome`.
- Regression: `tests/integration/test_hardening.py` (`test_c1_*`), and `api/test_endpoints.py::test_05`.

### E2. The YTM bracket skipped the advertised upper bound
- Reproduced: a one-year annual zero with a true yield of 9000 (or 10000) raised `SolverError`, because the doubling bracket jumped from 8192 to 16384 without testing `MAX_YIELD = 1e4`.
- Fix: the last bracket step is clamped to `MAX_YIELD`; a target needing a yield outside the supported domain raises the new `YieldOutOfDomainError` (a `SolverError` subclass), so `verify` can
  tell "unsupported" from "solver failed". The public helpers also now reject negative, non-finite or non-positive-time flows and invalid `m` instead of silently dropping flows.
- Regression: `test_c2_*`.

### E3. Unbounded exact-number parsing and lax schemas
- Reproduced: `parse_fraction("1e200000")` was accepted and built a 664,386-bit integer; `{"calendars": null}` raised `TypeError`, `{"calendars": ["X"]}` raised `AttributeError`,
  and an unknown top-level field was silently accepted although the docs said unknown fields are errors. JSON literals were also rounded through float64.
- Fix: numeric tokens are bounded (512 characters, 128 significant digits, |exponent| <= 256) before any `Fraction` is built; JSON numbers are read as exact `Decimal` lexemes; duplicate JSON
  keys, invalid UTF-8, oversized files and malformed lists/objects are typed `ValidationError`s; every document level rejects unknown fields. The limits are engineering limits, not financial standards.
- Regression: `test_c3_*`.

### E4. A bond could be priced on a different curve than the one it names
- Reproduced: `price_scalar(rb, other_curve)` on a bond with `curve_id = "C"` returned a price (1145.94 vs the correct one). Only the pipeline selected curves by id.
- Fix: `check_compatible` rejects a curve whose id differs from the bond's, unless `allow_curve_substitution=True` is passed explicitly. The packed-scalar benchmark baseline now reports
  per-row curve/currency failures like the batch engine instead of raising for the whole call.
- Regression: `test_c4_*`.

### E5. Required checks could turn into `NOT_RUN` on an unexpected engine failure
- Reproduced: with the batch engine raising, I15 and I17 reported `NOT_RUN`, so the run could exit 0. Also I01/I02 only tested adjacency and the final amount, I11 reused the audited scalar
  discount factor, and I12 hid every solver failure behind a count.
- Fix: any batch error while priced bonds exist is a `FAIL`; I01 checks endpoints, non-empty and strictly ordered periods; I02 checks principal placement and `redemption = notional x redemption%`;
  I11 takes its DF from the Decimal reference; I12 uses the Decimal dirty price as an independent target and separates `YieldOutOfDomainError` (counted) from other solver failures (FAIL).
- Regression: `test_c5_*`.

### E6. Found by my own boundary audit: the demand bridge overflowed
- Reproduced: `finite_shock_demand(-3.0, 1.0, 1e-300)` raised a bare `OverflowError`, and `(3.0, 1e-300, 1e300)` returned `inf` (which would have broken strict JSON).
- Fix: typed `NumericalError` for overflow and for any non-finite result; `price_from_yield` and `yield_risk` also raise `NumericalError` for unrepresentable prices.
- Regression: `tests/integration/test_numeric_boundaries.py`.

### Not a defect, recorded for honesty
- The same audit checked 11 extreme-but-supported contracts (100-year zeros at +/-100% rates, minimum and maximum notional, 1% redemption, accrued larger than half the dirty price): the 50-digit
  Decimal reference agreed with an 80- and 100-digit run to better than 1e-40 of `|dirty| + |accrued|`, so no precision change was needed.
- Disposable-copy mutation checks (not committed): removing settlement normalisation, including a cash flow paid on the settlement date, doubling the final principal, mis-ordering the
  `reduceat` offsets, and making I04 always pass were each caught by the existing suite.

## Review follow-up

- The workbench discarded the verification outcome and showed green whenever no check failed. It now uses the full report and handles incomplete and zero-check responses in both the screen and sidebar. Frontend regression tests cover the response contract, failing and incomplete outcomes, and typed request errors.
- The multipart upload form decoded file bytes before sending them, which could replace invalid UTF-8. The browser now forwards the original bytes and the API returns a typed validation error for duplicate JSON keys or invalid UTF-8.
- Ordinary oracle runs could still rewrite the evidence when selection happened to produce enough rows. Only `make oracle` publishes a staged matrix after checking the exact row counts and the test command's exit status.

- The API bounded upload bytes but could allocate scenario results proportional to every bond and requested shock. It now rejects portfolios and scenario grids above the documented limits, and rejects malformed session IDs with a typed validation error.

The browser smoke test uploaded a three-row portfolio with a rejected instrument, then used Batch with 14 December 2026 settlement and a +50 bp shock. `CORP-LONGSTUB` clean price was 99.02879086061569 per 100, explain agreed within 1e-10 per 100, and the scalar risk dirty amount agreed within 1e-7. Verify showed 0 bp and reported INCOMPLETE for the all-invalid preset. A typed evidence error stayed visible and the cold offline browser showed labelled bundled evidence.

The source review makes S1/F1/F2/Q1/O1/O2 optional. The measured cold path and remediation are documented. New amortization, back stubs, and street-yield modes require contract and parity work beyond the auction fixture. The synthetic demand design supports HC3 and does not supply a dependent market demand panel. The existing QuantLib matrix supplies the independent reference. The workbench changes address evidence and failure display without expanding the UI scope.

## Enhancement pass (parallel pricing, Z-spread, key-rate durations, 2SLS)

Assistant: Claude (Claude Code, model Claude Opus 5.5). Each item below was caught by a measurement or a test before it was committed.

### E7. Stage-wise multiprocessing made the pipeline slower, not faster
- Reproduced: the first design parallelised `compile_rows` and `resolve_rows` separately with a process pool. On 10,000 bonds the serial compile + resolve took 7.8 s and the 4-worker version took 27.0 s. Profiling showed why: pickling 10k compiled contracts took 4.7 s and unpickling 6.2 s (60 MB), because every exact `Fraction` round-trips through its string form. The parallel result also compared unequal to the serial one, because `RowFailure` holds exceptions, which compare by identity.
- Fix: `bondforge.parallel` splits the work end to end. Each worker receives raw typed specs for a contiguous slice, then compiles, resolves and prices locally, and returns only JSON-ready rows. Equality is asserted on the serialised output, not on exception objects.
- Evidence: `results/parallel_scaling.md` (50k bonds, 47.7 s → 13.7 s on 4 CPUs; re-measured on macOS arm64 at 10k bonds: 9.74 s → 3.06 s with 4 workers) with a byte-identity check before every timing; `tests/unit/test_parallel.py` places rejected rows in different slices.

### E8. API quotes were refused because the strict JSON reader returns `Decimal`
- Reproduced: `/api/analyze` with `{"quotes": {"ZC-2029": 81.5}}` returned 422, because the type check accepted only `int | float` and the API's strict decoder parses numbers as exact `Decimal`s.
- Fix: accept `Decimal`, and still refuse strings, booleans, and non-positive or non-finite values. Regression: `api/test_endpoints.py::test_06_*`.

### E9. The IV evidence text claimed something the numbers did not show
- Reproduced: the first `montecarlo_iv.md` text said the endogeneity test "should reject almost always" in the endogenous design. With a realistic, noisy instrument it rejected in 7% of fits at n=200 and 30% at n=1000, because only about 1% of the price variance is confounded. An earlier version used the generator's exact price driver as the instrument, which made the exogenous-design test degenerate (the first-stage residual was identically 0, so it never rejected).
- Fix: the instrument is now a noisy proxy drawn from a separate RNG stream, so no existing column changes. The text states the test's size (about 5%) and its limited power, and says that failing to reject is not evidence of exogeneity.

### E10. Refactor safety check
- `exog_design()` was extracted from the OLS fit so that OLS and 2SLS share one design. The 500-seed OLS Monte Carlo output is byte-identical before and after on the same machine. The committed `results/montecarlo.json` still differs from a fresh run on x86-64 in the 15th significant digit (BLAS/platform). It was kept as committed and not regenerated.

## End-phase review (2SLS hardening, evaluate-all, bootstrapping, limits)

Assistant: Claude (Claude Code, Sonnet 5.5). Numbering continues the list above and is independent of the review plan's item ids. Each item was caught by running the code, not by reading it.

### E11. A clustering experiment that could not show what it claimed
- Reproduced: the first test of "cluster-robust errors fix coverage under dependence" used a demand shock shared by every observation of a bond. The estimator has bond fixed effects, which absorb exactly that shock, so the printed coverage was 0.94 (HC1) against 0.96 (cluster): no difference, and the test only passed because its assertion was `hc < cluster`.
- Fix: the experiment now uses serial correlation *within* each bond (AR(1), rho = 0.9, persistent instrument and persistent demand shock). Coverage is 0.64 for HC1 and 0.98 for cluster-robust errors over 50 seeded replications, and the assertion requires a visible gap.
- Regression: `tests/unit/test_iv_experiments.py`.

### E12. A "mutation" that was not a corruption
- Reproduced: the first verifier mutation test reordered two cash flows of a resolved bond and expected the verifier to stop returning `PASS`. It returned `PASS`, and the test failed. Re-ordering the flows of a bond does not change a price (it is a sum), so the verifier was right and the test was wrong. A second attempt that swapped the *dates* of two flows with equal coupon amounts was a no-op for the same reason.
- Fix: the committed mutations are the ones that change the economics (a coupon amount, the principal, accrued interest, a dropped flow, the first and last amounts swapped, a shifted settlement date), each of which turns `PASS` into not-`PASS`. The reorder case is documented in `docs/VALIDATION_EVIDENCE.md` as correctly not flagged.
- Regression: `tests/property/test_metamorphic.py`.

### E13. A solver tolerance below machine precision
- Reproduced: the new curve bootstrap called `brentq(..., rtol=4e-16)`; SciPy refuses an `rtol` under `4 * eps` (`ValueError: rtol too small`), so every par-coupon bootstrap failed on its first run. The 20 tests written for the module failed 10 at once, which is how it was found.
- Fix: `rtol = 4 * 2.22e-16`. The comparison with QuantLib's piecewise log-linear curve (node discount factors to 1e-10, interpolated values too) passes.
- Regression: `tests/unit/test_bootstrap.py`.

### E14. Two word counts disagree, and the checker says which one it uses
- Reproduced: `scripts/check_submission.py` first used a `\w+` token count and reported 826 words for `SUBMISSION.md`, while `wc -w` and a word processor report 771. Failing the report on the stricter count would have been a false alarm; hiding it would have been a silent choice.
- Fix: the rule is the whitespace count (`wc -w`, limit 800) and the `\w+` count is printed as a warning. The report itself was not edited.
- Regression: `tests/unit/test_check_submission.py`.

### E15. The Anderson-Rubin set guessed its tails from a grid (found in external review)
- Reproduced by reading the code against the maths: the set was searched on a fixed grid of +-60 standard errors. A region touching the grid edge was *assumed* to continue to infinity, and a grid with no accepted point was reported as an `empty` set. Neither follows from a finite search; AR(beta0) tends to the robust first-stage Wald statistic as beta0 goes to +-infinity, so the tails are decidable analytically.
- Fix: one instrument is solved exactly (a quadratic inequality, so the set is never empty because the 2SLS estimate has AR = 0). With several instruments the tails come from the first-stage statistic, the finite part is searched over the whole real line and a tail start beyond the grid is found by geometric expansion, and the result carries `exact: false`; "nothing found" is `none_found_on_grid`, not `empty`.
- Regression: `tests/unit/test_ar_set.py` (membership at +-1e9 and every finite endpoint checked against an independent dense computation).

### E16. A timeout did not stop the worker that caused it (found in external review)
- Reproduced: after `timeout_s` the run raised `ExecutionError`, but `shutdown(cancel_futures=True)` only drops queued work, so a worker mid-slice kept running and holding memory (the sleeping test workers lived for their full 60 s). No partial result was returned, but cleanup was not immediate.
- Fix: the worker processes are snapshotted before shutdown and terminated (SIGTERM, then SIGKILL). The first version failed with `AttributeError` because `shutdown()` clears the executor's process table, which is why the snapshot is taken first.
- Regression: `test_running_workers_are_terminated_not_left_to_finish` (it fails if the termination call is removed; checked).

### E17. `make evaluate-all` skipped the image freshness check that `make evaluate` had (found in external review)
- Reproduced by reading the Makefile: only `evaluate` compared the image's source revision with the tree, and only warned.
- Fix: one shared `check-image` step for both targets that builds a missing image and **refuses** a stale one (`ALLOW_STALE=1` overrides with a warning).
- Regression: a fake `docker` on `PATH` drives both targets through stale, override, matching and missing-image cases without a daemon.

### Probed and found sound (recorded for honesty)
- Date-domain audit: every date input (bond dates, valuation date, curve nodes, holidays, explicit settlement) at years 0001, 1899, 2201 and 9999 gives a typed `ValidationError`; 800 consecutive holidays give a typed per-row failure that leaves neighbouring rows and their order untouched; 90 combined-extreme cases (notional x coupon x redemption x rate x shift) stay finite and agree across engines. No code change was needed; the cases are now regression tests (`tests/integration/test_domain_audit.py`).

## Final release freeze (`submission-freeze` over `594601c`)

### E18. Unbounded Anderson–Rubin sets emitted `±inf` into JSON, crashing CLI and `evaluate-all`
- Reproduced: `fit_elasticity_iv` on a weak-instrument sample (`seed=8, instr_strength=0.02`) produced `((-inf, inf),)`, and `json.dumps(r.to_dict(), allow_nan=False)` raised `ValueError: Out of range float values are not JSON compliant: -inf`, contradicting the README invariant ("never `inf`").
- Fix: `IVResult.to_dict()` serializes `±math.inf` endpoints as JSON `null` (`None`) alongside `"unbounded"` (`"both"`/`"lower"`/`"upper"`), while keeping Python `r.ar_set` tuples untouched.
- Regression: `tests/unit/test_iv_hardening.py::test_weak_instrument_gives_unbounded_ar_set_and_is_flagged`.

### E19. Submission checker, untyped worker exceptions, and dirty-tree image tag gaps
- Reproduced: (1) `scripts/check_submission.py` only validated `Target Commit Hash` if a hex run matched, so `"TBD"` or empty strings passed; (2) a non-`BondforgeError` raised in a parallel worker surfaced as a raw exception rather than `ExecutionError`; (3) `Makefile` `REV` appended only `-dirty` for any uncommitted tree, so `check-image` could accept an image from an earlier dirty edit.
- Fix: `check_submission.py` now enforces a 40-hex SHA on the `Target Commit Hash` line and rejects `[FILL IN:` placeholders; `parallel.py` wraps non-`BondforgeError` worker exceptions in `ExecutionError`; `Makefile` `REV` appends a 12-hex SHA-256 of dirty changes (`-dirty-<hash>`).
- Regression: `tests/unit/test_check_submission.py` (`test_a_hash_field_without_any_hex_sha_fails`, `test_placeholders_fail`), `tests/unit/test_parallel_failures.py::test_an_untyped_error_inside_a_worker_becomes_an_execution_error`.
