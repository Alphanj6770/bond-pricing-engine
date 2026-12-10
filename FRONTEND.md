# Running bondforge locally, and a plan for a frontend

bondforge today is a CLI plus a Python library. There is **no web server and no API in this repository**. This file covers (1) how to run it, (2) what a frontend should show, and (3) the thin API the frontend needs, which does not exist yet and which you would build separately.

## 1. Run it locally

Prerequisites: Python 3.12 and [uv](https://docs.astral.sh/uv/) (`brew install uv`). Docker is optional.

```bash
git clone https://github.com/Alphanj6770/bond-pricing-engine.git
cd bond-pricing-engine

make venv          # .venv from the hash-checked requirements.lock
make run-local     # end-to-end demo in about 5 s, writes results/
make test          # tests (oracle excluded);  make check = ruff + mypy + all tests
```

With Docker instead: `make run` (builds the pinned image, runs the demo; about 35 s cold).

Individual commands (use `.venv/bin/python` if the venv is not activated):

```bash
S=sample_data
python -m bondforge price --bonds $S/bonds.json --calendars $S/calendars.json --market $S/market.json \
    --output results/prices.json --csv results/prices.csv --engine batch --shift-bp 25 --audit-cashflows
python -m bondforge explain --bond-id CORP-LONGSTUB --bonds $S/bonds.json --calendars $S/calendars.json --market $S/market.json
python -m bondforge verify  --bonds $S/bonds.json --calendars $S/calendars.json --market $S/market.json
python -m bondforge elasticity --input $S/demand.csv --controls market_rate,liquidity_score \
    --bonds $S/bonds.json --calendars $S/calendars.json --market $S/market.json
python -m bondforge benchmark --workloads W1,W2   # or W3 for 100k bonds (about 1 min total for all three)
python -m bondforge montecarlo --seeds 500
```

Exit codes: `0` ok; `1` partial failure under `--strict`, or a failed `verify` check; `2` structural error.

Where to look: `results/prices.json` (per-bond results), `results/cashflows.csv`, `results/risk.csv`, `results/scenarios.csv`, `results/verify.json`, `results/elasticity.json`, `results/explain_*.txt`, `results/report.md`.

## 2. What the frontend is for

A risk analyst, or a reviewer in the live defense, should be able to: upload a portfolio and a market snapshot; see every bond priced or explained as rejected; open one bond and trace its price by hand; shock the curve; run the self-checks; and see the demand-elasticity result with its caveats. It is an inspection tool, not a trading system. Keep the "synthetic data / association not causation" labels visible, because they are part of the project's correctness story.

### Screens

| # | Screen | Content | Backed by |
|---|---|---|---|
| 1 | **Inputs** | Drag-drop `bonds.json`, `calendars.json`, `market.json` (and `demand.csv`); "Load sample data" button. Show parse errors with row and field. | `/api/load` |
| 2 | **Portfolio table** | One row per input bond in input order: id, status chip (OK / MATURED / ERROR), settlement date, clean and dirty per 100, accrued, YTM, curve DV01. Filter by status; error rows show `error_type` and `message`. Engine toggle (scalar / batch / reference) and a shift-bp control. | `/api/price` |
| 3 | **Bond detail ("explain")** | Term-sheet summary; schedule table (kind, accrual start/end, payment date, exact factor such as `72/91`, coupon, paid/live); ICMA reference periods; accrued derivation; DF and PV table; dirty, clean, per-100 and the Decimal-reference difference. This is the hand-trace. | `/api/explain` |
| 4 | **Curve and scenarios** | Plot log-linear discount factors or zero rates against time from the snapshot nodes (mark the nodes). Scenario table for -200 ... +200 bp with actual vs duration/convexity (Taylor) estimate. Slider for a parallel shift that reprices live. | `/api/price`, `/api/risk` |
| 5 | **Verification** | The `verify` checks as a list: PASS / FAIL / NOT_RUN, with the detail text and count of bonds covered. Failures are red and block a green banner. Link to the QuantLib oracle matrix. | `/api/verify`, `results/oracle_matrix.csv` |
| 6 | **Demand elasticity** | Beta, HC3 standard error, 95% CI, n, df, R2, exclusions by reason. Persistent warning banner with `identification_assumption`. Scenario table (quote -2%...+2%) with extrapolation warnings. Rate bridge: demand change per +1 bp, per bond; bonds under `bridge_unavailable` listed with reasons. | `/api/elasticity` |
| 7 | **Evidence** | Benchmark table (W1-W3), parity-error stats, Monte Carlo calibration table. Read-only render of `results/benchmark.json` and `montecarlo.json`. | static files |

### UX rules that matter for correctness

* Never show a number the engine did not return. A failed row shows its typed error, not a blank or zero.
* Display exact fractions as returned (`72/91`) next to the decimal.
* Show units on every number: "per 100", amount in the bond's currency, bp, years.
* Label "clean" and "dirty" everywhere; the demand model uses **clean** price only.
* Keep `engine` and `snapshot_id` visible on results so a screenshot is traceable.
* Treat `shift_bp` beyond +/-10,000 as an input error in the UI (the engine rejects it too).

## 3. The API the frontend needs (to be built)

A small wrapper around the existing library functions. FastAPI is a natural choice, but any framework works. Do not put maths in the handlers; call the library. Suggested layout: a separate `api/` package that imports `bondforge`, with no change to the core.

All numeric pricing inputs must stay decimal strings or numbers exactly as in the JSON schemas (see `README.md`, "Input formats"). Responses must be JSON with no `NaN`.

| Method and path | Request | Calls | Response |
|---|---|---|---|
| `POST /api/load` | multipart or JSON: bonds, calendars, market, optional demand CSV | `io.parse_bonds`, `parse_calendars`, `parse_market`, `market.curve.compile_market` | session id, counts, per-row parse failures. Hold compiled objects server-side keyed by the session. |
| `POST /api/price` | `session`, `engine`, `shift_bp`, optional `settlement_date`, `audit` | `pipeline.compile_rows`, `resolve_rows`, `price_rows` | the list from `price_rows` (same fields as `results/prices.json`) |
| `GET /api/explain/{bond_id}` | `session` | `explain.explain_bond` | text, plus structured periods (reuse `pipeline.cashflow_audit`) |
| `POST /api/risk` | `session`, `shifts_bp[]` | `analytics.curve_risk`, `yield_risk` | per-bond duration, convexity, DV01, scenarios |
| `POST /api/verify` | `session` | `verify.run_verification` | list of `{check_id, name, status, detail}`; HTTP 200 even on FAIL so the UI can render it |
| `POST /api/elasticity` | `session`, controls | `demo.elasticity_report` | the report dict (`elasticity`, `standard_error_hc3`, `ci_95`, `scenario_results`, `rate_bridge`, `yield_bridge`, `bridge_unavailable`, `finite_curve_shocks`, ...) |
| `GET /api/results/{name}` | `benchmark`, `montecarlo`, `oracle_matrix` | static files in `results/` | JSON/CSV |

Errors: return `{error_type, message, field, bond_id}` (the library's `BondforgeError.to_dict()`); use HTTP 422 for bad input, 409 for incompatible stale objects (`SettlementError`).

Notes for the API author:

* `price_rows` is in input order and never raises for a bad row; per-row failures are ordinary entries with `status` set.
* Compile once, reprice many: for the shift slider, keep the compiled portfolio and call `pricing.batch.price_batch(portfolio, market, shifts_bp=[...])`, which prices a vector of shocks in one pass.
* A portfolio resolved for one valuation date must not be priced against a market valued on another; the engine raises `SettlementError`. Rebuild when the snapshot changes.
* The core is single-process and holds about 40 KB per bond in Python objects (about 4 GB at 100,000 bonds), so cap upload size in the API.
* No authentication exists. If this is ever exposed beyond localhost, add it. Do not log term sheets; they are the user's data.

## 4. Suggested frontend stack and build order

Any SPA works; a reasonable default is React + TypeScript + Vite, TanStack Table for the portfolio grid, and a charting library for the curve (the project's `dataviz` conventions: one accessible palette, no chart junk).

1. Static mock: screens 2 and 3 against saved `results/prices.json` and `explain_*.txt` (no backend needed).
2. API: `load`, `price`, `explain`, then `verify`.
3. Screens 4 and 6 once `risk` and `elasticity` endpoints exist.
4. Evidence screen from the committed `results/*.json`.
5. Polish: error states, empty portfolio, all-invalid portfolio, 100,000-row table (virtualise rows).

Test data to design against: `sample_data/` (25 rows: 21 valid, 4 deliberately invalid with expected error types in `expected_invalid.json`); `results/` after `make run-local`; an all-invalid file; an empty `bonds: []` (valid, prices nothing).

Out of scope for the frontend: any pricing, schedule or statistics logic. If a number needs to change, change it in the library and its tests.

---

# Handoff spec (paste this into the frontend tool before asking for any page)

Everything below is taken from real outputs (`results/*.json` after `make run-local`). Give the model this section, the screen table in section 2, and `sample_data/`; do not let it invent fields.

## A. Visual direction (locked)

* **Stack:** React 18 + TypeScript + Vite, Tailwind CSS, **shadcn/ui** components (Radix primitives) for everything interactive, TanStack Table (virtualised) for grids, TanStack Query for fetching, Recharts for charts, Zustand for the small amount of UI state. No other UI library.
* **Feel:** dense, calm, numeric. A finance workbench, not a marketing page. Light theme by default with a dark option; left nav, one main work area, a right-hand inspector drawer for bond detail. 8 px spacing grid, 4 px radius, 1 px borders, no shadows except the drawer.
* **Type:** Inter for UI, **JetBrains Mono for every number, date and id** with `tabular-nums` and right alignment, so columns line up.
* **Colour tokens** (define as CSS variables and reuse; do not hard-code hex in components):

| token | light | dark | use |
|---|---|---|---|
| `--bg` / `--surface` | `#F7F8FA` / `#FFFFFF` | `#0F1216` / `#171B21` | page / cards |
| `--text` / `--muted` | `#14181F` / `#5B6573` | `#E8EBEF` / `#98A2B0` | text |
| `--accent` | `#2B59C3` | `#6E96F0` | links, selection, primary buttons |
| `--ok` | `#1E7F4F` | `#4CC38A` | PASS, status OK |
| `--warn` | `#B26A00` | `#F0B24A` | MATURED, NOT_RUN, caveat banners |
| `--bad` | `#B3261E` | `#F2766E` | FAIL, ERROR rows |

  Never use colour alone: status chips carry text (`OK`, `MATURED`, `ERROR`, `PASS`, `FAIL`, `NOT_RUN`). Charts: one accent line for curves, grey for reference, a second hue only when two series must be told apart.
* **Banners that must always render:** (1) "Synthetic data" whenever `snapshot_id` or `data_source` starts with `synthetic`; (2) on the elasticity screen, the full `identification_assumption` string, unremovable.

## B. Conventions the UI must follow

* Dates are `YYYY-MM-DD` strings; show as-is. Amounts are in the bond's `currency`; per-100 values are unitless prices. Format with `Intl.NumberFormat` at display time only; never round before storing.
* `accrual_factor` arrives as an exact fraction string (`"72/91"`) beside `accrual_factor_decimal`; show both.
* The reference engine returns **strings** for amounts (50-digit decimals); scalar and batch return numbers. Treat price fields as `number | string` and format with a decimal library, not `Number()`, when `engine` is `decimal50_reference`.
* Rows are always in **input order**; do not re-sort the source array, only the view.
* A failed row is `status: "ERROR"` or `"MATURED"` and has **no price fields**. Render the error, never a dash that looks like zero.

## C. TypeScript contract (source of truth for the generated code)

```ts
type Status = "OK" | "MATURED" | "ERROR";
type Engine = "float64_scalar" | "float64_batch" | "decimal50_reference";

interface PricedRow {                 // status === "OK"
  bond_id: string; status: "OK"; currency: string; snapshot_id: string;
  valuation_date: string; settlement_date: string; curve_id: string;
  shift_bp: number; warnings: string[]; engine: Engine;
  dirty_amount: number | string; clean_amount: number | string; accrued_amount: number | string;
  clean_price_per_100: number | string; dirty_price_per_100: number | string;
  outstanding_notional: number | string;
  cashflows?: CashflowRow[];          // only with audit=true
  cashflows_source?: string;          // present for engine batch + audit
}
interface FailedRow {                 // status "ERROR" | "MATURED"
  bond_id: string | null; status: "ERROR" | "MATURED"; engine: string; snapshot_id: string;
  valuation_date: string; error_type: string; message: string;
  field: string | null;
}
type PriceResponseRow = PricedRow | FailedRow;

interface CashflowRow {
  period: number; kind: "REGULAR" | "SHORT_STUB" | "LONG_STUB" | "ZERO";
  accrual_start: string; accrual_end: string; payment_date: string;
  accrual_factor: string; accrual_factor_decimal: number;
  coupon_amount: number; redemption_amount: number;
  eligible: boolean;                  // false = already paid before settlement
  df?: number; pv?: number;           // only when eligible
}

interface RiskRow {                   // one per priced bond (risk.csv)
  bond_id: string; dirty_amount: number;
  curve_duration_years: number; curve_convexity: number; curve_dv01_amount: number;
  ytm: number | null; yield_modified_duration_years: number | null;
  yield_convexity: number | null; yield_dv01_amount: number | null; ytm_reason: string;
}
interface ScenarioRow {               // scenarios.csv; 9 shocks per bond: -200,-100,-25,-1,0,1,25,100,200
  bond_id: string; shift_bp: number; dirty: number;
  actual_pct_change: number; taylor_pct_change: number; taylor_error_pct: number;
}

interface VerifyCheck { check_id: string; name: string; status: "PASS" | "FAIL" | "NOT_RUN"; detail: string; }

interface ElasticityReport {
  model: string; price_basis: "CLEAN_PER_100"; data_source: string;
  n_used: number; n_excluded: Record<string, number>; n_bonds: number;
  elasticity: number; standard_error_hc3: number; ci_95: [number, number];
  t_stat: number | null; t_stat_reason: string | null; df: number; r_squared: number;
  condition_number: number; max_leverage: number;
  identification_assumption: string; warnings: string[];
  scenario_results: { bond_id: string; price_change_pct: number; new_price_per_100: number;
                      demand_ratio: number; demand_change_pct: number; warning?: string }[];
  rate_bridge: BridgeRow[]; yield_bridge: (BridgeRow & { ytm: number })[];
  bridge_unavailable: { bond_id: string; bridge: string; status: "UNAVAILABLE"; reason: string }[];
  finite_curve_shocks: { bond_id: string; curve_shock_bp: number; clean_price_per_100: number;
                         demand_ratio: number; demand_change_pct: number }[];
}
interface BridgeRow {
  bond_id: string; shock: string; demand_change_pct_linear: number; d_ln_q_d_rate: number;
  duration_used: number; clean_price_per_100?: number; curve_duration?: number; caveat: string;
}
interface ApiError { error_type: string; message: string; field: string | null; bond_id: string | null; }
```

Example `FailedRow`: `{"bond_id":"X-FLOATING","status":"ERROR","engine":"scalar","error_type":"UnsupportedConventionError","message":"unsupported instrument_type 'FLOATING_RATE_NOTE'; supported: ['FIXED_RATE_BULLET', 'ZERO_COUPON']","field":"instrument_type", ...}`.

The `error_type` values to give distinct treatment: `ValidationError` (fix your input), `UnsupportedConventionError` (outside scope by design), `CurveDomainError` (curve missing or too short), `SettlementError` and `MaturedError` (settlement rules), `NumericalError`, `SolverError`, `IdentificationError` (statistics not identified).

## D. Component names (use exactly these)

`AppShell`, `SideNav`, `SyntheticDataBanner`, `FileDropZone`, `LoadSampleButton`, `ParseErrorList`, `PortfolioTable`, `StatusChip`, `EngineToggle`, `ShiftSlider`, `BondInspector` (drawer), `ScheduleTable`, `AccruedDerivation`, `DiscountingTable`, `ReferenceDiffBadge`, `CurveChart`, `ScenarioTable`, `TaylorErrorChart`, `VerifyList`, `CheckRow`, `ElasticityCard`, `IdentificationBanner`, `DemandScenarioTable`, `RateBridgeTable`, `UnavailableList`, `EvidenceTabs`, `BenchmarkTable`, `MonteCarloTable`, `OracleMatrixTable`, `EmptyState`, `ErrorState`.

State: server data via TanStack Query keyed by `[session, endpoint, params]`; Zustand only for `session`, selected `bond_id`, `engine`, `shiftBp`, theme.

## E. Order of prompts to give the model

1. This section A-D plus the `AppShell` skeleton and `StatusChip`; nothing else.
2. `PortfolioTable` from a hard-coded copy of `results/prices.json` (mix of OK and ERROR rows).
3. `BondInspector` from `explain_CORP-LONGSTUB.txt` and the `cashflows` array.
4. The API client (typed from section C), then wire screens 1-3 to the real endpoints.
5. Remaining screens one per prompt. After each, check against the rules in section B before moving on.
