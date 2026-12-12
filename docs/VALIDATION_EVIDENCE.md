# What validates what

Three kinds of evidence are kept apart on purpose. Passing one says nothing about the others.

| Category | What it shows | Where | What it does **not** show |
|---|---|---|---|
| 1. Exact mathematical fixtures | the engine reproduces a transparent calculation (day counts written down, discounting by `exp(-rt)`) | `tests/integration/test_hand_calculated_bonds.py` (a regular and an irregular long-first-coupon bond), `tests/golden/`, `tests/fixtures/unseen_zero` | any market price |
| 2. Independent implementation | the same term sheet, rebuilt by QuantLib from the **raw fields** (never from our cash flows), agrees on dates, amounts, accrued, clean/dirty and yield | `tests/oracle/` : the 289-row committed matrix (`results/oracle_matrix.csv`), a sampled 320-combination grid (`test_quantlib_grid.py`), 30U/360 and ACT/ACT AFB on a date sweep, bootstrapped curves vs QuantLib's piecewise log-linear curve | that both libraries follow the *market's* convention; the engine and QuantLib could share a misreading |
| 3. Market quote conversion | three RBI T-bill cut-off yields reprice to the published prices | `tests/integration/test_rbi_tbill_auction.py` | an independent price forecast: the discount factors come from the same auction's yields |

## Not covered (stated, not hidden)

* **No independent public coupon-bond case.** The plan asks for one dated government or corporate fixed-rate bond with a
  verified term sheet, holiday calendar, settlement rule and a published clean price, with the tolerance set before looking.
  That needs sourced market data that was not available to verify in this environment, and a fixture assembled from memory
  would be fabricated evidence, so none was added. Category 1 above is the hand-calculated substitute and is labelled as such.
* **Ex-coupon / record dates, amortizing, floating-rate, callable and inflation-linked instruments** remain typed rejections
  (`UnsupportedConventionError`). Each needs a market-specific policy or a model that was not validated here.
* **Day counts 30E/360 ISDA and ACT/365L** are not offered: both depend on contract context (termination date, coupon period)
  that the pure two-date day-count interface does not carry. 30U/360 and ACT/ACT AFB are offered and match QuantLib.
* **Alternative interpolation** (e.g. monotone convex) is not offered: the engine and its risk code assume log-linear discount
  factors, and QuantLib agreement was established for that scheme only.
* **Verifier mutation coverage** (`tests/property/test_metamorphic.py`): corrupting a coupon amount, the principal, accrued
  interest, dropping a flow, attaching amounts to the wrong dates, or moving the settlement date turns `PASS` into not-`PASS`.
  Re-ordering the flows of a bond is *not* a corruption (the price is a sum) and is correctly not flagged.
* In-sample bootstrap repricing checks the solver, not the curve against any market.
