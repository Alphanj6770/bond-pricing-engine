"""Orchestration of compile -> resolve -> price for a list of bond rows. Preserves input order."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from fractions import Fraction
from typing import Any

from bondforge.contract.schedule import CompiledContract, compile_contract
from bondforge.contract.settlement import ResolvedBond, default_settlement, resolve_settlement
from bondforge.conventions.calendars import Calendar
from bondforge.errors import BondforgeError, MaturedError, SettlementError, ValidationError
from bondforge.market.curve import CompiledMarket
from bondforge.models import BondSpec, RowFailure
from bondforge.pricing.reference import price_reference
from bondforge.pricing.scalar import price_scalar

Row = ResolvedBond | RowFailure


def compile_rows(
    rows: Sequence[BondSpec | RowFailure], calendars: Mapping[str, Calendar]
) -> list[CompiledContract | RowFailure]:
    return compile_chunk(0, rows, calendars)


def compile_chunk(
    offset: int, rows: Sequence[BondSpec | RowFailure], calendars: Mapping[str, Calendar]
) -> list[CompiledContract | RowFailure]:
    """`compile_rows` on a contiguous slice that starts at input row `offset` (row indices in errors stay global)."""
    out: list[CompiledContract | RowFailure] = []
    for i, r in enumerate(rows, start=offset):
        if isinstance(r, RowFailure):
            out.append(r)
            continue
        try:
            cal = calendars.get(r.calendar_id)
            if cal is None:
                raise ValidationError(f"unknown calendar_id {r.calendar_id!r}", bond_id=r.bond_id, field="calendar_id")
            out.append(compile_contract(r, cal))
        except BondforgeError as e:
            out.append(RowFailure(i, r.bond_id, e))
    return out


def resolve_rows(
    contracts: Sequence[CompiledContract | RowFailure],
    market: CompiledMarket,
    settlement_date: date | None = None,
    *,
    index_offset: int = 0,
) -> list[Row]:
    if settlement_date is not None and settlement_date < market.valuation_date:
        raise SettlementError(
            f"settlement date {settlement_date} is before the valuation date {market.valuation_date}",
            field="settlement_date",
        )
    out: list[Row] = []
    for i, c in enumerate(contracts, start=index_offset):
        if isinstance(c, RowFailure):
            out.append(c)
            continue
        try:
            s = settlement_date or default_settlement(c, market.valuation_date)
            out.append(resolve_settlement(c, s))
        except BondforgeError as e:
            out.append(RowFailure(i, c.spec.bond_id, e))
    return out


def _failure_dict(f: RowFailure, market: CompiledMarket, engine: str) -> dict[str, Any]:
    status = "MATURED" if isinstance(f.error, MaturedError) else "ERROR"
    return {
        "bond_id": f.bond_id,
        "status": status,
        "engine": engine,
        "snapshot_id": market.snapshot_id,
        "valuation_date": market.valuation_date.isoformat(),
        **f.error.to_dict() | {"bond_id": f.bond_id},
    }


def price_rows(
    rows: Sequence[Row], market: CompiledMarket, *, engine: str = "scalar", shift_bp: int = 0, audit: bool = False
) -> list[dict[str, Any]]:
    if engine == "batch":
        return _price_rows_batch(rows, market, shift_bp, audit)
    out: list[dict[str, Any]] = []
    shift = Fraction(shift_bp, 10_000)
    for r in rows:
        if isinstance(r, RowFailure):
            out.append(_failure_dict(r, market, engine))
            continue
        spec = r.contract.spec
        try:
            curve = market.curve(spec.curve_id)
            base = {
                "bond_id": spec.bond_id,
                "status": "OK",
                "currency": spec.currency,
                "snapshot_id": market.snapshot_id,
                "valuation_date": market.valuation_date.isoformat(),
                "settlement_date": r.settlement.isoformat(),
                "curve_id": spec.curve_id,
                "shift_bp": shift_bp,
                "warnings": [],
            }
            if engine == "reference":
                ref = price_reference(r, curve, shift)
                out.append(
                    {
                        **base,
                        "engine": "decimal50_reference",
                        "dirty_amount": str(ref.dirty),
                        "clean_amount": str(ref.clean),
                        "accrued_amount": str(ref.accrued),
                        "clean_price_per_100": str(ref.clean_per_100),
                        "dirty_price_per_100": str(ref.dirty_per_100),
                        "outstanding_notional": str(ref.notional),
                    }
                )
            elif engine == "scalar":
                p = price_scalar(r, curve, float(shift), audit)
                d = {
                    **base,
                    "engine": p.engine,
                    "dirty_amount": p.dirty,
                    "clean_amount": p.clean,
                    "accrued_amount": p.accrued,
                    "clean_price_per_100": p.clean_per_100,
                    "dirty_price_per_100": p.dirty_per_100,
                    "outstanding_notional": p.notional,
                }
                if audit:
                    d["cashflows"] = cashflow_audit(r, p)
                out.append(d)
            else:
                raise ValidationError(f"unknown engine {engine!r}", field="engine")
        except BondforgeError as e:
            out.append(_failure_dict(RowFailure(-1, spec.bond_id, e), market, engine))
    return out


def cashflow_audit(rb: ResolvedBond, priced: Any) -> list[dict[str, Any]]:
    """Every contractual period with its eligibility; eligible rows carry DF and PV."""
    c = rb.contract
    rows: list[dict[str, Any]] = []
    by_date = list(priced.cashflows)
    for i, p in enumerate(c.periods):
        row: dict[str, Any] = {
            "period": i + 1,
            "kind": p.kind,
            "accrual_start": p.accrual_start.isoformat(),
            "accrual_end": p.accrual_end.isoformat(),
            "payment_date": p.payment_date.isoformat(),
            "accrual_factor": f"{p.factor.numerator}/{p.factor.denominator}",
            "accrual_factor_decimal": float(p.factor),
            "coupon_amount": float(c.coupons[i]),
            "redemption_amount": float(c.redemption) if i == len(c.periods) - 1 else 0.0,
            "eligible": i >= rb.first_live,
        }
        if i >= rb.first_live and by_date:
            cf = by_date[i - rb.first_live]
            row.update(df=cf.df, pv=cf.pv)
        rows.append(row)
    return rows


def _price_rows_batch(rows: Sequence[Row], market: CompiledMarket, shift_bp: int, audit: bool) -> list[dict[str, Any]]:
    """Packed batch engine behind the normal `price` entry point. Output order and per-row errors match the other
    engines. Per-flow audit is not a batch output: with `audit` the cash-flow table of each priced row is produced by
    the scalar path on the same resolved bond (explicitly, and only for those rows)."""
    from bondforge.pricing.batch import compile_portfolio, price_batch

    port = compile_portfolio(rows, settlement_mode="EXPLICIT")
    res = price_batch(port, market, shifts_bp=(float(shift_bp),))
    d100, c100 = res.dirty_per_100(0), res.clean_per_100(0)
    out: list[dict[str, Any]] = []
    for i, r in enumerate(rows):
        if isinstance(r, RowFailure):
            out.append(_failure_dict(r, market, "float64_batch"))
            continue
        spec = r.contract.spec
        if res.status[i] != "OK":
            err = res.errors.get(i) or ValidationError("row was not priced", bond_id=spec.bond_id)
            out.append(_failure_dict(RowFailure(i, spec.bond_id, err), market, "float64_batch"))
            continue
        row = {
            "bond_id": spec.bond_id,
            "status": "OK",
            "currency": spec.currency,
            "snapshot_id": market.snapshot_id,
            "valuation_date": market.valuation_date.isoformat(),
            "settlement_date": r.settlement.isoformat(),
            "curve_id": spec.curve_id,
            "shift_bp": shift_bp,
            "warnings": [],
            "engine": "float64_batch",
            "dirty_amount": float(res.dirty[0, i]),
            "clean_amount": float(res.clean[0, i]),
            "accrued_amount": float(res.accrued[i]),
            "clean_price_per_100": float(c100[i]),
            "dirty_price_per_100": float(d100[i]),
            "outstanding_notional": float(res.notional[i]),
        }
        if audit:
            row["cashflows"] = cashflow_audit(r, price_scalar(r, market.curve(spec.curve_id), shift_bp / 10_000, True))
            row["cashflows_source"] = "float64_scalar (batch does not emit per-flow audit)"
        out.append(row)
    return out
