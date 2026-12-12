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
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from typing import Any

from bondforge.conventions.calendars import Calendar
from bondforge.errors import ValidationError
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
) -> list[dict[str, Any]]:
    """compile -> resolve -> price for a whole portfolio, in input order. `workers > 1` fans contiguous slices out to
    worker processes once the portfolio has at least `parallel_threshold` rows; results equal the serial path."""
    workers = check_workers(workers)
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
    with ProcessPoolExecutor(max_workers=min(workers, n_slices), mp_context=ctx) as pool:
        futures = [
            pool.submit(
                _price_slice,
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
        for f in futures:  # submission order == input order
            out.extend(f.result())
    return out
