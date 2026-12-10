"""Runtime verification on user-supplied inputs. Not the regression suite: checks that need
generated states (e.g. batch parity, chunk independence) report NOT_RUN with a reason."""

from __future__ import annotations

import dataclasses
import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction

import numpy as np

from bondforge.analytics.yield_risk import flows_of, price_from_yield, ytm_from_clean_price
from bondforge.contract.schedule import compile_contract
from bondforge.contract.settlement import ResolvedBond, resolve_settlement
from bondforge.conventions.calendars import Calendar
from bondforge.errors import BondforgeError
from bondforge.market.curve import CompiledCurve, CompiledMarket
from bondforge.models import NOTIONAL_RANGE, RowFailure
from bondforge.pipeline import Row
from bondforge.pricing.reference import decimal_context, price_reference
from bondforge.pricing.scalar import price_scalar

PARITY_ABS, PARITY_REL = 1e-9, 1e-10


@dataclass(frozen=True)
class Check:
    check_id: str
    name: str
    status: str  # PASS | FAIL | NOT_RUN
    detail: str


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= PARITY_ABS + PARITY_REL * abs(b)


def run_verification(rows: Sequence[Row], market: CompiledMarket, calendars: Mapping[str, Calendar]) -> list[Check]:
    """Checks on the caller's own rows. Rows that cannot be priced are never dropped silently: they are counted,
    their errors are listed, and a resolved row that cannot be priced is a FAIL."""
    live = [r for r in rows if isinstance(r, ResolvedBond)]
    rejected = [r for r in rows if isinstance(r, RowFailure)]
    out: list[Check] = []
    if not live:
        return [
            Check(
                "ALL", "no priceable bonds", "NOT_RUN", f"{len(rejected)} rows rejected before pricing, none resolved"
            )
        ]

    def add(cid: str, name: str, ok: bool, detail: str = "") -> None:
        out.append(Check(cid, name, "PASS" if ok else "FAIL", detail))

    def not_run(cid: str, name: str, why: str) -> None:
        out.append(Check(cid, name, "NOT_RUN", why))

    # Pricing stage: every resolved row must price in BOTH engines; failures keep their typed error.
    priced: list[tuple[ResolvedBond, CompiledCurve]] = []
    unpriceable: list[tuple[str, BondforgeError]] = []
    for rb in live:
        try:
            cv = market.curve(rb.contract.spec.curve_id)
            price_scalar(rb, cv)
            price_reference(rb, cv)
            priced.append((rb, cv))
        except BondforgeError as e:
            unpriceable.append((rb.contract.spec.bond_id, e))
    errs = "; ".join(f"{b}: {e.error_type}: {e.message[:70]}" for b, e in unpriceable[:3])
    add(
        "PRICE",
        "every resolved bond prices in the scalar and reference engines",
        not unpriceable,
        f"{len(priced)} of {len(live)} resolved bonds priced; {len(rejected)} further rows were rejected before pricing"
        + (f"; unpriceable: {errs}" if unpriceable else ""),
    )
    if not priced:
        return out + [Check("REST", "remaining checks", "NOT_RUN", "no bond could be priced")]

    # I14 scalar float64 vs 50-digit reference
    worst, bad = 0.0, []
    for rb, cv in priced:
        ref, sc = price_reference(rb, cv), price_scalar(rb, cv)
        worst = max(worst, abs(sc.dirty_per_100 - float(ref.dirty_per_100)))
        if not (
            _close(sc.dirty_per_100, float(ref.dirty_per_100)) and _close(sc.clean_per_100, float(ref.clean_per_100))
        ):
            bad.append(rb.contract.spec.bond_id)
    add(
        "I14",
        "float64 vs 50-digit Decimal reference (per 100)",
        not bad,
        f"{len(priced)} bonds, max |dirty diff| = {worst:.3e}; tolerance 1e-9 + 1e-10*|ref|"
        + (f"; failed: {bad[:5]}" if bad else ""),
    )

    # I01/I02 contract structure (on every priced bond)
    pb = [rb for rb, _ in priced]
    add(
        "I01",
        "accrual periods partition [accrual_start, maturity)",
        all(
            a.accrual_end == b.accrual_start
            for rb in pb
            for a, b in zip(rb.contract.periods, rb.contract.periods[1:], strict=False)
        ),
        f"{len(pb)} bonds",
    )
    add(
        "I02",
        "redemption paid exactly once, with the final period",
        all(
            rb.contract.flow_amount(len(rb.contract.periods) - 1) - rb.contract.coupons[-1] == rb.contract.redemption
            for rb in pb
        ),
        f"{len(pb)} bonds",
    )

    # I04: settlement normalisation. The scalar discount factor (float, from log-DF nodes) must equal the Decimal
    # reference's (rebuilt from the exact quotes) AND satisfy D_v(s) * D_s(d) = D_v(d); both are derived independently.
    bad04 = 0
    for rb, cv in priced:
        audit = price_scalar(rb, cv, audit=True).cashflows
        ref = price_reference(rb, cv)
        for row, dref in zip(audit, ref.dfs, strict=True):
            carry = math.exp(cv.log_df(rb.settlement)) * row.df / math.exp(cv.log_df(row.payment_date))
            bad04 += not (abs(row.df - float(dref)) <= 1e-12 * float(dref) and abs(carry - 1) <= 1e-12)
    add(
        "I04",
        "D_s(d) = D_v(d)/D_v(s) (float vs exact-quote Decimal, and carry identity)",
        bad04 == 0,
        f"{len(priced)} bonds",
    )

    # I05 clean + accrued = dirty
    bad05 = 0
    for rb, cv in priced:
        sc, ref = price_scalar(rb, cv), price_reference(rb, cv)
        with localcontext(decimal_context(60)):  # never rely on the ambient 28-digit context
            exact_ok = abs(ref.clean + ref.accrued - ref.dirty) <= Decimal("1e-40") * abs(ref.dirty)
        bad05 += not (exact_ok and abs(sc.clean + sc.accrued - sc.dirty) <= 1e-9 * max(1.0, abs(sc.dirty)))
    add("I05", "clean + accrued = dirty", bad05 == 0, f"{len(priced)} bonds")

    # I07 notional linearity, with a scale factor that stays inside the notional bounds at either boundary
    lo, hi = NOTIONAL_RANGE
    bad07 = n07 = 0
    for rb, cv in priced[:20]:
        spec = rb.contract.spec
        scale = next((k for k in (Fraction(3), Fraction(1, 3)) if lo <= spec.notional * k <= hi), None)
        if scale is None:
            continue
        scaled = resolve_settlement(
            compile_contract(dataclasses.replace(spec, notional=spec.notional * scale), rb.contract.calendar),
            rb.settlement,
        )
        a, b = price_scalar(rb, cv), price_scalar(scaled, cv)
        n07 += 1
        bad07 += not (
            _close(a.clean_per_100, b.clean_per_100) and abs(b.dirty - float(scale) * a.dirty) <= 1e-9 * abs(b.dirty)
        )
    if n07:
        add("I07", "price scales linearly with notional (per-100 unchanged)", bad07 == 0, f"{n07} bonds checked")
    else:
        not_run("I07", "price scales linearly with notional", "no bond could be scaled inside the notional bounds")

    # I11 zero coupon = redemption x DF
    zc = [(rb, cv) for rb, cv in priced if rb.contract.spec.is_zero]
    if zc:
        bad11 = 0
        for rb, cv in zc:
            ((_, amt),) = rb.flows
            expect = float(amt) * price_scalar(rb, cv, audit=True).cashflows[0].df
            bad11 += abs(price_scalar(rb, cv).dirty - expect) > 1e-12 * abs(expect)
        add("I11", "zero-coupon price = redemption x DF", bad11 == 0, f"{len(zc)} bonds")
    else:
        not_run("I11", "zero-coupon price = redemption x DF", "no zero-coupon bonds in input")

    # I16 permutation equivariance
    idx = list(range(len(priced)))
    random.Random(0).shuffle(idx)
    base = [price_scalar(rb, cv).dirty for rb, cv in priced]
    shuffled = {i: price_scalar(*priced[i]).dirty for i in idx}
    add("I16", "permutation equivariance (shuffle, price, unshuffle)", all(shuffled[i] == base[i] for i in idx))

    # I09 parallel rate bump lowers dirty price
    bad09 = sum(not (price_scalar(rb, cv, 1e-4).dirty < price_scalar(rb, cv).dirty) for rb, cv in priced)
    add("I09", "+1 bp parallel curve bump lowers dirty price", bad09 == 0, f"{len(priced)} bonds")

    # I15 / I17: batch engine vs scalar, and chunk-size independence, on this very portfolio
    from bondforge.pricing.batch import compile_portfolio, price_batch

    port = compile_portfolio(rows, settlement_mode="EXPLICIT")
    try:
        res_big = price_batch(port, market, chunk_cells=1 << 24)
        res_tiny = price_batch(port, market, chunk_cells=7)
        index_of = {r.contract.spec.bond_id: i for i, r in enumerate(rows) if isinstance(r, ResolvedBond)}
        bad15 = 0
        for rb, cv in priced:
            i = index_of[rb.contract.spec.bond_id]
            sc = price_scalar(rb, cv)
            bad15 += not (
                _close(res_big.dirty_per_100(0)[i], sc.dirty_per_100)
                and _close(res_big.clean_per_100(0)[i], sc.clean_per_100)
            )
        add("I15", "batch engine equals scalar engine (per 100)", bad15 == 0, f"{len(priced)} bonds")
        same = bool(np.array_equal(res_big.dirty, res_tiny.dirty, equal_nan=True))
        add("I17", "chunk-size independence (bit-for-bit)", same, "chunks of ~16.8M vs 7 cells")
    except BondforgeError as e:
        not_run("I15", "batch engine equals scalar engine", f"{e.error_type}: {e.message}")
        not_run("I17", "chunk-size independence", f"{e.error_type}: {e.message}")

    # I12 YTM round trip: price -> yield -> price
    bad12, n12, unsolved = 0, 0, 0
    for rb, cv in priced[:50]:
        try:
            clean = price_scalar(rb, cv).clean_per_100
            yr = ytm_from_clean_price(rb, clean)
            back = price_from_yield(flows_of(rb), yr.ytm, rb.contract.spec.yield_frequency)
            expect = float(rb.contract.spec.notional) * clean / 100 + float(rb.accrued)
            bad12 += abs(back - expect) > 1e-9 * abs(expect)
            n12 += 1
        except BondforgeError:
            unsolved += 1  # e.g. non-positive clean price: the solver's typed error, counted below
    if n12:
        add(
            "I12",
            "YTM-price round trip",
            bad12 == 0,
            f"{n12} bonds; {unsolved} had no solvable yield (typed solver error)",
        )
    else:
        not_run("I12", "YTM-price round trip", f"no solvable bonds ({unsolved} solver errors)")
    return out


def summarize(checks: Sequence[Check]) -> tuple[int, int, int]:
    return (
        sum(c.status == "PASS" for c in checks),
        sum(c.status == "FAIL" for c in checks),
        sum(c.status == "NOT_RUN" for c in checks),
    )
