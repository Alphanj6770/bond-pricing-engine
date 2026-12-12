# bondforge data contract and command reference

The parser (`src/bondforge/io.py`) is the authority. `schemas/*.schema.json` document it, and `tests/unit/test_schemas.py`
fails if the two drift (field sets, enums, required lists) or if an example in `examples/` is accepted by one and rejected
by the other. All files use `schema_version: 1`; unknown fields, duplicate JSON keys, `NaN`/`Infinity` and unknown enum
values are refused, never ignored.

## Units and conventions

| Quantity | Unit / convention |
|---|---|
| dates | ISO `YYYY-MM-DD`, supported range 1900-01-01 .. 2200-12-31 (anything else is a typed `ValidationError`) |
| `notional` | currency units, `0.01 .. 1e15`; decimal **string** preferred (a JSON number is read as its exact decimal text) |
| `coupon_rate`, curve zero rates | **decimals**: `0.08` is 8%. A value like `8` or `6.25` is rejected (coupon must be 0 or in `[1e-8, 1)`) |
| `redemption_percent` | percent of notional repaid at maturity, `1 .. 1000`, default `100` |
| curve `CONTINUOUS_ZERO_RATE` | decimal rate, continuous compounding, ACT/365F time from the valuation date, `|rate| <= 1` |
| curve `DISCOUNT_FACTOR` | discount factor from the valuation date, `1e-12 < DF < 1000`; a node on the valuation date must be exactly 1 |
| prices | `*_amount` fields are currency amounts for the bond's notional; `*_price_per_100` is per 100 of face. **Clean price per 100 is the demand model's price basis** |
| risk | `curve_*` = parallel shift of the continuous zero curve; `yield_*` = periodic yield `ACT365F_PERIODIC`; `dv01` is the currency amount per **+1 bp**; durations are in years, on the dirty price |
| `shift_bp` | basis points, integer (`--shift-bp 25` = +0.25%); total shift limited to ±105% including spreads and key-rate bumps |
| demand `observed_at` | ISO 8601 **with a timezone** (rows without one are excluded and counted); `quantity_demanded` and `clean_price_per_100` must be `> 0` (others are excluded with a reason) |
| manifest timestamps | UTC, only in `run_metadata`; never inside the deterministic block |

## Files

