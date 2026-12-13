# Performance notes (measured, with what was and was not changed)

## Where the cold time goes

`cProfile` on 10,000 generated bonds (seed 20261210, macOS arm64, Python 3.12, single process; profiling roughly doubles
wall time, so read the *shares*):

| stage | time (10k bonds) | note |
|---|---:|---|
| contract compilation (`compile_rows`) | 7.14 s before / **6.28 s** after (earlier unrecorded dev profile, median of 3; vs 2.569 s in committed `results/benchmark.md` W2) | dominated by exact `Fraction` arithmetic (`_mul`, `__new__`, `_from_coprime_ints`: about 45% of profiled time) and by `add_months` (805k calls) |
| settlement resolution | 1.6 s | |
| packing into arrays | 0.7 s | |
| batch pricing | 7.6 ms | the number that looks impressive is not the bottleneck |

At 100,000 bonds the committed benchmark gives the same ordering (compile 26.5 s, settle 7.8 s, pack 3.6 s, price 0.02 s;
peak RSS about 3.1 GiB, see `results/benchmark.md`).

## What changed

* `conventions/dates.days_in_month` no longer calls `calendar.monthrange` (which computes a weekday it does not need). It is
  identical for every month of years 1..9999 (`tests/unit/test_dates_fast.py`). Effect: contract compilation 7.14 s -> 6.28 s
  (median of three, 10k bonds, same outputs). All price outputs are unchanged.

## What was deliberately not changed

* **Schedule-template caching, compact integer day ordinals, rational numerator/denominator storage and vectorised contract
  construction** (design-level compile optimizations). They would change the dominant cost, but each one touches the exact layer that every
  engine and the verifier share, a cache keyed wrongly is worse than the milliseconds it saves, and the measured benefit was
  not demonstrated here. The process-parallel path (`--workers`, 3.40x at 10k and 3.49x at 50k with 4 workers in `results/parallel_scaling.md`) is the existing answer to the compile
  cost.
* **Thread pool vs process pool** was not benchmarked: contract compilation is pure Python holding the GIL, so threads cannot
  help the dominant stage; they could only help the 7 ms NumPy kernel, which is not worth measuring.

## Parallel semantics (tested, `tests/unit/test_parallel_failures.py`)

A worker that dies, exceeds `timeout_s`, or raises aborts the whole run with a typed `ExecutionError` (or the worker's own
typed error); a partial result is never returned. `shutdown(cancel_futures=True)` alone only drops *queued* slices and leaves a
running one holding its process, so on failure the worker processes are also terminated explicitly (SIGTERM, then SIGKILL),
using a snapshot of the executor's private `_processes` taken before shutdown (there is no public handle; if a Python release
removes it the snapshot is empty and cleanup degrades to the plain shutdown). `test_running_workers_are_terminated_not_left_to_finish`
fails if the termination is removed. A run after a failed run is correct.
Contiguous slices concatenated in order give output byte-identical to serial (`tests/unit/test_parallel.py`, and `make
bench-parallel` checks it before timing). Byte-identity across *different CPUs or BLAS builds* is not claimed.

## Memory

`pricing.batch.estimate_memory` reports the large arrays of one `price_batch` call; calls above the 8 GiB default budget are
refused with `ResourceLimitError` before any allocation, and `iter_scenario_tiles` streams large scenario sets with peak
memory independent of the number of scenarios (tested bit-for-bit against the full matrix). The earlier "31 GiB for 1M bonds"
figure is an extrapolation, not a measurement.
