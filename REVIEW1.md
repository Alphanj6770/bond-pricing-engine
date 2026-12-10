# REVIEW1: whole-project review and what is left to do

Reviewed 11 December 2026 against the working tree (HEAD `53c2628` plus uncommitted changes). The goal is the Yubi submission: correctness, engineering rigor, measured performance, and a defensible write-up by **Sunday 13 Dec, 17:00 IST** (date still to be confirmed with the coordinator).

**What is left:** fix the workbench's calculation context, verify the exact submission commit, and complete the candidate and repository handoff. The engine is already tested and the frontend builds. Start with the current findings below, then use the existing checklist for supporting cleanup.

## Current review and release order

| Order | Needed | Acceptance evidence |
|---|---|---|
| **1. Align the workbench views** | The price request sends the settlement override and shift. Risk sends only the shift. Explain, Verify and Elasticity use the session defaults. Portfolio metrics can therefore mix results from different settlements. | Use a common settlement and shift context wherever the screen claims to explain the active price. Include those inputs in API requests and query keys. If a view is deliberately an unshifted comparison, identify its settlement and shift in the view and keep it separate from active portfolio metrics. Test the same bond across price, risk and explain after changing both controls. |
| **2. Make the demo clearly live** | `App.tsx` can fall back to saved sample results when the API is unavailable. It also substitutes the bundled oracle matrix when the API supplies a short one. | Label saved sample results across the relevant views and prevent stale sample checks from looking like checks of a custom upload. Make missing or truncated live evidence visible. Rehearse upload → batch price → +50 bp reprice → explain → verify, including a rejected row, with the live API connected. |
| **3. Protect the evidence on disk** | A focused oracle test can overwrite the tracked comparison matrix. The UI fallback can obscure that loss. | Make writing the comparison matrix an explicit full-oracle action, preserve the committed matrix during targeted tests, and verify the expected comparison counts before freezing. |
| **4. Make the final checkout runnable** | The API and frontend directories are local and currently untracked. Backend CI covers the pushed engine, while the API tests and frontend build are separate commands. | Track the intended API/frontend source and the npm lockfile. Put `npm ci`, the API command, frontend command and ports in the README. Include the six API tests and the frontend build in the final verification commands, or wire them into CI. Keep `make run` as the documented one-command engine route. |
| **5. Finish the submission** | Name, institution/roll number and target SHA are pending. The remote is private. The draft is 772 words. | Fill the candidate fields, confirm designated reviewer access and the Sunday date with the coordinator, agree on the in-report SHA convention, and recount against 800 words. Record the exact final pushed SHA and verify it remotely. |

**Reproduced context mismatch.** An HTTP run on sample `CORP-LONGSTUB` returned clean price **99.0287908606 per 100** from `/api/price` with settlement **2026-12-14** and a **+50 bp** shift. `/api/explain` for the same session returned settlement **2026-12-11** and calculates from the base curve. The source also shows that the risk request omits settlement, and the verification and demand requests omit both controls. The prototype's no-override path remains useful, but the live defense should show consistent calculation settings.

**Remaining API and UI boundaries.** The upload form parses JSON numbers in the browser before sending them back as JSON. For high-precision prices and rates, document decimal strings in the form or upload raw files, and test that the supported exact-input representation round-trips from browser to engine. An HTTP test already covers invalid multipart input and typed errors. Before freezing, run one browser smoke test with custom input and one with the API unavailable. Colour and layout polish can follow these checks.

## Verification results

