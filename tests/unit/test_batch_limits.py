"""Memory and scenario limits of the batch engine (end-phase E17): estimate before allocating, refuse oversize
requests, stream scenarios in tiles, and keep every value bit-identical across tile and chunk boundaries."""

from datetime import date

import numpy as np
import pytest

from bondforge.errors import ResourceLimitError, ValidationError
from bondforge.market.curve import compile_market
from bondforge.pipeline import compile_rows, resolve_rows
from bondforge.pricing import batch as B
from bondforge.synth_portfolio import default_calendars, generate_market, generate_portfolio

VAL = date(2026, 12, 10)


@pytest.fixture(scope="module")
def world():
    market = compile_market(generate_market(2))
    rows = resolve_rows(compile_rows(generate_portfolio(400, 11), default_calendars()), market)
    return market, B.compile_portfolio(rows, valuation_date=VAL)


def test_estimate_names_its_components_and_grows_with_scenarios(world):
    _, port = world
    e1, e9, e90 = (B.estimate_memory(port, k) for k in (1, 9, 90))
    assert set(e1) == {"result", "curves", "kernel", "total"} and e1["total"] == sum(
        v for k, v in e1.items() if k != "total"
    )
    assert e1["total"] < e9["total"] < e90["total"]
    assert e90["result"] >= 90 * port.input_count * 8


def test_estimate_is_an_upper_bound_of_what_the_kernel_allocates(world):
    """tracemalloc sees numpy allocations; the peak of one call must not exceed the estimate plus a small slack."""
    import tracemalloc

    market, port = world
    shifts = tuple(float(x) for x in range(-40, 50, 10))  # K = 9
    est = B.estimate_memory(port, len(shifts))["total"]
    tracemalloc.start()
    B.price_batch(port, market, shifts_bp=shifts)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak <= est * 1.5 + (4 << 20), (peak, est)


def test_oversize_request_is_refused_before_anything_is_allocated(world, monkeypatch):
    market, port = world

    def boom(*a, **k):
        raise AssertionError("allocated before the budget check")

    monkeypatch.setattr(B.np, "full", boom)
    with pytest.raises(ResourceLimitError, match="exceeds the budget"):
        B.price_batch(port, market, shifts_bp=(0.0,) * 50, max_bytes=1000)


def test_budget_none_disables_the_check_and_default_accepts_normal_work(world):
    market, port = world
    assert B.price_batch(port, market, max_bytes=None).n_priced > 300
    assert B.price_batch(port, market).n_priced > 300


@pytest.mark.parametrize("bad", [0, -5, 1.5, True, "7"])
def test_chunk_cells_must_be_a_positive_integer(world, bad):
    market, port = world
    with pytest.raises(ValidationError, match="chunk_cells"):
        B.price_batch(port, market, chunk_cells=bad)


def test_too_many_scenarios_is_a_typed_limit_error(world):
    market, port = world
    with pytest.raises(ResourceLimitError, match="scenarios"):
        B.price_batch(port, market, shifts_bp=[0.0] * (B.MAX_SCENARIOS + 1))
    assert B.price_batch(port, market, shifts_bp=[0.0] * 3, max_bytes=None).dirty.shape[0] == 3


@pytest.mark.parametrize("tile", [1, 2, 4, 9, 64])
@pytest.mark.parametrize("cells", [7, 1000, B.DEFAULT_CHUNK_CELLS])
def test_tiled_scenarios_equal_the_full_matrix_bit_for_bit(world, tile, cells):
    market, port = world
    shifts = [-300.0, -100, -25, -1, 0, 1, 25, 100, 300]
    full = B.price_batch(port, market, shifts_bp=shifts, chunk_cells=cells).dirty
    parts, seen = [], []
    for k0, res in B.iter_scenario_tiles(port, market, shifts, tile=tile, chunk_cells=cells):
        seen.append(k0)
        parts.append(res.dirty)
    assert seen == list(range(0, len(shifts), tile))  # in order
    assert np.array_equal(np.vstack(parts), full, equal_nan=True)


def test_streaming_keeps_peak_memory_flat_in_the_number_of_scenarios(world):
    """Pricing 200 scenarios in tiles of 10 allocates far less at once than the 200-row call would."""
    import tracemalloc

    market, port = world
    shifts = [float(i) for i in range(-100, 100)]
    tracemalloc.start()
    total = 0.0
    for _, res in B.iter_scenario_tiles(port, market, shifts, tile=10):
        total += float(np.nansum(res.dirty))  # consume and drop each tile
    _, tiled_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert total > 0
    assert tiled_peak < B.estimate_memory(port, len(shifts))["total"] / 2


def test_invalid_tile_and_single_scenario_edge_cases(world):
    market, port = world
    with pytest.raises(ValidationError, match="tile"):
        list(B.iter_scenario_tiles(port, market, [0.0], tile=0))
    [(k0, one)] = list(B.iter_scenario_tiles(port, market, [5.0], tile=64))
    assert k0 == 0 and np.array_equal(one.dirty, B.price_batch(port, market, shifts_bp=[5.0]).dirty, equal_nan=True)
    with pytest.raises(ValidationError):
        list(B.iter_scenario_tiles(port, market, [], tile=4))


def test_many_curves_uneven_schedules_and_short_chunks_agree(world):
    """Uneven cash-flow counts across a multi-curve portfolio: chunk = 1 cell and chunk = everything are identical."""
    market, port = world
    counts = np.diff(np.concatenate([g.offsets for g in port.groups]))
    assert counts.max() > counts.min()  # genuinely uneven
    a = B.price_batch(port, market, shifts_bp=(0, 50), chunk_cells=1).dirty
    b = B.price_batch(port, market, shifts_bp=(0, 50)).dirty
    assert np.array_equal(a, b, equal_nan=True)
