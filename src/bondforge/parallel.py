"""Process-parallel pricing of large portfolios, bit-for-bit identical to the serial pipeline.

Why the work is split *end to end* (compile -> resolve -> price inside each worker) and not stage by stage:
the contract and settlement layers hold exact `Fraction`s and `date`s, and pickling them is as slow as computing
them (measured: 10k compiled contracts take ~5.6 s to compile, ~4.7 s to pickle and ~6.2 s to unpickle, 60 MB).
Shipping compiled objects between processes therefore makes the pipeline *slower*. Each worker instead receives the
raw typed specs of one contiguous slice plus the (small) compiled market, runs the whole pipeline locally and returns
only the JSON-ready result rows (floats and strings).

Determinism: slices are contiguous and their results are concatenated in slice order, so the output never depends
on scheduling. The batch kernel is chunk-size independent (verify check I17), and the scalar/reference engines price
one bond at a time, so every engine gives the same numbers serially and in parallel (tested).
"""

from __future__ import annotations

import multiprocessing
import os
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from concurrent.futures.process import BrokenProcessPool
from datetime import date
from typing import Any

from bondforge.conventions.calendars import Calendar
from bondforge.errors import BondforgeError, ExecutionError, ValidationError
from bondforge.market.curve import CompiledMarket
from bondforge.models import BondSpec, RowFailure
from bondforge.pipeline import compile_chunk, price_rows, resolve_rows

# Below this many rows, process start-up (spawn + numpy/scipy import, ~0.3-0.5 s per worker) costs more than it saves.
PARALLEL_THRESHOLD = 2_000
CHUNKS_PER_WORKER = 4  # several slices per worker evens out heterogeneous bonds (a 30Y monthly bond ~ 360 zero bonds)


def default_workers() -> int:
    return max(1, min(8, os.cpu_count() or 1))


def check_workers(workers: object) -> int:
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ValidationError(f"workers must be a positive integer, got {workers!r}", field="workers")
    return workers


def _price_slice(
    offset: int,
    rows: Sequence[BondSpec | RowFailure],
    calendars: Mapping[str, Calendar],
    market: CompiledMarket,
    settlement_date: date | None,
    engine: str,
    shift_bp: int,
    audit: bool,
) -> list[dict[str, Any]]:
    contracts = compile_chunk(offset, rows, calendars)
    resolved = resolve_rows(contracts, market, settlement_date, index_offset=offset)
    return price_rows(resolved, market, engine=engine, shift_bp=shift_bp, audit=audit)


def _worker_processes(pool: ProcessPoolExecutor) -> list[Any]:
    """Snapshot of the pool's worker processes. Must be taken BEFORE `shutdown`, which clears the executor's own list."""
    return list((getattr(pool, "_processes", None) or {}).values())


def _terminate_workers(procs: list[Any]) -> None:
    """Forcibly stop the worker processes of a pool whose run failed or timed out. `shutdown(cancel_futures=True)` only
    drops QUEUED slices; a slice already running keeps its process busy (and holding memory) until it finishes, so after a
    timeout the processes are terminated explicitly. `_processes` is a private attribute of the executor (there is no public
    way to reach the workers); if a future Python removes it the snapshot is empty and this degrades to the plain shutdown."""
    for p in procs:
        if p.is_alive():
            p.terminate()
    for p in procs:
        p.join(timeout=5)
        if p.is_alive():  # SIGTERM ignored: last resort
            p.kill()
            p.join(timeout=5)


def price_portfolio(
    rows: Sequence[BondSpec | RowFailure],
    calendars: Mapping[str, Calendar],
    market: CompiledMarket,
    *,
    settlement_date: date | None = None,
    engine: str = "batch",
    shift_bp: int = 0,
    audit: bool = False,
    workers: int = 1,
    parallel_threshold: int = PARALLEL_THRESHOLD,
    timeout_s: float | None = None,
    _slice_fn: Callable[..., list[dict[str, Any]]] = _price_slice,
) -> list[dict[str, Any]]:
    """compile -> resolve -> price for a whole portfolio, in input order. `workers > 1` fans contiguous slices out to
    worker processes once the portfolio has at least `parallel_threshold` rows; results equal the serial path.
    A crashed or timed-out worker aborts the whole run with `ExecutionError`: partial results are never returned, and the
    worker processes are terminated before the error propagates."""
    workers = check_workers(workers)
    if timeout_s is not None and not (
        isinstance(timeout_s, (int, float)) and not isinstance(timeout_s, bool) and timeout_s > 0
    ):
        raise ValidationError(f"timeout_s must be a positive number, got {timeout_s!r}", field="timeout_s")
    if settlement_date is not None and settlement_date < market.valuation_date:
        resolve_rows([], market, settlement_date)  # raises the same SettlementError as the serial path, up front
    n = len(rows)
    if workers == 1 or n < max(parallel_threshold, 2):
        return _price_slice(0, rows, calendars, market, settlement_date, engine, shift_bp, audit)
    if engine not in ("scalar", "reference", "batch"):
        raise ValidationError(f"unknown engine {engine!r}", field="engine")
    n_slices = min(n, workers * CHUNKS_PER_WORKER)
    bounds = [n * k // n_slices for k in range(n_slices + 1)]
    ctx = multiprocessing.get_context("spawn")  # identical behaviour on Linux and macOS; no fork-with-threads hazard
    pool = ProcessPoolExecutor(max_workers=min(workers, n_slices), mp_context=ctx)
    clean = False
    try:
        futures = [
            pool.submit(
                _slice_fn,
                bounds[k],
                list(rows[bounds[k] : bounds[k + 1]]),
                calendars,
                market,
                settlement_date,
                engine,
                shift_bp,
                audit,
            )
            for k in range(n_slices)
        ]
        out: list[dict[str, Any]] = []
        for k, f in enumerate(futures):  # submission order == input order
            try:
                out.extend(f.result(timeout=timeout_s))
            except BrokenProcessPool as e:
                raise ExecutionError(
                    f"a worker process died while pricing rows {bounds[k]}..{bounds[k + 1] - 1}; no result is returned"
                ) from e
            except FutureTimeout as e:
                raise ExecutionError(
                    f"pricing rows {bounds[k]}..{bounds[k + 1] - 1} exceeded the {timeout_s} s limit; run aborted"
                ) from e
            except BondforgeError:
                raise  # a typed error from inside a worker keeps its type
            except Exception as e:
                raise ExecutionError(
                    f"worker failure while pricing rows {bounds[k]}..{bounds[k + 1] - 1}: {type(e).__name__}: {e}"
                ) from e
        clean = True
        return out
    finally:
        # failure or Ctrl-C: drop queued slices and do not wait for the running ones; a clean run joins normally
        procs = [] if clean else _worker_processes(pool)
        pool.shutdown(wait=clean, cancel_futures=not clean)
        if not clean:
            _terminate_workers(procs)
