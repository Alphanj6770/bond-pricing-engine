import random
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from fractions import Fraction as F

import numpy as np
import pytest

from bondforge.contract.settlement import ResolvedBond
from bondforge.errors import CurveDomainError, SettlementError, ValidationError
from bondforge.market.curve import compile_market
from bondforge.models import CurveSpec, MarketSnapshot, QuoteType, RowFailure
from bondforge.pipeline import compile_rows, resolve_rows
from bondforge.pricing.batch import (
    DEFAULT_CHUNK_CELLS,
    _chunks,
    compile_portfolio,
    price_batch,
    price_packed_scalar,
)
from bondforge.pricing.reference import price_reference
from bondforge.pricing.scalar import price_scalar
from bondforge.synth_portfolio import default_calendars, generate_market, generate_portfolio

VAL = date(2026, 12, 10)


@pytest.fixture(scope="module")
def world():
    cals = default_calendars()
    market = compile_market(generate_market(1))
    rows = resolve_rows(compile_rows(generate_portfolio(1500, 7), cals), market)
    return cals, market, rows, compile_portfolio(rows, valuation_date=VAL)


def tol_ok(got, ref):
    return abs(got - ref) <= 1e-9 + 1e-10 * abs(ref)


def test_i15_batch_equals_scalar_on_every_bond(world):
    _, market, rows, port = world
    res = price_batch(port, market)
    n = 0
    for i, r in enumerate(rows):
        if isinstance(r, RowFailure):
            assert res.status[i] in ("ERROR", "MATURED") and np.isnan(res.dirty[0, i])
            continue
        sc = price_scalar(r, market.curve(r.contract.spec.curve_id))
        assert res.status[i] == "OK"
        assert tol_ok(res.dirty_per_100(0)[i], sc.dirty_per_100), r.contract.spec.bond_id
        assert tol_ok(res.clean_per_100(0)[i], sc.clean_per_100)
        assert res.accrued[i] == sc.accrued and res.notional[i] == sc.notional
        n += 1
    assert n > 1400 and res.n_priced == n


def test_i14_batch_vs_decimal_reference_sample_with_error_statistics(world):
    _, market, rows, port = world
    res = price_batch(port, market)
    live = [(i, r) for i, r in enumerate(rows) if isinstance(r, ResolvedBond)]
    sample = random.Random(0).sample(live, 200)
    errs = []
    for i, r in sample:
        ref = price_reference(r, market.curve(r.contract.spec.curve_id))
        errs.append(abs(res.dirty_per_100(0)[i] - float(ref.dirty_per_100)))
        assert tol_ok(res.dirty_per_100(0)[i], float(ref.dirty_per_100))
        assert tol_ok(res.clean_per_100(0)[i], float(ref.clean_per_100))
    assert max(errs) < 1e-9


def test_packed_scalar_baseline_matches_batch(world):
    _, market, _, port = world
    a = price_batch(port, market, shifts_bp=(0, 25))
    b = price_packed_scalar(port, market, shifts_bp=(0, 25))
    ok = np.array([s == "OK" for s in a.status])
    assert np.allclose(a.dirty[:, ok], b.dirty[:, ok], rtol=1e-12, atol=0)


def test_i16_permutation_equivariance(world):
    cals, market, rows, port = world
    base = price_batch(port, market).dirty[0]
    perm = list(range(len(rows)))
    random.Random(3).shuffle(perm)
    shuffled = [rows[j] for j in perm]
    res = price_batch(compile_portfolio(shuffled, valuation_date=VAL), market).dirty[0]
    unshuffled = np.empty_like(res)
    unshuffled[perm] = res
    assert np.array_equal(unshuffled, base, equal_nan=True)  # bit-for-bit


@pytest.mark.parametrize("cells", [1, 7, 100, 5_000, DEFAULT_CHUNK_CELLS])
def test_i17_chunk_size_independence(world, cells):
    _, market, _, port = world
    ref = price_batch(port, market, shifts_bp=(0, -100, 1)).dirty
    got = price_batch(port, market, shifts_bp=(0, -100, 1), chunk_cells=cells).dirty
    assert np.array_equal(got, ref, equal_nan=True)