| File | Schema | Valid example | Invalid example |
|---|---|---|---|
| bonds | `schemas/bonds.schema.json` | `examples/valid/zero_coupon/`, `examples/valid/irregular_coupon/` | `examples/invalid/bonds.json` (+ `expected.json` naming each row's error) |
| calendars | `schemas/calendars.schema.json` | same folders | |
| market (curves) | `schemas/market.schema.json` | same folders; `bootstrap` writes one | |
| bootstrap quotes | (strict parser: `market/bootstrap.py`) | `examples/valid/bootstrap/quotes.json` | |
| demand CSV | columns below | `sample_data/demand.csv`, `sample_data/demand_endogenous.csv` | |
| quotes CSV | `bond_id,clean_price_per_100[,source]` | `sample_data/quotes.csv` | |

Demand CSV: required `observation_id` (unique), `bond_id`, `observed_at`, `clean_price_per_100`, `quantity_demanded`; any
numeric control columns named with `--controls`, any instrument columns named with `--instruments`. Columns named
`price_per_100`, `dirty_price_per_100` or `dirty_price` are refused as ambiguous. `quantity_demanded` must mean quantity
requested at that price (quote responses, RFQs); executed volume alone is not a demand curve. Zero or negative values cannot
enter a log model and are **excluded and counted** (`n_excluded`), which can bias the sample if zeros are informative; a
two-part or Poisson model would be needed then and is not provided.

## Command matrix (flags are the actual CLI flags)

| Task | Command |
|---|---|
| price | `python -m bondforge price --bonds B --calendars C --market M [--settlement-date D] [--engine scalar\|batch\|reference] [--shift-bp N] [--workers N] [--audit-cashflows] [--strict] [--output F] [--csv F]` |
| verify | `python -m bondforge verify --bonds B --calendars C --market M [--settlement-date D] [--strict] [--expect-rejected ID,ID]` |
| explain one bond | `python -m bondforge explain --bonds B --calendars C --market M --bond-id ID` |
| relative value and key rates | `python -m bondforge analyze --bonds B --calendars C --market M [--quotes Q.csv] [--output F] [--csv F] [--key-rates-csv F] [--strict]` |
| elasticity (OLS) | `python -m bondforge elasticity --input D.csv [--controls a,b] [--output F]` |
| elasticity (2SLS + diagnostics) | `... elasticity --input D.csv --controls a,b --instruments z1,z2 [--cluster-by-bond]` |
| elasticity with the rate bridge | add all of `--bonds B --calendars C --market M` (all-or-none) |
| build a curve from quotes | `python -m bondforge bootstrap --quotes Q.json --market-out M.json [--report R.json] [--snapshot-id S]` |
| **everything on an unseen portfolio** | `python -m bondforge evaluate-all --bonds B --calendars C --market M --out NEWDIR [--engine ..] [--workers N] [--shift-bp N] [--settlement-date D] [--strict] [--explain-bond ID] [--quotes Q.csv \| --analytics] [--demand D.csv --controls .. --instruments .. [--cluster-by-bond]]` |
| benchmarks | `python -m bondforge benchmark [--workloads W1,W2,W3]`, `make bench-parallel`, `python -m bondforge montecarlo` |
| sample demo | `python -m bondforge demo [--data DIR] [--out DIR]` (what `make run` runs) |

Exit codes: `0` success; `1` a row/stage failed (`--strict`), verification not `PASS`, or the demo did not reconcile; `2` unreadable
or invalid input, bad flags, or an output directory that is not new or empty.

### Anderson-Rubin set (`elasticity --instruments`)

`weak_iv_robust.exact` says how the set was obtained. With **one** instrument it is the exact solution of a quadratic
inequality: a bounded interval, the complement of one (unbounded on both sides), a half-line, or the whole line. It is never
empty, because the 2SLS estimate has AR = 0. With **several** instruments the unbounded ends are decided analytically (AR at
±infinity equals the robust first-stage Wald statistic, so the tails are in the set iff it is below the 5% chi-square value)
and the finite part is a numerical search over the whole real line (`b + se * tan(theta)`) refined by Brent's method; a tail
whose start lies beyond the search is found by geometric expansion. That search can miss two crossings inside one grid cell,
so the result is labelled `exact: false`, and *no accepted point found* is reported as `none_found_on_grid`, never as a proven
empty set.

### `evaluate-all`

Mandatory inputs are the three JSON files and `--out`; a missing or invalid one exits 2 and writes nothing. Optional stages are
`NOT_RUN` with a stated reason unless their inputs are given. Rows rejected before pricing are a recorded warning by default and
a failure under `--strict`. The first resolved bond is traced unless `--explain-bond` names one; no fixture id is hard-coded and
the sample's expected rejections are **not** applied (they belong to the demo only).

The output directory must be new or empty; nothing is overwritten or deleted. Every file is written atomically (temp file, then
rename) and `manifest.json` is written **last**: a directory without it is an interrupted run. The manifest holds a
`deterministic` block (input sha256 and size, configuration, row counts, per-stage status, warnings, artifact sha256, exit
status) and `deterministic_digest_sha256` over it, plus `run_metadata` (UTC start, elapsed and per-stage seconds, platform,
package versions and the source commit from `BONDFORGE_COMMIT` or git). Two runs on identical inputs and configuration give an
identical `deterministic` block. `python scripts/check_run_artifacts.py manifest RUN_DIR` recomputes the digest and every hash.

## Running it

Prerequisites: a Docker daemon, GNU Make and a POSIX shell for the one-command route. The **first** build needs the network
(base image by digest, wheels from the hashed `requirements.lock`); every `docker run` here uses `--network none`. Without
Make, the commands are the ones in the README (`docker build`, then `docker run --rm --network none --mount ...`); only the
Makefile route was exercised on macOS (Colima) and in GitHub Actions on Linux amd64.

| Target | What it does |
|---|---|
| `make run` | build the pinned image, run the demo offline into a fresh `runs/demo-*` directory |
| `make evaluate IN=dir` | `price --engine batch --strict` on a read-only mounted `dir`; builds the image if absent; **refuses** an image built from a different source revision (`ALLOW_STALE=1` overrides with a warning), and `evaluate-all` shares the same `check-image` step |
| `make evaluate-fresh IN=dir` | rebuild the image from the current tree, then `evaluate` |
| `make evaluate-all IN=dir [CONTROLS=a,b INSTRUMENTS=z]` | `evaluate-all` in the container; picks up `quotes.csv` / `demand.csv` if present in `dir` |

The image carries the source revision (`BONDFORGE_COMMIT`, label `bondforge.source_rev`), which `make build` sets from
`git rev-parse HEAD` (`-dirty` appended if the tree differs).

## Limits (engineering limits, not financial standards)

| Limit | Value | Where |
|---|---|---|
| input file size | 64 MB | `io.MAX_INPUT_BYTES` (same cap for HTTP uploads) |
| numeric token | 512 characters, 128 significant digits, `|exponent| <= 256` | `io.py` |
| holidays per calendar | 100,000 | `conventions/calendars.py` |
| business-day search | 366 days | `calendars.MAX_SEARCH_DAYS` |
| bond term | 100 years; curve horizon 101 years | `models.py` |
| scenarios per `price_batch` call | 10,000 (`ResourceLimitError`) | `pricing/batch.MAX_SCENARIOS` |
| batch array memory per call | estimated; refused above 8 GiB (`max_bytes`, `None` disables) | `batch.estimate_memory`, `DEFAULT_MEMORY_BUDGET` |
| parallel start-up | below 2,000 rows `--workers` stays serial | `parallel.PARALLEL_THRESHOLD` |
| bonds in the demand fixed-effects design | 500; residual d.o.f. >= 10; cluster-robust needs >= 10 clusters | `demand/` |
| HTTP API | 100,000 bonds per session, 1,000,000 bond-shift pairs per request, 8 sessions, loopback bind by default | `api/server.py` |

The memory figure is an estimate of the large arrays one call allocates (result matrix, discount matrix, kernel block); it is
not a process cap and excludes the compiled portfolio and interpreter. Measured peak RSS for 100,000 bonds is in
`results/benchmark.md`.