| Check | Result |
|---|---|
| `make check` | **197 tests passed**, including the QuantLib tests. Ruff and mypy passed for the engine check target. |
| `.venv/bin/python -m pytest -q api/test_endpoints.py` | **6 passed**, using a localhost HTTP test server. |
| `npm run build` in `frontend/` | TypeScript and Vite build passed. Vite reported a 1.23 MB minified JS bundle, a polish item. |
| Targeted API probe | Batch price, explain and elasticity responded. The price/explain context mismatch above was reproduced. |
| Remote and CI | `origin/main` and local `HEAD` both point to `53c2628`. [The push CI run for that commit passed](https://github.com/Alphanj6770/bond-pricing-engine/actions/runs/48639663322). The local UI/API and engine edits require final-commit checks. |
| Final Docker and browser | The Docker daemon was unavailable in this review. A live browser smoke test of the current UI remains pending. |

The core engine is in good shape. The highest remaining correctness risk is presenting engine outputs from different inputs as one result. The performance and elasticity evidence are already present.

## 2. Blockers for submission (do these first)

| # | Item | Why it matters | Action |
|---|---|---|---|
| B1 | **`SUBMISSION.md` is incomplete:** candidate name, institution and roll number, and the target commit hash are still `[FILL IN]`. The URL is filled but the repo is **private**. | Missing mandatory header fields; reviewers cannot open a private repo. | Fill the fields. Make the repo public, or add the reviewer handles Yubi names. Recount words after filling (currently 772 of 800). |
| B2 | **Nothing from the last two sessions is committed:** `api/`, `frontend/`, `FRONTEND2.md`, the engine edits (`elasticity.py`, `demo.py`), updated README/SUBMISSION, and associated regression tests. The only commits are `b22487c` and `53c2628`. | The frozen SHA must contain what you want evaluated. | Fix D1 and D3 below, then commit in one or two commits. |
| B3 | **No frozen-commit procedure yet.** A commit cannot contain its own hash. | The report needs a SHA, and the benchmark file records `git no commit`. | Decide the convention with the coordinator (implementation SHA in the report, final docs SHA submitted separately), then re-run `make benchmark` once on the final code so `results/benchmark.json` carries a real SHA. |
| B4 | **The pushed baseline passed CI.** The current local changes still need CI and a final Docker run. | A failing container is an automatic fail under the assignment. | After pushing, check the GitHub Actions run. Re-run a clean `make run` and `docker run ... pytest` on the final commit and record the time and architecture (arm64 only so far). |
| B5 | **Cutoff date unconfirmed.** The PDF says "Sunday 5:00 PM IST" with no date. | Disqualification risk. | Confirm 13 Dec with the coordinator. |

## 3. Defects found in this review

| # | Severity | Finding | Fix |
|---|---|---|---|
| D1 | **High** | **A test overwrites a tracked evidence file.** `tests/oracle/test_quantlib_parity.py` writes `results/oracle_matrix.csv` in a module fixture at teardown. Running a single oracle test (for example the G3b test) rewrites it with 2 lines; the working tree had exactly that (288 lines deleted in `git diff`) until I re-ran the full suite. It also writes CRLF line endings. | Write only when the whole module ran (or always write to `results/` only from `make oracle`, never from `pytest`), and use `lineterminator="\n"`. Add a test that the matrix has at least 280 rows when produced. Restore the file before committing. |
| D2 | **Medium** | **`api/` is outside the engineering gates.** Its tests are not collected (`testpaths = ["tests"]`), not in `make check`, CI or the Docker image; `api/` and `frontend/` appear in no Makefile target, README section or the SUBMISSION text. | Add `api` to `testpaths` (or a `make test-api`), a `make serve` and `make web` pair, and a short README section. Decide whether the workbench is part of the submission (then mention it in SUBMISSION section 3, which currently describes the engine CLI) or an optional extra (then say so). |
| D3 | **Medium** | **Documentation is out of step with the code.** README says "196 tests" in one place and "197 in the local suite" in another; SUBMISSION says 197. The tools list in `AI_AUDIT.md` names only Claude models, while `SUBMISSION.md` section 8 now says "Claude Code and Codex". `README.md` and `REASONS.md` link to `FINAL_PLAN.md`, which is git-ignored and therefore a dead link in the public repo. | Generate the test count from `pytest --collect-only` once and use it everywhere. Make the AI tool list identical in both files and state what each tool did. Either remove the `FINAL_PLAN.md` references or commit the plan. |
| D4 | **Optional** | **Property-test examples can vary by run.** The assignment and the project pitch stress determinism, but the Hypothesis tests draw fresh random examples on every run (no `derandomize` or fixed seed). Record the Hypothesis replay information if an example fails. Deterministic generation is optional and independent of engine determinism. | Use `settings(derandomize=True)` if a fixed CI sample is preferred. Keep a larger randomized run for exploration if useful. |
| D4b | **Low** | **Stale session returns 422.** An unknown or evicted `session` gives `ValidationError`, HTTP 422. With a cap of 8 sessions the frontend will hit this after eviction. | Return 404 (or 410) with a distinct `error_type` so the UI can say "session expired, reload". Check the frontend handles it. |
| D5 | **Low** | **API CORS is `Access-Control-Allow-Origin: *`** with no authentication, on a server that accepts uploads. It binds to 127.0.0.1 by default, which is fine, but `BONDFORGE_API_HOST` can expose it. | Restrict origin to `http://localhost:5173` by default; document that there is no auth and the API must stay on localhost. |
| D6 | **Low** | **The frontend has no tests.** No `*.test.*` files exist. | Add a minimum: unit tests for `lib/format.ts` (Decimal strings, fractions, null handling) and one render test that a failed row shows its error rather than a number. Skip broad coverage. |
| D7 | **Low** | **Frontend dependencies use caret ranges** in `package.json`. A `package-lock.json` exists, so installs are reproducible only if `npm ci` is used. | Document `npm ci`, not `npm install`. |
| D8 | **Low** | **`/api/load` returns the full sampled curves (about 60 points per curve) in the load response.** Fine for the sample; wasteful for large snapshots. | Return curves from `/api/curve` only (it already exists), keep `load` to counts and failures. |

## 4. Gaps in the evidence and the write-up

* **Benchmarks:** `results/benchmark.*` were produced before the final code and record `git no commit`. The timed path did not change, but re-run once on the frozen commit so the SHA is real (see B3). Keep the unflattering results visible: 9-shock single pass gives 1.00× at 100k; deduplication is slower at 1k bonds; the scalar baseline has n=3 at 100k (no p95); the 1M-bond memory figure is an extrapolation.
* **Oracle claim wording:** use "288 of 288 comparable checks match, plus one documented ICMA clamped-stub difference". Do not say "289 matched".
* **Architecture support:** only linux/arm64 (Docker via Colima) and macOS arm64 were built and run. State that, and do not imply amd64 works until CI has passed.
* **SUBMISSION section 3 (UI)** should match reality after D2 is decided.
* **AI audit:** it records real defects only, which is what the assignment asks for. Add any defect found while building the API/frontend (none are logged yet) and keep the SUBMISSION summary traceable to `AI_AUDIT.md` entries and their regression tests.

## 5. Known limitations (state them, do not hide them)

These are intentional scope limits already documented in the README; make sure the defense can explain each in one sentence.

* Fixed-rate bullets and zero-coupon only; no ex-coupon, floating, callable, amortizing; front stubs only.
* Settlement inside a payment/accrual gap is rejected (entitlement is jurisdiction-specific).
* YTM is `ACT365F_PERIODIC`, not the street ICMA yield.
* QuantLib re-anchors ICMA stub reference periods at the first coupon date; this engine anchors at maturity. They differ only when the first coupon was clamped to a short month (the documented G3b difference).
* HC3 assumes independent errors; no cluster-robust or IV estimation. Elasticity from observational data is an association unless prices are exogenous.
* Single process; contract compilation (exact rationals in Python) is 72% of cold time at 100k bonds and peak memory is about 4 GB. This is the 10× bottleneck and the main trade-off against auditability.
* All data are synthetic.

## 6. Defense preparation (20 marks, still to do by hand)

* Trace `CORP-LONGSTUB` on paper (`72/91`, accrued `62,422.39`) and compare with `explain`.
* Practise the live drills: add a holiday, change a stub, `--shift-bp 50`, settle T+2, shorten the curve (typed `CurveDomainError`), show a rank-deficient elasticity fit failing safely, show a negative clean price reported as unavailable instead of a number.
* Be able to explain: why discount from settlement; why one maturity-anchored grid; why Decimal is a reference but not a proof of schedule correctness; why `np.interp` needs a domain check and `reduceat` needs non-empty segments; why OLS cannot prove causality (the endogenous Monte Carlo row).
* Know the numbers: W3 16.8 ms warm vs 1.74 s scalar (103×, n=30 and n=3), 8.5e-14 max error per 100, 35.6 s cold, 4.0 GB, Monte Carlo coverage 0.95 to 0.97 exogenous and 0.70 endogenous at n=1000.

## 7. Suggested order

1. Fix the calculation context and oracle writer first. Confirm the matrix is complete, then align counts, AI attribution and docs links.
2. D2: Makefile targets and a README section for `api/` and `frontend/`; add `api` tests to the gate; decide the SUBMISSION UI wording.
3. Fill `SUBMISSION.md`; recount words; make the repo accessible (B1).
4. Commit; push; check CI; clean-clone `make run` and the container tests; re-run `make benchmark` on that commit (B2 to B4).
5. Confirm the cutoff date and SHA convention with the coordinator (B3, B5); freeze at 14:00 IST Sunday; submit by 16:00.
6. D4b to D8 only if time remains.