def test_scenario_matrix_matches_individual_repricing(world):
    _, market, rows, port = world
    shifts = (-200, -100, -25, -1, 0, 1, 25, 100, 200)
    res = price_batch(port, market, shifts_bp=shifts)
    live = [(i, r) for i, r in enumerate(rows) if isinstance(r, ResolvedBond)][:60]
    for i, r in live:
        cv = market.curve(r.contract.spec.curve_id)
        for k, bp in enumerate(shifts):
            assert res.dirty[k, i] == pytest.approx(price_scalar(r, cv, bp / 1e4).dirty, rel=1e-12)
    # I09: a parallel rate increase lowers every dirty price
    ok = np.array([s == "OK" for s in res.status])
    d = res.dirty[:, ok]
    assert np.all(np.diff(d, axis=0) < 0)


def test_empty_and_all_invalid_portfolios_do_not_call_reduceat(world):
    _, market, _, _ = world
    empty = compile_portfolio([], valuation_date=VAL)
    r = price_batch(empty, market)
    assert r.dirty.shape == (1, 0) and r.n_priced == 0
    bad = [RowFailure(0, "X", ValidationError("x", bond_id="X")), RowFailure(1, "Y", ValidationError("y", bond_id="Y"))]
    r = price_batch(compile_portfolio(bad, valuation_date=VAL), market)
    assert r.status == ["ERROR", "ERROR"] and r.n_priced == 0 and r.errors[0].bond_id == "X"


