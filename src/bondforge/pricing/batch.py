"""Packed ragged-array batch engine.

compile_portfolio(rows) -> CompiledPortfolio   (once per settlement/contract change)
price_batch(portfolio, market, ...) -> BatchResult   (once per market snapshot / shift set)

Per group (curve_id, settlement, currency): offsets (B+1), pay_ord/amounts (M), and the unique payment
dates `uniq_ord` (U) with `inverse` (M) so each date is interpolated and exponentiated once.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

import numpy as np

from bondforge.contract.settlement import ResolvedBond
from bondforge.errors import (
    BondforgeError,
    CurveDomainError,
    MaturedError,
    NumericalError,
    ResourceLimitError,
    SettlementError,
    ValidationError,
)
from bondforge.market.curve import CompiledCurve, CompiledMarket
from bondforge.models import MAX_TOTAL_SHIFT, RowFailure

Row = ResolvedBond | RowFailure
DEFAULT_CHUNK_CELLS = 1 << 24  # ~16.8M float64 cells (~134 MB) per kernel temporary
MAX_SCENARIOS = 10_000
DEFAULT_MEMORY_BUDGET = 8 << 30  # bytes the batch kernel may allocate for ONE call (excludes the compiled portfolio)
_F8 = 8  # bytes per float64


def _ro(a: np.ndarray) -> np.ndarray:
    a = np.array(a, copy=True)  # always own the memory: later mutation of caller buffers cannot leak in
    a.setflags(write=False)
    return a


@dataclass(frozen=True)
class CompiledGroup:
    curve_id: str
    settlement: date
    currency: str
    bond_ids: tuple[str, ...]
    offsets: np.ndarray  # (B+1,) int64, strictly increasing, offsets[0]=0, offsets[-1]=M
    pay_ord: np.ndarray  # (M,) int64
    amounts: np.ndarray  # (M,) float64
    uniq_ord: np.ndarray  # (U,) int64, sorted
    inverse: np.ndarray  # (M,) int64 into uniq_ord
    accrued: np.ndarray  # (B,) float64
    notional: np.ndarray  # (B,) float64
    row_index: np.ndarray  # (B,) int64: position in the input
    last_ord: np.ndarray  # (B,) int64: last payment of each bond

    @property
    def n_bonds(self) -> int:
        return len(self.bond_ids)

    @property
    def n_flows(self) -> int:
        return int(self.offsets[-1])


@dataclass(frozen=True)
class CompiledPortfolio:
    groups: tuple[CompiledGroup, ...]
    row_status: tuple[str, ...]  # per input row: OK | MATURED | ERROR
    row_errors: tuple[tuple[int, BondforgeError], ...]  # compile-time failures
    input_count: int
    settlement_mode: Literal["AUTO", "EXPLICIT"]
    resolved_for_valuation_date: date | None

    @property
    def n_flows(self) -> int:
        return sum(g.n_flows for g in self.groups)


def compile_portfolio(
    rows: Sequence[Row],
    *,
    settlement_mode: Literal["AUTO", "EXPLICIT"] = "AUTO",
    valuation_date: date | None = None,
) -> CompiledPortfolio:
    if settlement_mode == "AUTO" and valuation_date is None:
        raise ValidationError("AUTO settlement mode needs the valuation date the rows were resolved for")
    status = ["OK"] * len(rows)
    errors: dict[int, BondforgeError] = {}
    calendars: dict[str, object] = {}
    buckets: dict[tuple[str, date, str], list[tuple[int, ResolvedBond, list[int], list[float]]]] = {}
    for i, r in enumerate(rows):
        if isinstance(r, RowFailure):
            status[i] = "MATURED" if isinstance(r.error, MaturedError) else "ERROR"
            errors[i] = r.error
            continue
        spec = r.contract.spec
        cal = r.contract.calendar
        if calendars.setdefault(spec.calendar_id, cal) != cal:
            raise ValidationError(f"contracts were compiled against different calendars named {spec.calendar_id!r}")
        ords = [d.toordinal() for d, _ in r.flows]
        amts = [float(a) for _, a in r.flows]
        if any(a > 0 and not f > 0.0 for (_, a), f in zip(r.flows, amts, strict=True)):
            status[i], errors[i] = (
                "ERROR",
                NumericalError("positive amount underflowed in float64", bond_id=spec.bond_id),
            )
            continue
        buckets.setdefault((spec.curve_id, r.settlement, spec.currency), []).append((i, r, ords, amts))

    groups: list[CompiledGroup] = []
    for (curve_id, settlement, currency), items in buckets.items():
        counts = np.array([len(o) for _, _, o, _ in items], dtype=np.int64)
        offsets = np.concatenate([[0], np.cumsum(counts)]).astype(np.int64)
        pay = np.fromiter((x for _, _, o, _ in items for x in o), dtype=np.int64, count=int(offsets[-1]))
        amt = np.fromiter((x for _, _, _, a in items for x in a), dtype=np.float64, count=int(offsets[-1]))
        uniq, inv = np.unique(pay, return_inverse=True)
        groups.append(
            CompiledGroup(
                curve_id,
                settlement,
                currency,
                tuple(rb.contract.spec.bond_id for _, rb, _, _ in items),
                _ro(offsets),
                _ro(pay),
                _ro(amt),
                _ro(uniq),
                _ro(inv.astype(np.int64)),
                _ro(np.array([float(rb.accrued) for _, rb, _, _ in items])),
                _ro(np.array([float(rb.contract.spec.notional) for _, rb, _, _ in items])),
                _ro(np.array([i for i, _, _, _ in items], dtype=np.int64)),
                _ro(np.array([o[-1] for _, _, o, _ in items], dtype=np.int64)),
            )
        )
    return CompiledPortfolio(
        tuple(groups),
        tuple(status),
        tuple(sorted(errors.items())),
        len(rows),
        settlement_mode,
        valuation_date if settlement_mode == "AUTO" else None,
    )


@dataclass
class BatchResult:
    shifts_bp: tuple[float, ...]
    dirty: np.ndarray  # (K, N) float64, NaN where the row was not priced
    accrued: np.ndarray  # (N,)
    notional: np.ndarray  # (N,)
    status: list[str]
    errors: dict[int, BondforgeError] = field(default_factory=dict)

    @property
    def clean(self) -> np.ndarray:
        return np.asarray(self.dirty - self.accrued)

    def dirty_per_100(self, k: int = 0) -> np.ndarray:
        return np.asarray(100.0 * self.dirty[k] / self.notional)

    def clean_per_100(self, k: int = 0) -> np.ndarray:
        return np.asarray(100.0 * self.clean[k] / self.notional)

    @property
    def n_priced(self) -> int:
        return sum(s == "OK" for s in self.status)


def _check_shifts(shifts_bp: Sequence[float]) -> np.ndarray:
    sh = np.asarray(shifts_bp, dtype=np.float64) / 10_000.0
    if sh.size == 0 or not np.all(np.isfinite(sh)) or np.any(np.abs(sh) > MAX_TOTAL_SHIFT):
        raise ValidationError(f"shifts must be finite with |shift| <= {MAX_TOTAL_SHIFT} (got {list(shifts_bp)} bp)")
    return sh


def _curve_arrays(curve: CompiledCurve) -> tuple[np.ndarray, np.ndarray]:
    return np.asarray(curve.node_days, dtype=np.float64), np.asarray(curve.node_logdf, dtype=np.float64)


def _interp_logdf(days: np.ndarray, node_days: np.ndarray, node_logdf: np.ndarray) -> np.ndarray:
    """Explicit domain check first: np.interp would silently clamp out-of-range inputs."""
    if days.size and (days.min() < node_days[0] or days.max() > node_days[-1]):
        raise CurveDomainError("payment date outside the curve's domain (no extrapolation)")
    return np.asarray(np.interp(days, node_days, node_logdf))


def _select_bonds(g: CompiledGroup, keep: np.ndarray) -> CompiledGroup:
    """Sub-group containing only bonds where `keep` is True (used when some bonds fail curve coverage)."""
    counts = np.diff(g.offsets)
    flow_mask = np.repeat(keep, counts)
    pay = g.pay_ord[flow_mask]
    uniq, inv = np.unique(pay, return_inverse=True)
    offs = np.concatenate([[0], np.cumsum(counts[keep])]).astype(np.int64)
    return CompiledGroup(
        g.curve_id,
        g.settlement,
        g.currency,
        tuple(b for b, k in zip(g.bond_ids, keep, strict=True) if k),
        _ro(offs),
        _ro(pay),
        _ro(g.amounts[flow_mask]),
        _ro(uniq),
        _ro(inv.astype(np.int64)),
        _ro(g.accrued[keep]),
        _ro(g.notional[keep]),
        _ro(g.row_index[keep]),
        _ro(g.last_ord[keep]),
    )


def _chunks(offsets: np.ndarray, max_flows: int) -> list[tuple[int, int]]:
    """Bond-aligned [b0, b1) ranges with at most `max_flows` flows each (a single larger bond gets its own chunk)."""
    n = len(offsets) - 1
    out, b0 = [], 0
    while b0 < n:
        b1 = int(np.searchsorted(offsets, offsets[b0] + max_flows, side="right")) - 1
        b1 = min(max(b1, b0 + 1), n)
        out.append((b0, b1))
        b0 = b1
    return out


def estimate_memory(
    portfolio: CompiledPortfolio, n_scenarios: int, chunk_cells: int = DEFAULT_CHUNK_CELLS
) -> dict[str, int]:
    """Upper-bound bytes of the large arrays one `price_batch` call allocates (float64 each). This is an ESTIMATE of the
    arrays named below, not a process cap: interpreter, input and compile-time memory are separate. Components:
    result  = K x N dirty prices (kept for the caller), plus the N accrued/notional vectors;
    curves  = the K x U log-DF exponent matrix and its exponential, for the group with the most distinct pay dates;
    kernel  = the per-chunk K x flows PV block and its reduceat temporary (bounded by `chunk_cells`)."""
    k, n = max(1, n_scenarios), portfolio.input_count
    u_max = max((len(g.uniq_ord) for g in portfolio.groups), default=0)
    flows_max = max((len(g.amounts) for g in portfolio.groups), default=0)
    chunk = min(chunk_cells, k * max(flows_max, 1))
    est = {
        "result": (k * n + 2 * n) * _F8,
        "curves": 2 * k * u_max * _F8,
        "kernel": 2 * chunk * _F8,
    }
    est["total"] = sum(est.values())
    return est


def _check_limits(portfolio: CompiledPortfolio, k: int, chunk_cells: int, max_bytes: int | None) -> None:
    if isinstance(chunk_cells, bool) or not isinstance(chunk_cells, int) or chunk_cells < 1:
        raise ValidationError(f"chunk_cells must be a positive integer, got {chunk_cells!r}", field="chunk_cells")
    if k > MAX_SCENARIOS:
        raise ResourceLimitError(f"{k} scenarios exceeds the limit of {MAX_SCENARIOS}", field="shifts_bp")
    if max_bytes is not None:
        est = estimate_memory(portfolio, k, chunk_cells)
        if est["total"] > max_bytes:
            raise ResourceLimitError(
                f"estimated {est['total'] / 2**30:.2f} GiB of batch arrays ({k} scenarios x {portfolio.input_count} "
                f"bonds; result {est['result'] / 2**30:.2f}, curves {est['curves'] / 2**30:.2f}, kernel "
                f"{est['kernel'] / 2**30:.2f}) exceeds the budget of {max_bytes / 2**30:.2f} GiB; use "
                "iter_scenario_tiles or fewer scenarios",
                field="shifts_bp",
            )


def iter_scenario_tiles(
    portfolio: CompiledPortfolio,
    market: CompiledMarket,
    shifts_bp: Sequence[float],
    *,
    tile: int = 64,
    chunk_cells: int = DEFAULT_CHUNK_CELLS,
    max_bytes: int | None = DEFAULT_MEMORY_BUDGET,
) -> Iterator[tuple[int, BatchResult]]:
    """Stream a large scenario set: yields (first scenario index, BatchResult for that tile) in order. Only one tile's
    K x N matrix and K x U exponent arrays are alive at a time, so peak memory depends on `tile`, not on the total number
    of scenarios. Each scenario is priced independently, so tile boundaries never change a value (bit-for-bit)."""
    if isinstance(tile, bool) or not isinstance(tile, int) or tile < 1:
        raise ValidationError(f"tile must be a positive integer, got {tile!r}", field="tile")
    shifts = list(shifts_bp)
    _check_shifts(shifts)
    for k0 in range(0, len(shifts), tile):
        yield (
            k0,
            price_batch(
                portfolio, market, shifts_bp=shifts[k0 : k0 + tile], chunk_cells=chunk_cells, max_bytes=max_bytes
            ),
        )


def price_batch(
    portfolio: CompiledPortfolio,
    market: CompiledMarket,
    *,
    shifts_bp: Sequence[float] = (0.0,),
    chunk_cells: int = DEFAULT_CHUNK_CELLS,
    max_bytes: int | None = DEFAULT_MEMORY_BUDGET,
) -> BatchResult:
    if portfolio.settlement_mode == "AUTO" and portfolio.resolved_for_valuation_date != market.valuation_date:
        raise SettlementError(
            f"portfolio was resolved for valuation date {portfolio.resolved_for_valuation_date}, market is valued "
            f"{market.valuation_date}; re-resolve and recompile the portfolio"
        )
    sh = _check_shifts(shifts_bp)
    K, N = len(sh), portfolio.input_count
    _check_limits(portfolio, K, chunk_cells, max_bytes)  # refuse oversize requests BEFORE allocating the K x N matrix
    val_ord = market.valuation_date.toordinal()
    dirty = np.full((K, N), np.nan)
    accrued = np.full(N, np.nan)
    notional = np.full(N, np.nan)
    status = list(portfolio.row_status)
    errors = dict(portfolio.row_errors)

    for g in portfolio.groups:
        if g.settlement < market.valuation_date:
            raise SettlementError(
                f"group settlement {g.settlement} is before the market valuation date {market.valuation_date}"
            )
        rows_g = [int(i) for i in g.row_index]
        try:
            curve = market.curve(g.curve_id)
            if curve.currency != g.currency:
                raise CurveDomainError(
                    f"bond currency {g.currency} != curve {curve.curve_id} currency {curve.currency}"
                )
        except BondforgeError as e:
            for i, b in zip(rows_g, g.bond_ids, strict=True):
                status[i], errors[i] = "ERROR", type(e)(e.message, bond_id=b, field=e.field)
            continue
        node_days, node_logdf = _curve_arrays(curve)
        last_ok = val_ord + int(node_days[-1])
        keep = g.last_ord <= last_ok
        if not keep.all():
            for i, b, k in zip(rows_g, g.bond_ids, keep, strict=True):
                if not k:
                    status[i] = "ERROR"
                    errors[i] = CurveDomainError(
                        f"curve {curve.curve_id} ends {curve.last_date}, before the bond's last payment",
                        bond_id=b,
                        field="curve_id",
                    )
            if not keep.any():
                continue
            g = _select_bonds(g, keep)
        # one K x U discount matrix per group; U is bounded by the number of distinct payment days
        uniq_days = (g.uniq_ord - val_ord).astype(np.float64)
        s_days = float(g.settlement.toordinal() - val_ord)
        ls = _interp_logdf(np.array([s_days]), node_days, node_logdf)[0]
        logdf_u = _interp_logdf(uniq_days, node_days, node_logdf)
        expo = logdf_u[None, :] - ls - sh[:, None] * ((uniq_days - s_days) / 365.0)[None, :]
        df_u = np.exp(expo)
        if not (np.all(np.isfinite(df_u)) and np.all(df_u > 0.0)):
            raise NumericalError(f"discount factors overflowed or underflowed on curve {g.curve_id}")
        max_flows = max(1, chunk_cells // K)
        for b0, b1 in _chunks(g.offsets, max_flows):
            m0, m1 = int(g.offsets[b0]), int(g.offsets[b1])
            pv = df_u[:, g.inverse[m0:m1]] * g.amounts[m0:m1][None, :]
            seg = np.add.reduceat(pv, (g.offsets[b0:b1] - m0), axis=1)
            idx = g.row_index[b0:b1]
            dirty[:, idx] = seg
            accrued[idx] = g.accrued[b0:b1]
            notional[idx] = g.notional[b0:b1]
    ok = np.isfinite(dirty).all(axis=0)
    for i in range(N):
        if status[i] == "OK" and not ok[i]:
            status[i], errors[i] = "ERROR", NumericalError("non-finite batch price", field="price")
    return BatchResult(tuple(float(x) for x in shifts_bp), dirty, accrued, notional, status, errors)


def price_packed_scalar(
    portfolio: CompiledPortfolio, market: CompiledMarket, *, shifts_bp: Sequence[float] = (0.0,)
) -> BatchResult:
    """Baseline: plain Python, one flow at a time, from the SAME packed arrays and curve objects as `price_batch`.

    Per-group curve lookup, currency and coverage failures are reported per row exactly as `price_batch` does, so the
    two are comparable on mixed-validity portfolios, not just on valid input."""
    if portfolio.settlement_mode == "AUTO" and portfolio.resolved_for_valuation_date != market.valuation_date:
        raise SettlementError("portfolio resolved for a different valuation date; recompile")
    sh = _check_shifts(shifts_bp)
    K, N = len(sh), portfolio.input_count
    val_ord = market.valuation_date.toordinal()
    dirty = np.full((K, N), np.nan)
    accrued = np.full(N, np.nan)
    notional = np.full(N, np.nan)
    status = list(portfolio.row_status)
    errors = dict(portfolio.row_errors)
    import bisect

    for g in portfolio.groups:
        try:
            curve = market.curve(g.curve_id)
            if curve.currency != g.currency:
                raise CurveDomainError(
                    f"bond currency {g.currency} != curve {curve.curve_id} currency {curve.currency}"
                )
        except BondforgeError as e:
            for ri, bid in zip(g.row_index, g.bond_ids, strict=True):
                status[int(ri)], errors[int(ri)] = "ERROR", type(e)(e.message, bond_id=bid, field=e.field)
            continue
        days, logs = curve.node_days, curve.node_logdf

        def logdf(n: int, days: tuple[int, ...] = days, logs: tuple[float, ...] = logs) -> float:
            if n < 0 or n > days[-1]:
                raise CurveDomainError("payment date outside the curve's domain")
            j = bisect.bisect_right(days, n) - 1
            if j == len(days) - 1:
                return logs[j]
            w = (n - days[j]) / (days[j + 1] - days[j])
            return (1 - w) * logs[j] + w * logs[j + 1]

        s_n = g.settlement.toordinal() - val_ord
        ls = logdf(s_n)
        pay = g.pay_ord.tolist()
        amt = g.amounts.tolist()
        offs = g.offsets.tolist()
        for b in range(g.n_bonds):
            i = int(g.row_index[b])
            try:
                for k in range(K):
                    pvs = []
                    for m in range(offs[b], offs[b + 1]):
                        n = pay[m] - val_ord
                        pvs.append(amt[m] * math.exp(logdf(n) - ls - float(sh[k]) * ((n - s_n) / 365.0)))
                    dirty[k, i] = math.fsum(pvs)
                accrued[i] = g.accrued[b]
                notional[i] = g.notional[b]
            except BondforgeError as e:
                status[i], errors[i] = "ERROR", e
    return BatchResult(tuple(float(x) for x in shifts_bp), dirty, accrued, notional, status, errors)
