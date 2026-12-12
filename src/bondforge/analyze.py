"""Relative-value and risk report for a portfolio: model price, market quote, YTM, Z-spread, parallel and key-rate risk.

Pure orchestration over `analytics/`; no new maths lives here. Every row is reported in input order. A failure to
analyse one bond (or to solve its quote) never aborts the others: it is reported on that row with a typed error.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from bondforge.analytics.curve_risk import curve_risk
from bondforge.analytics.key_rate import key_rate_durations
from bondforge.analytics.spread import z_spread_from_clean
from bondforge.analytics.yield_risk import ytm_from_clean_price
from bondforge.contract.settlement import ResolvedBond
from bondforge.errors import BondforgeError, ValidationError
from bondforge.io import MAX_INPUT_BYTES
from bondforge.market.curve import CompiledMarket
from bondforge.models import RowFailure
from bondforge.pricing.scalar import price_scalar

QUOTE_COLUMNS = ("bond_id", "clean_price_per_100")
SUMMARY_COLS = [
    "bond_id",
    "status",
    "error_type",
    "message",
    "settlement_date",
    "curve_id",
    "model_clean_per_100",
    "market_clean_per_100",
    "market_minus_model_per_100",
    "z_spread_bp",
    "ytm",
    "modified_duration",
    "curve_duration",
    "curve_convexity",
    "curve_dv01",
    "krd_sum",
    "risk_basis",
    "quote_error",
]


def load_quotes(path: str | Path) -> dict[str, float]:
    """CSV with `bond_id,clean_price_per_100` (extra columns ignored). Strict: a duplicate bond_id, a non-numeric,
    non-finite or non-positive price is a `ValidationError` naming the line; nothing is silently skipped."""
    p = Path(path)
    try:
        if p.stat().st_size > MAX_INPUT_BYTES:
            raise ValidationError(f"quotes file {path} exceeds {MAX_INPUT_BYTES} bytes")
        with open(p, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            missing = [c for c in QUOTE_COLUMNS if c not in (reader.fieldnames or ())]
            if missing:
                raise ValidationError(f"quotes file missing columns: {missing}")
            out: dict[str, float] = {}
            for line, row in enumerate(reader, start=2):
                bid = (row["bond_id"] or "").strip()
                if not bid:
                    raise ValidationError(f"quotes line {line}: empty bond_id", field="bond_id")
                if bid in out:
                    raise ValidationError(f"quotes line {line}: duplicate bond_id {bid!r}", bond_id=bid)
                try:
                    px = float(row["clean_price_per_100"])
                except (TypeError, ValueError):
                    raise ValidationError(
                        f"quotes line {line}: clean_price_per_100 is not a number", bond_id=bid
                    ) from None
                if not (math.isfinite(px) and px > 0):
                    raise ValidationError(f"quotes line {line}: clean price must be positive and finite", bond_id=bid)
                out[bid] = px
            return out
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise ValidationError(f"cannot read quotes file {path}: {getattr(e, 'strerror', None) or e}") from e


def _row_id(r: ResolvedBond | RowFailure) -> str | None:
    return r.contract.spec.bond_id if isinstance(r, ResolvedBond) else r.bond_id


def analyze_bond(rb: ResolvedBond, market: CompiledMarket, quote: float | None) -> dict[str, Any]:
    spec = rb.contract.spec
    curve = market.curve(spec.curve_id)
    model = price_scalar(rb, curve)
    row: dict[str, Any] = {
        "bond_id": spec.bond_id,
        "status": "OK",
        "settlement_date": rb.settlement.isoformat(),
        "curve_id": spec.curve_id,
        "currency": spec.currency,
        "model_clean_per_100": model.clean_per_100,
        "model_dirty_per_100": model.dirty_per_100,
        "accrued_amount": model.accrued,
    }
    base_shift, at_market = 0.0, False
    if quote is not None:
        row["market_clean_per_100"] = quote
        row["market_minus_model_per_100"] = quote - model.clean_per_100
        try:
            zs = z_spread_from_clean(rb, curve, quote)
            base_shift, at_market = zs.z_spread, True
            row.update(z_spread_bp=zs.z_spread_bp, z_spread_convention=zs.convention)
            yr = ytm_from_clean_price(rb, quote)
            row.update(
                ytm=yr.ytm,
                ytm_convention="ACT365F_PERIODIC",
                modified_duration=yr.modified_duration,
                yield_convexity=yr.convexity,
                yield_dv01=yr.yield_dv01,
            )
        except BondforgeError as e:
            row["quote_error"] = f"{e.error_type}: {e.message}"
    # Risk is measured where the bond actually trades: at its Z-spread when quoted, otherwise on the model curve.
    row["risk_basis"] = "market (curve + Z-spread)" if at_market else "model curve"
    cr = curve_risk(rb, curve, base_shift)
    kr = key_rate_durations(rb, curve, base_shift)
    row.update(
        curve_duration=cr.curve_duration,
        curve_convexity=cr.curve_convexity,
        curve_dv01=cr.curve_dv01,
        krd_sum=kr.krd_sum,
        key_rates=[
            {"node_date": k.node_date.isoformat(), "tenor_years": k.tenor_years, "krd": k.krd, "kr_dv01": k.kr_dv01}
            for k in kr.key_rates
        ],
    )
    return row


def analyze_rows(
    rows: Sequence[ResolvedBond | RowFailure], market: CompiledMarket, quotes: dict[str, float] | None = None
) -> dict[str, Any]:
    quotes = quotes or {}
    out: list[dict[str, Any]] = []
    for r in rows:
        if isinstance(r, RowFailure):
            out.append({"bond_id": r.bond_id, "status": "ERROR", **r.error.to_dict() | {"bond_id": r.bond_id}})
            continue
        bid = r.contract.spec.bond_id
        try:
            out.append(analyze_bond(r, market, quotes.get(bid)))
        except BondforgeError as e:
            out.append({"bond_id": bid, "status": "ERROR", **e.to_dict() | {"bond_id": bid}})
    known = {_row_id(r) for r in rows}
    # Portfolio key-rate ladder: KR-DV01 summed per (curve, node). Only bonds of the same curve are added together.
    ladder: dict[str, dict[str, float]] = {}
    for row in out:
        for k in row.get("key_rates", ()):
            node = ladder.setdefault(row["curve_id"], {})
            node[k["node_date"]] = node.get(k["node_date"], 0.0) + k["kr_dv01"]
    return {
        "snapshot_id": market.snapshot_id,
        "valuation_date": market.valuation_date.isoformat(),
        "n_rows": len(out),
        "n_ok": sum(1 for r in out if r["status"] == "OK"),
        "n_quoted": sum(1 for r in out if "market_clean_per_100" in r),
        "unmatched_quotes": sorted(q for q in quotes if q not in known),
        "portfolio_kr_dv01": [
            {"curve_id": c, "node_date": d, "kr_dv01": v} for c in sorted(ladder) for d, v in sorted(ladder[c].items())
        ],
        "conventions": {
            "z_spread": "continuously compounded spread over the bond's curve, ACT/365F from settlement",
            "ytm": "ACT365F_PERIODIC (compounded at the coupon frequency)",
            "key_rates": "zero-rate bump at each curve node, log-linear DF interpolation; sum(KRD) = curve duration",
            "dv01_sign": "currency amount lost per +1 bp (positive for a long position)",
        },
        "rows": out,
    }


def write_key_rates_csv(path: Path, report: dict[str, Any]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["bond_id", "curve_id", "node_date", "tenor_years", "krd", "kr_dv01"])
        for row in report["rows"]:
            for k in row.get("key_rates", ()):
                w.writerow([row["bond_id"], row["curve_id"], k["node_date"], k["tenor_years"], k["krd"], k["kr_dv01"]])