def test_single_bond_and_heterogeneous_cashflow_counts(world):
    cals, market, rows, _ = world
    live = [r for r in rows if isinstance(r, ResolvedBond)]
    live.sort(key=lambda r: len(r.flows))
    mix = [live[0], live[-1], live[len(live) // 2], live[0]]
    assert len({len(r.flows) for r in mix}) >= 3
    res = price_batch(compile_portfolio(mix, valuation_date=VAL), market)
    for i, r in enumerate(mix):
        assert res.dirty[0, i] == pytest.approx(
            price_scalar(r, market.curve(r.contract.spec.curve_id)).dirty, rel=1e-12
        )
    one = price_batch(compile_portfolio(mix[:1], valuation_date=VAL), market)
    assert one.n_priced == 1


def test_matured_rows_have_status_and_do_not_enter_kernel(world):
    cals, market, _, _ = world
    specs = generate_portfolio(200, 11)
    far = max(s.maturity for s in specs) + timedelta(days=10)
    # explicit settlement after every maturity: every row is MATURED
    rows = resolve_rows(compile_rows(specs, cals), market, far)
    assert all(isinstance(r, RowFailure) for r in rows)
    res = price_batch(compile_portfolio(rows, settlement_mode="EXPLICIT"), market)
    assert set(res.status) <= {"MATURED", "ERROR"} and "MATURED" in res.status and res.n_priced == 0


def test_i19_changed_rates_change_prices_and_stale_objects_are_detected(world):
    cals, market, rows, port = world
    base = price_batch(port, market).dirty[0]
    snap = generate_market(1, level=0.09)  # same curve ids, higher rates
    m2 = compile_market(snap)
    new = price_batch(port, m2).dirty[0]
    ok = ~np.isnan(base)
    assert np.all(new[ok] < base[ok])
    # AUTO portfolio resolved for 2026-12-10 priced against a market valued a day later: refuse
    later = compile_market(generate_market(1, valuation=VAL + timedelta(days=1)))
    with pytest.raises(SettlementError, match="re-resolve"):
        price_batch(port, later)
    # EXPLICIT portfolio whose settlement predates the market's valuation date: refuse
    explicit = compile_portfolio(rows, settlement_mode="EXPLICIT")
    with pytest.raises(SettlementError):
        price_batch(explicit, later)
    with pytest.raises(ValidationError):
        compile_portfolio(rows, settlement_mode="AUTO")  # provenance is mandatory


def test_short_curve_fails_only_the_uncovered_bonds_and_never_clamps(world):
    cals, market, rows, port = world
    nodes = tuple((VAL + timedelta(days=d), F(7, 100)) for d in (365, 5 * 365))
    short = compile_market(
        MarketSnapshot(
            "s", VAL, tuple(CurveSpec(c, "INR", QuoteType.CONTINUOUS_ZERO_RATE, nodes) for c in ("C1", "C2", "C3"))
        )
    )
    res = price_batch(port, short)
    last = {i: r.flows[-1][0] for i, r in enumerate(rows) if isinstance(r, ResolvedBond)}
    covered = {i for i, d in last.items() if d <= VAL + timedelta(days=5 * 365)}
    assert 0 < len(covered) < len(last)
    for i in last:
        assert (res.status[i] == "OK") == (i in covered)
        if i not in covered:
            assert isinstance(res.errors[i], CurveDomainError)
    ok_idx = sorted(covered)[:30]
    for i in ok_idx:
        r = rows[i]
        assert res.dirty[0, i] == pytest.approx(price_scalar(r, short.curve(r.contract.spec.curve_id)).dirty, rel=1e-12)


def test_currency_mismatch_and_missing_curve_become_row_errors(world):
    cals, market, rows, port = world
    usd = compile_market(
        MarketSnapshot(
            "u",
            VAL,
            (CurveSpec("C1", "USD", QuoteType.CONTINUOUS_ZERO_RATE, ((VAL + timedelta(days=11000), F(5, 100)),)),),
        )
    )
    res = price_batch(port, usd)  # C2 and C3 missing, C1 wrong currency
    assert res.n_priced == 0
    kinds = {type(e).__name__ for e in res.errors.values()}
    assert "CurveDomainError" in kinds


def test_compiled_arrays_are_read_only_and_own_their_memory(world):
    _, _, _, port = world
    g = port.groups[0]
    for arr in (g.offsets, g.pay_ord, g.amounts, g.uniq_ord, g.inverse, g.accrued, g.notional, g.row_index):
        assert not arr.flags.writeable
        with pytest.raises(ValueError):
            arr[0] = arr[0]
    assert g.offsets[0] == 0 and g.offsets[-1] == len(g.pay_ord) == len(g.amounts) == len(g.inverse)
    assert np.all(np.diff(g.offsets) >= 1)  # no empty segments: reduceat would misbehave on them
    assert np.array_equal(g.uniq_ord[g.inverse], g.pay_ord)


def test_np_interp_clamping_is_guarded():
    from bondforge.pricing.batch import _interp_logdf

    nd, nl = np.array([0.0, 365.0, 730.0]), np.array([0.0, -0.07, -0.15])
    assert np.interp(900.0, nd, nl) == -0.15  # numpy silently clamps...
    with pytest.raises(CurveDomainError):  # ...so the engine checks the domain itself
        _interp_logdf(np.array([900.0]), nd, nl)
    with pytest.raises(CurveDomainError):
        _interp_logdf(np.array([-1.0]), nd, nl)


def test_reduceat_empty_segment_hazard_is_real_and_avoided():
    x = np.array([1.0, 2.0, 3.0, 4.0])
    assert list(np.add.reduceat(x, [0, 2, 2])) == [3.0, 3.0, 7.0]  # a repeated offset gives the NEXT element, not 0


def test_chunk_planner_is_bond_aligned_and_covers_everything():
    offs = np.array([0, 3, 4, 10, 11, 25, 26], dtype=np.int64)
    for mf in (1, 3, 5, 10, 100):
        ch = _chunks(offs, mf)
        assert ch[0][0] == 0 and ch[-1][1] == 6 and all(a < b for a, b in ch)
        assert all(ch[i][1] == ch[i + 1][0] for i in range(len(ch) - 1))
        assert all(offs[b] - offs[a] <= mf or b - a == 1 for a, b in ch)


def test_i23_concurrent_snapshots_equal_sequential(world):
    _, _, _, port = world
    markets = [compile_market(generate_market(1, level=0.05 + 0.01 * k)) for k in range(4)]
    seq = [price_batch(port, m).dirty for m in markets]
    with ThreadPoolExecutor(4) as ex:
        par = list(ex.map(lambda m: price_batch(port, m).dirty, markets))
    for a, b in zip(seq, par, strict=True):
        assert np.array_equal(a, b, equal_nan=True)


def test_i18_repeat_pricing_is_deterministic(world):
    _, market, _, port = world
    a, b = price_batch(port, market).dirty, price_batch(port, market).dirty
    assert np.array_equal(a, b, equal_nan=True)


def test_calendar_conflict_is_rejected(world):
    cals, market, rows, _ = world
    from bondforge.contract.schedule import compile_contract
    from bondforge.conventions.calendars import Calendar

    live = [r for r in rows if isinstance(r, ResolvedBond) and r.contract.spec.calendar_id == "WEEKEND_ONLY"][:2]
    other = Calendar.make("WEEKEND_ONLY", [5, 6], [VAL + timedelta(days=400)])
    c2 = compile_contract(live[1].contract.spec, other)
    from bondforge.contract.settlement import resolve_settlement

    r2 = resolve_settlement(c2, live[1].settlement)
    with pytest.raises(ValidationError, match="different calendars"):
        compile_portfolio([live[0], r2], valuation_date=VAL)
