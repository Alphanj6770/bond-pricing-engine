"""Worker failure semantics (end-phase E18): a crashed, slow or failing worker aborts the run with a typed error. A
partial result is never returned, nothing hangs, and a clean run afterwards still works."""

from __future__ import annotations

import os
import time

import pytest

from bondforge.errors import ExecutionError, ValidationError
from bondforge.market.curve import compile_market
from bondforge.parallel import _price_slice, price_portfolio
from bondforge.synth_portfolio import default_calendars, generate_market, generate_portfolio


# module-level so the spawned workers can import them by reference
def crash_in_second_slice(offset, *args):
    if offset > 0:
        os._exit(3)  # simulates an OOM kill / segfault: no exception, the process just disappears
    return _price_slice(offset, *args)


def sleepy(offset, *args):
    time.sleep(60)
    return []


def typed_failure(offset, *args):
    raise ValidationError("worker rejected its slice", field="x")


def untyped_failure(offset, *args):
    raise RuntimeError("boom in worker")


@pytest.fixture(scope="module")
def book():
    return generate_portfolio(120, 5), default_calendars(), compile_market(generate_market(5))


def test_a_dead_worker_aborts_the_run_with_a_typed_error(book):
    specs, cals, market = book
    t0 = time.monotonic()
    with pytest.raises(ExecutionError, match="worker process died"):
        price_portfolio(specs, cals, market, workers=2, parallel_threshold=0, _slice_fn=crash_in_second_slice)
    assert time.monotonic() - t0 < 30  # did not hang waiting for the dead worker


def test_a_slow_worker_hits_the_timeout_and_the_run_is_aborted(book):
    specs, cals, market = book
    t0 = time.monotonic()
    with pytest.raises(ExecutionError, match="exceeded the 1.5 s limit"):
        price_portfolio(specs, cals, market, workers=2, parallel_threshold=0, timeout_s=1.5, _slice_fn=sleepy)
    assert time.monotonic() - t0 < 20  # the sleeping workers were not waited for


def _wait_gone(before, seconds=10.0):
    import multiprocessing

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        extra = [p for p in multiprocessing.active_children() if p not in before and p.is_alive()]
        if not extra:
            return []
        time.sleep(0.1)
    return extra


@pytest.mark.parametrize("fn,kw", [(sleepy, {"timeout_s": 1.0}), (typed_failure, {})])
def test_running_workers_are_terminated_not_left_to_finish(book, fn, kw):
    """After a timeout (sleepers would run 60 s) or a failure, no worker process of this run survives the call."""
    import multiprocessing

    specs, cals, market = book
    before = set(multiprocessing.active_children())
    with pytest.raises((ExecutionError, ValidationError)):
        price_portfolio(specs, cals, market, workers=2, parallel_threshold=0, _slice_fn=fn, **kw)
    assert _wait_gone(before) == []


def test_a_typed_error_inside_a_worker_keeps_its_type(book):
    specs, cals, market = book
    with pytest.raises(ValidationError, match="worker rejected"):
        price_portfolio(specs, cals, market, workers=2, parallel_threshold=0, _slice_fn=typed_failure)


def test_an_untyped_error_inside_a_worker_becomes_an_execution_error(book):
    specs, cals, market = book
    with pytest.raises(ExecutionError, match="RuntimeError: boom in worker"):
        price_portfolio(specs, cals, market, workers=2, parallel_threshold=0, _slice_fn=untyped_failure)


@pytest.mark.parametrize("bad", [0, -1, True, "5"])
def test_timeout_must_be_a_positive_number(book, bad):
    specs, cals, market = book
    with pytest.raises(ValidationError, match="timeout_s"):
        price_portfolio(specs, cals, market, workers=2, parallel_threshold=0, timeout_s=bad)


def test_a_run_after_a_failed_run_is_still_correct(book):
    specs, cals, market = book
    with pytest.raises(ExecutionError):
        price_portfolio(specs, cals, market, workers=2, parallel_threshold=0, _slice_fn=crash_in_second_slice)
    again = price_portfolio(specs, cals, market, workers=2, parallel_threshold=0)
    assert again == price_portfolio(specs, cals, market, workers=1)
