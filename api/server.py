"""Thin ThreadingHTTPServer wrapper exposing bondforge library functions as JSON endpoints."""

from __future__ import annotations

import email.parser
import email.policy
import json
import math
import os
import sys
import tempfile
import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from bondforge.analytics.curve_risk import curve_risk
from bondforge.analytics.yield_risk import ytm_from_clean_price
from bondforge.contract.settlement import ResolvedBond
from bondforge.conventions.calendars import Calendar
from bondforge.conventions.daycount import year_fraction
from bondforge.demo import elasticity_report
from bondforge.errors import BondforgeError, MaturedError, SettlementError, ValidationError
from bondforge.explain import explain_bond
from bondforge.io import loads_strict, parse_bonds, parse_calendars, parse_date, parse_market
from bondforge.market.curve import CompiledCurve, CompiledMarket, compile_market
from bondforge.models import RowFailure
from bondforge.pipeline import Row, cashflow_audit, compile_rows, price_rows, resolve_rows
from bondforge.pricing.batch import CompiledPortfolio, compile_portfolio, price_batch
from bondforge.pricing.reference import price_reference
from bondforge.pricing.scalar import price_scalar
from bondforge.verify import run_verification, verification_report

ROOT_DIR = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT_DIR / "sample_data"
RESULTS_DIR = ROOT_DIR / "results"

MAX_UPLOAD_BYTES = 64 * 1024 * 1024
MAX_SESSION_BONDS = 100_000
MAX_SCENARIO_ROWS = 1_000_000
MAX_SESSIONS = 8


@dataclass
class SessionState:
    session_id: str
    market: CompiledMarket
    calendars: dict[str, Calendar]
    contracts: list[Any]
    resolved: list[Row]
    portfolio: CompiledPortfolio
    demand_csv: str | None
    parse_failures: list[dict[str, Any]]
    demand_rows: int | None


_SESSIONS_LOCK = threading.Lock()
_SESSIONS: OrderedDict[str, SessionState] = OrderedDict()


def _store_session(state: SessionState) -> None:
    with _SESSIONS_LOCK:
        _SESSIONS[state.session_id] = state
        _SESSIONS.move_to_end(state.session_id)
        while len(_SESSIONS) > MAX_SESSIONS:
            _SESSIONS.popitem(last=False)


def _get_session(session_id: object) -> SessionState:
    if not isinstance(session_id, str) or not session_id:
        raise ValidationError("session must be a non-empty string", field="session")
    with _SESSIONS_LOCK:
        sess = _SESSIONS.get(session_id)
        if sess is None:
            raise _SessionNotFound(f"unknown or expired session {session_id!r}; reload data")
        _SESSIONS.move_to_end(session_id)
        return sess


def _json_loads_strict(raw: bytes | str) -> Any:
    """Same strict decoder as the CLI: bounded numbers, exact lexemes, no duplicate keys or NaN, typed errors."""
    return loads_strict(raw)


def _fr_str(x: Fraction) -> str:
    return f"{x.numerator}/{x.denominator}" if x.denominator != 1 else str(x.numerator)


def _curve_summary(cv: CompiledCurve) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    for d_days, q_val, ldf in zip(cv.node_days, cv.node_values, cv.node_logdf, strict=True):
        d_obj = date.fromordinal(cv.valuation_date.toordinal() + d_days)
        yrs = d_days / 365.0
        df = math.exp(ldf)
        zr = (-ldf / yrs) if yrs > 0 else 0.0
        nodes.append(
            {
                "date": d_obj.isoformat(),
                "days": d_days,
                "years": yrs,
                "df": df,
                "zero_rate": zr,
                "is_node": True,
                "quote_raw": "anchor DF=1" if q_val is None else str(q_val),
            }
        )
    if len(nodes) > 1:
        nodes[0]["zero_rate"] = nodes[1]["zero_rate"]

    sampled: list[dict[str, Any]] = []
    for idx in range(len(cv.node_days) - 1):
        d0, d1 = cv.node_days[idx], cv.node_days[idx + 1]
        l0, l1 = cv.node_logdf[idx], cv.node_logdf[idx + 1]
        steps = 10
        for s in range(steps):
            w = s / steps
            days = round(d0 + w * (d1 - d0))
            d_obj = date.fromordinal(cv.valuation_date.toordinal() + days)
            yrs = days / 365.0
            ldf = (1.0 - w) * l0 + w * l1
            df = math.exp(ldf)
            zr = (-ldf / yrs) if yrs > 0 else nodes[0]["zero_rate"]
            sampled.append(
                {
                    "date": d_obj.isoformat(),
                    "days": days,
                    "years": yrs,
                    "df": df,
                    "zero_rate": zr,
                    "is_node": s == 0,
                }
            )
    if nodes:
        sampled.append({k: v for k, v in nodes[-1].items() if k != "quote_raw"})

    return {
        "curve_id": cv.curve_id,
        "currency": cv.currency,
        "valuation_date": cv.valuation_date.isoformat(),
        "quote_type": cv.quote_type.value,
        "last_date": cv.last_date.isoformat(),
        "nodes": nodes,
        "sampled": sampled,
    }


def _compile_and_store(
    bonds_obj: Any,
    calendars_obj: Any,
    market_obj: Any,
    demand_csv: str | None,
) -> dict[str, Any]:
    if isinstance(bonds_obj, dict) and isinstance(bonds_obj.get("bonds"), list):
        if len(bonds_obj["bonds"]) > MAX_SESSION_BONDS:
            raise ValidationError(f"portfolio exceeds {MAX_SESSION_BONDS:,} bonds", field="bonds")
    parsed_bonds = parse_bonds(bonds_obj)
    calendars = parse_calendars(calendars_obj)
    market_snap = parse_market(market_obj)
    market = compile_market(market_snap)
    contracts = compile_rows(parsed_bonds, calendars)
    resolved = resolve_rows(contracts, market)
    portfolio = compile_portfolio(resolved, settlement_mode="EXPLICIT")

    parse_failures: list[dict[str, Any]] = []
    for idx, r in enumerate(resolved):
        if isinstance(r, RowFailure):
            d = r.error.to_dict()
            parse_failures.append(
                {
                    "index": idx,
                    "bond_id": r.bond_id,
                    "error_type": d["error_type"],
                    "message": d["message"],
                    "field": d["field"],
                }
            )

    demand_rows: int | None = None
    if demand_csv is not None:
        lines = [ln for ln in demand_csv.splitlines() if ln.strip()]
        demand_rows = max(0, len(lines) - 1)

    session_id = uuid.uuid4().hex[:16]
    state = SessionState(
        session_id=session_id,
        market=market,
        calendars=calendars,
        contracts=contracts,
        resolved=resolved,
        portfolio=portfolio,
        demand_csv=demand_csv,
        parse_failures=parse_failures,
        demand_rows=demand_rows,
    )
    _store_session(state)

    n_parsed_fail = sum(1 for r in parsed_bonds if isinstance(r, RowFailure))
    n_compiled_ok = sum(1 for r in contracts if not isinstance(r, RowFailure))
    n_resolved_ok = sum(1 for r in resolved if isinstance(r, ResolvedBond))
    return {
        "session_id": session_id,
        "snapshot_id": market.snapshot_id,
        "valuation_date": market.valuation_date.isoformat(),
        "counts": {
            "bonds_input": len(parsed_bonds),
            "bonds_compiled": n_compiled_ok,
            "bonds_resolved": n_resolved_ok,
            "parse_failures": n_parsed_fail,
            "compile_failures": (len(parsed_bonds) - n_parsed_fail) - n_compiled_ok,
            "resolve_failures": n_compiled_ok - n_resolved_ok,
            "curves": len(market.curves),
            "calendars": len(calendars),
            "demand_rows": demand_rows,
        },
        "parse_failures": parse_failures,
        "has_demand": demand_csv is not None,
    }


def _failure_dict(f: RowFailure, market: CompiledMarket, engine: str) -> dict[str, Any]:
    status = "MATURED" if isinstance(f.error, MaturedError) else "ERROR"
    return {
        "bond_id": f.bond_id,
        "status": status,
        "engine": engine,
        "snapshot_id": market.snapshot_id,
        "valuation_date": market.valuation_date.isoformat(),
        **(f.error.to_dict() | {"bond_id": f.bond_id}),
    }


class _PayloadTooLarge(Exception):
    """Upload exceeds configured MAX_UPLOAD_BYTES."""

    def __init__(self, err: ValidationError) -> None:
        super().__init__(err.message)
        self.err = err


class _SessionNotFound(Exception):
    """Session id is unknown or was evicted."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.payload = {
            "error_type": "SessionNotFoundError",
            "message": message,
            "bond_id": None,
            "field": "session",
        }


def _effective_resolved(sess: SessionState, s_date_raw: Any) -> list[Row]:
    if s_date_raw is None or s_date_raw == "":
        return sess.resolved
    s_date = parse_date(s_date_raw, "settlement_date")
    return resolve_rows(sess.contracts, sess.market, settlement_date=s_date)


def _shifted_market(market: CompiledMarket, shift_bp: int) -> CompiledMarket:
    if shift_bp == 0:
        return market
    delta = shift_bp / 10_000.0
    shifted_curves: list[CompiledCurve] = []
    for cv in market.curves:
        new_logdf = tuple(ldf - delta * (d / 365.0) for d, ldf in zip(cv.node_days, cv.node_logdf, strict=True))
        shifted_curves.append(
            CompiledCurve(
                cv.curve_id,
                cv.currency,
                cv.valuation_date,
                cv.quote_type,
                cv.node_days,
                cv.node_values,
                new_logdf,
            )
        )
    return CompiledMarket(market.snapshot_id, market.valuation_date, tuple(shifted_curves))


def _normalize_engine(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ValidationError(f"unknown engine {raw!r}", field="engine")
    mapping = {
        "scalar": "scalar",
        "float64_scalar": "scalar",
        "batch": "batch",
        "float64_batch": "batch",
        "reference": "reference",
        "decimal50_reference": "reference",
    }
    norm = mapping.get(raw)
    if norm is None:
        raise ValidationError(f"unknown engine {raw!r}", field="engine")
    return norm


def _validate_shift_bp(val: Any, field: str = "shift_bp") -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValidationError(f"{field} must be an integer, got {val!r}", field=field)
    if abs(val) > 10_000:
        raise ValidationError(f"{field} {val} exceeds +/-10,000 bp domain", field=field)
    return val


def _scenario_shifts(raw: Any, bond_count: int) -> list[int]:
    if not isinstance(raw, list) or not raw:
        raise ValidationError("shifts_bp must be a non-empty list of integers", field="shifts_bp")
    if len(raw) * max(1, bond_count) > MAX_SCENARIO_ROWS:
        raise ValidationError(f"scenario request exceeds {MAX_SCENARIO_ROWS:,} bond-shift pairs", field="shifts_bp")
    return [_validate_shift_bp(x, "shifts_bp") for x in raw]


def _price_from_compiled(
    sess: SessionState,
    shifts_bp: tuple[int, ...],
    resolved: list[Row] | None = None,
    portfolio: CompiledPortfolio | None = None,
) -> list[list[dict[str, Any]]]:
    eff_resolved = sess.resolved if resolved is None else resolved
    eff_port = sess.portfolio if portfolio is None else portfolio
    res = price_batch(eff_port, sess.market, shifts_bp=tuple(float(x) for x in shifts_bp))
    out_all: list[list[dict[str, Any]]] = []
    for k, sbp in enumerate(shifts_bp):
        d100, c100 = res.dirty_per_100(k), res.clean_per_100(k)
        out: list[dict[str, Any]] = []
        for i, r in enumerate(eff_resolved):
            if isinstance(r, RowFailure):
                out.append(_failure_dict(r, sess.market, "float64_batch"))
                continue
            spec = r.contract.spec
            if res.status[i] != "OK":
                err = res.errors.get(i) or ValidationError("row was not priced", bond_id=spec.bond_id)
                out.append(_failure_dict(RowFailure(i, spec.bond_id, err), sess.market, "float64_batch"))
                continue
            out.append(
                {
                    "bond_id": spec.bond_id,
                    "status": "OK",
                    "currency": spec.currency,
                    "snapshot_id": sess.market.snapshot_id,
                    "valuation_date": sess.market.valuation_date.isoformat(),
                    "settlement_date": r.settlement.isoformat(),
                    "curve_id": spec.curve_id,
                    "shift_bp": sbp,
                    "warnings": [],
                    "engine": "float64_batch",
                    "dirty_amount": float(res.dirty[k, i]),
                    "clean_amount": float(res.clean[k, i]),
                    "accrued_amount": float(res.accrued[i]),
                    "clean_price_per_100": float(c100[i]),
                    "dirty_price_per_100": float(d100[i]),
                    "outstanding_notional": float(res.notional[i]),
                }
            )
        out_all.append(out)
    return out_all


def _structured_explain(rb: ResolvedBond, curve: CompiledCurve, shift_bp: int = 0) -> dict[str, Any]:
    c, s = rb.contract, rb.contract.spec
    shift_f = Fraction(shift_bp, 10_000)
    shift = float(shift_f)
    pr = price_scalar(rb, curve, shift=shift, audit=True)
    ref = price_reference(rb, curve, shift=shift_f)
    periods = cashflow_audit(rb, pr)
    for i, row in enumerate(periods):
        p = c.periods[i]
        if p.refs and p.kind != "REGULAR":
            row["icma_refs"] = [[u.isoformat(), v.isoformat()] for u, v in p.refs]
        if row["eligible"]:
            row["dv_d"] = math.exp(curve.log_df(p.payment_date) - shift * curve.time(p.payment_date))

    cur = c.periods[rb.first_live]
    yf_str: str | None = None
    yf_dec: float | None = None
    icma_refs: list[dict[str, Any]] = []
    if not s.is_zero:
        assert s.day_count is not None
        yf = year_fraction(s.day_count, cur.accrual_start, rb.settlement, refs=cur.refs, freq=s.frequency)
        yf_str = _fr_str(yf)
        yf_dec = float(yf)
        if s.day_count == "ACT_ACT_ICMA":
            assert s.frequency is not None
            for u, v in cur.refs:
                lo, hi = max(u, cur.accrual_start), min(v, rb.settlement)
                days = max(0, (hi - lo).days)
                if days:
                    pdays = (v - u).days
                    icma_refs.append(
                        {
                            "start": u.isoformat(),
                            "end": v.isoformat(),
                            "days": days,
                            "freq": s.frequency,
                            "period_days": pdays,
                            "fraction": _fr_str(Fraction(days, s.frequency * pdays)),
                        }
                    )

    log_dv_s = curve.log_df(rb.settlement) - shift * curve.time(rb.settlement)
    dv_s = math.exp(log_dv_s)
    return {
        "bond_id": s.bond_id,
        "snapshot_id": "",
        "valuation_date": curve.valuation_date.isoformat(),
        "settlement_date": rb.settlement.isoformat(),
        "shift_bp": shift_bp,
        "currency": s.currency,
        "instrument_type": s.instrument_type.value,
        "notional": float(s.notional),
        "coupon_rate": None if s.is_zero else float(s.coupon_rate),
        "coupon_frequency": s.frequency,
        "day_count": s.day_count,
        "end_of_month": s.end_of_month,
        "first_coupon_date": s.first_coupon_date.isoformat() if s.first_coupon_date else None,
        "accrual_start": s.accrual_start.isoformat(),
        "maturity": s.maturity.isoformat(),
        "redemption_percent": float(s.redemption_percent),
        "calendar_id": s.calendar_id,
        "payment_convention": s.payment_convention.value,
        "curve_id": curve.curve_id,
        "quote_type": curve.quote_type.value,
        "accrued_amount": float(rb.accrued),
        "accrued_year_fraction": yf_str,
        "accrued_year_fraction_decimal": yf_dec,
        "icma_accrual_refs": icma_refs,
        "dv_s": dv_s,
        "log_dv_s": log_dv_s,
        "dirty_amount": pr.dirty,
        "clean_amount": pr.clean,
        "dirty_per_100": pr.dirty_per_100,
        "clean_per_100": pr.clean_per_100,
        "ref_dirty_per_100": str(ref.dirty_per_100),
        "ref_clean_per_100": str(ref.clean_per_100),
        "float_vs_ref_dirty_diff": abs(pr.dirty_per_100 - float(ref.dirty_per_100)),
        "periods": periods,
    }


def _parse_multipart(content_type: str, body: bytes) -> dict[str, str]:
    header_bytes = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1")
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(header_bytes + body)
    if not msg.is_multipart():
        raise ValidationError("invalid multipart/form-data payload")
    parts: dict[str, str] = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="Content-Disposition")
        if isinstance(name, str):
            payload = part.get_payload(decode=True)
            if isinstance(payload, (bytes, bytearray)):
                if name in parts:
                    raise ValidationError(f"duplicate multipart field {name!r}", field=name)
                try:
                    parts[name] = payload.decode("utf-8")
                except UnicodeDecodeError:
                    raise ValidationError(f"{name} must be UTF-8 encoded", field=name) from None
    return parts


class BondforgeHandler(BaseHTTPRequestHandler):
    server_version = "bondforge-api/0.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Never log request bodies or term sheets; emit minimal access trace only.
        return

    def _send_cors(self) -> None:
        origin = os.environ.get("BONDFORGE_CORS_ORIGIN", "http://localhost:5173")
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self._send_cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_error_obj(self, err: BondforgeError, status: int | None = None) -> None:
        code = status
        if code is None:
            code = HTTPStatus.CONFLICT if isinstance(err, SettlementError) else HTTPStatus.UNPROCESSABLE_ENTITY
        self._send_json(int(code), err.to_dict())

    def _read_body(self) -> bytes:
        cl = self.headers.get("Content-Length")
        if cl is None:
            raise ValidationError("Content-Length header is required")
        try:
            length = int(cl)
        except ValueError:
            raise ValidationError("invalid Content-Length header") from None
        if length < 0:
            raise ValidationError("invalid negative Content-Length header")
        if length > MAX_UPLOAD_BYTES:
            raise _PayloadTooLarge(
                ValidationError(
                    f"upload size {length} bytes exceeds limit {MAX_UPLOAD_BYTES} bytes (4 GB / 100k bond memory guard)"
                )
            )
        return self.rfile.read(length)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors()
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        try:
            if path == "/api/health":
                with _SESSIONS_LOCK:
                    n_sess = len(_SESSIONS)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "active_sessions": n_sess,
                        "max_sessions": MAX_SESSIONS,
                        "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
                    },
                )
                return

            if path == "/api/curve":
                sess = _get_session(qs.get("session", [None])[0])
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "snapshot_id": sess.market.snapshot_id,
                        "valuation_date": sess.market.valuation_date.isoformat(),
                        "curves": [_curve_summary(cv) for cv in sess.market.curves],
                    },
                )
                return

            if path.startswith("/api/explain/"):
                bond_id = unquote(path.removeprefix("/api/explain/"))
                sess = _get_session(qs.get("session", [None])[0])
                s_date_raw = qs.get("settlement_date", [None])[0]
                shift_raw = qs.get("shift_bp", ["0"])[0]
                try:
                    shift_val = int(shift_raw)
                except ValueError:
                    raise ValidationError(f"shift_bp must be an integer, got {shift_raw!r}", field="shift_bp") from None
                shift_bp = _validate_shift_bp(shift_val, "shift_bp")
                eff_rows = _effective_resolved(sess, s_date_raw)

                rb = next(
                    (r for r in eff_rows if isinstance(r, ResolvedBond) and r.contract.spec.bond_id == bond_id),
                    None,
                )
                if rb is None:
                    failed = next(
                        (r for r in eff_rows if isinstance(r, RowFailure) and r.bond_id == bond_id),
                        None,
                    )
                    if failed is not None:
                        raise failed.error
                    raise ValidationError(f"bond_id {bond_id!r} not found in session", bond_id=bond_id, field="bond_id")
                curve = sess.market.curve(rb.contract.spec.curve_id)
                structured = _structured_explain(rb, curve, shift_bp=shift_bp)
                structured["snapshot_id"] = sess.market.snapshot_id
                if shift_bp == 0:
                    text = explain_bond(rb, curve)
                else:
                    base_lines = explain_bond(rb, curve).split("\nDISCOUNTING")[0]
                    disc_lines = [
                        f"\nDISCOUNTING (shift {shift_bp:+d} bp)   D_v(s) = exp({structured['log_dv_s']:.10f}) = {structured['dv_s']:.10f}   (D_s(d) = D_v(d)/D_v(s))",
                        "   payment_date      amount          D_v(d)        D_s(d)          PV",
                    ]
                    for p in structured["periods"]:
                        if p["eligible"]:
                            amt = p["coupon_amount"] + p["redemption_amount"]
                            disc_lines.append(
                                f"   {p['payment_date']}  {amt:>16,.4f}  {p['dv_d']:.10f}  {p['df']:.10f}  {p['pv']:>16,.6f}"
                            )
                    disc_lines.append(f"\nPRICE   dirty = sum of PVs = {structured['dirty_amount']:,.6f}")
                    disc_lines.append(
                        f"        clean = dirty - accrued = {structured['dirty_amount']:,.6f} - {structured['accrued_amount']:,.6f} = {structured['clean_amount']:,.6f}"
                    )
                    disc_lines.append(
                        f"        per 100: dirty {structured['dirty_per_100']:.10f}   clean {structured['clean_per_100']:.10f}"
                    )
                    disc_lines.append(
                        f"REFERENCE (Decimal, 50 digits): dirty per 100 = {float(structured['ref_dirty_per_100']):.20f};  "
                        f"|float64 - reference| = {structured['float_vs_ref_dirty_diff']:.2e}"
                    )
                    text = base_lines + "\n".join(disc_lines)
                self._send_json(HTTPStatus.OK, {"bond_id": bond_id, "text": text, "structured": structured})
                return

            if path.startswith("/api/results/"):
                name = path.removeprefix("/api/results/")
                mapping = {
                    "benchmark": ("benchmark.json", "application/json; charset=utf-8"),
                    "montecarlo": ("montecarlo.json", "application/json; charset=utf-8"),
                    "oracle_matrix": ("oracle_matrix.csv", "text/csv; charset=utf-8"),
                }
                if name not in mapping:
                    self._send_json(
                        HTTPStatus.NOT_FOUND,
                        ValidationError(f"unknown results artifact {name!r}").to_dict(),
                    )
                    return
                fname, ctype = mapping[name]
                fpath = RESULTS_DIR / fname
                if not fpath.exists():
                    self._send_json(
                        HTTPStatus.NOT_FOUND,
                        ValidationError(
                            f"results file {fname} not found; run make run-local/benchmark/montecarlo"
                        ).to_dict(),
                    )
                    return
                raw = fpath.read_bytes()
                self.send_response(HTTPStatus.OK)
                self._send_cors()
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            self._send_json(HTTPStatus.NOT_FOUND, ValidationError(f"unknown path {path}").to_dict())
        except _SessionNotFound as e:
            self._send_json(int(HTTPStatus.NOT_FOUND), e.payload)
        except _PayloadTooLarge as e:
            self._send_error_obj(e.err, status=int(HTTPStatus.REQUEST_ENTITY_TOO_LARGE))
        except BondforgeError as e:
            self._send_error_obj(e)
        except Exception as e:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error_type": type(e).__name__, "message": str(e), "field": None, "bond_id": None},
            )

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            if path == "/api/load":
                ctype = self.headers.get("Content-Type", "")
                raw = self._read_body()
                demand_csv: str | None = None
                if "multipart/form-data" in ctype:
                    parts = _parse_multipart(ctype, raw)
                    if parts.get("sample") == "true":
                        bonds_obj = _json_loads_strict((SAMPLE_DIR / "bonds.json").read_bytes())
                        cals_obj = _json_loads_strict((SAMPLE_DIR / "calendars.json").read_bytes())
                        market_obj = _json_loads_strict((SAMPLE_DIR / "market.json").read_bytes())
                        demand_csv = (SAMPLE_DIR / "demand.csv").read_text(encoding="utf-8")
                    else:
                        if "bonds" not in parts or "calendars" not in parts or "market" not in parts:
                            raise ValidationError("multipart upload requires bonds, calendars, and market")
                        bonds_obj = _json_loads_strict(parts["bonds"])
                        cals_obj = _json_loads_strict(parts["calendars"])
                        market_obj = _json_loads_strict(parts["market"])
                        demand_csv = parts.get("demand") or parts.get("demand_csv")
                else:
                    body = _json_loads_strict(raw)
                    if not isinstance(body, dict):
                        raise ValidationError("request body must be a JSON object")
                    if body.get("sample") is True:
                        bonds_obj = _json_loads_strict((SAMPLE_DIR / "bonds.json").read_bytes())
                        cals_obj = _json_loads_strict((SAMPLE_DIR / "calendars.json").read_bytes())
                        market_obj = _json_loads_strict((SAMPLE_DIR / "market.json").read_bytes())
                        demand_csv = (SAMPLE_DIR / "demand.csv").read_text(encoding="utf-8")
                    else:
                        if "bonds" not in body or "calendars" not in body or "market" not in body:
                            raise ValidationError("JSON body requires bonds, calendars, and market")
                        bonds_obj = body["bonds"]
                        cals_obj = body["calendars"]
                        market_obj = body["market"]
                        demand_csv = body.get("demand_csv") or body.get("demand")
                self._send_json(HTTPStatus.OK, _compile_and_store(bonds_obj, cals_obj, market_obj, demand_csv))
                return

            raw = self._read_body()
            body = _json_loads_strict(raw) if raw else {}
            if not isinstance(body, dict):
                raise ValidationError("request body must be a JSON object")

            if path == "/api/price":
                sess = _get_session(body.get("session"))
                engine = _normalize_engine(body.get("engine", "scalar"))
                s_date_raw = body.get("settlement_date")
                shifts_raw = body.get("shifts_bp")
                if shifts_raw is not None:
                    shifts_tuple = tuple(_scenario_shifts(shifts_raw, len(sess.resolved)))
                    if s_date_raw is not None and s_date_raw != "":
                        rows = _effective_resolved(sess, s_date_raw)
                        port = compile_portfolio(rows, settlement_mode="EXPLICIT")
                        batched = _price_from_compiled(sess, shifts_tuple, resolved=rows, portfolio=port)
                    else:
                        batched = _price_from_compiled(sess, shifts_tuple)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "shifts_bp": list(shifts_tuple),
                            "results": {str(bp): rows for bp, rows in zip(shifts_tuple, batched, strict=True)},
                        },
                    )
                    return

                shift_bp = _validate_shift_bp(body.get("shift_bp", 0), "shift_bp")
                audit = bool(body.get("audit", False))
                if s_date_raw is not None and s_date_raw != "":
                    rows = _effective_resolved(sess, s_date_raw)
                    result = price_rows(rows, sess.market, engine=engine, shift_bp=shift_bp, audit=audit)
                elif engine == "batch" and not audit:
                    result = _price_from_compiled(sess, (shift_bp,))[0]
                else:
                    result = price_rows(sess.resolved, sess.market, engine=engine, shift_bp=shift_bp, audit=audit)
                self._send_json(HTTPStatus.OK, result)
                return

            if path == "/api/risk":
                sess = _get_session(body.get("session"))
                base_shift_bp = _validate_shift_bp(body.get("shift_bp", 0), "shift_bp")
                base_shift = base_shift_bp / 10_000.0
                s_date_raw = body.get("settlement_date")
                shifts_raw = body.get("shifts_bp")
                if shifts_raw is None:
                    shifts_bp = [-200, -100, -25, -1, 0, 1, 25, 100, 200]
                else:
                    shifts_bp = _scenario_shifts(shifts_raw, len(sess.resolved))
                eff_rows = _effective_resolved(sess, s_date_raw)
                risk_rows: list[dict[str, Any]] = []
                scen_rows: list[dict[str, Any]] = []
                errors: list[dict[str, Any]] = []
                for r in eff_rows:
                    if not isinstance(r, ResolvedBond):
                        continue
                    bid = r.contract.spec.bond_id
                    try:
                        cv = sess.market.curve(r.contract.spec.curve_id)
                        cr = curve_risk(r, cv, base_shift=base_shift)
                        row: dict[str, Any] = {
                            "bond_id": bid,
                            "dirty_amount": cr.dirty,
                            "curve_duration_years": cr.curve_duration,
                            "curve_convexity": cr.curve_convexity,
                            "curve_dv01_amount": cr.curve_dv01,
                        }
                        try:
                            sc_p = price_scalar(r, cv, base_shift)
                            yr = ytm_from_clean_price(r, sc_p.clean_per_100)
                            row.update(
                                ytm=yr.ytm,
                                yield_modified_duration_years=yr.modified_duration,
                                yield_convexity=yr.convexity,
                                yield_dv01_amount=yr.yield_dv01,
                                ytm_reason="",
                            )
                        except BondforgeError as e:
                            row.update(
                                ytm=None,
                                yield_modified_duration_years=None,
                                yield_convexity=None,
                                yield_dv01_amount=None,
                                ytm_reason=e.message,
                            )
                        risk_rows.append(row)
                        # If caller requested custom shifts_bp, compute them; otherwise use standard 9-shock grid.
                        if set(shifts_bp) == {-200, -100, -25, -1, 0, 1, 25, 100, 200}:
                            for s in cr.scenarios:
                                scen_rows.append({"bond_id": bid, **s})
                        else:
                            for bp in shifts_bp:
                                delta = float(bp) / 10_000.0
                                shocked_dirty = price_scalar(r, cv, base_shift + delta).dirty
                                actual = shocked_dirty / cr.dirty - 1.0
                                taylor = -cr.curve_duration * delta + 0.5 * cr.curve_convexity * (delta**2)
                                scen_rows.append(
                                    {
                                        "bond_id": bid,
                                        "shift_bp": float(bp),
                                        "dirty": shocked_dirty,
                                        "actual_pct_change": 100.0 * actual,
                                        "taylor_pct_change": 100.0 * taylor,
                                        "taylor_error_pct": 100.0 * (taylor - actual),
                                    }
                                )
                    except BondforgeError as e:
                        errors.append({"bond_id": bid, "error_type": e.error_type, "message": e.message})
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "snapshot_id": sess.market.snapshot_id,
                        "valuation_date": sess.market.valuation_date.isoformat(),
                        "settlement_date": s_date_raw if s_date_raw else None,
                        "shift_bp": base_shift_bp,
                        "shifts_bp": shifts_bp,
                        "risk": risk_rows,
                        "scenarios": scen_rows,
                        "errors": errors,
                    },
                )
                return

            if path == "/api/analyze":
                # Relative value + key-rate risk. `quotes` is an optional {bond_id: clean_price_per_100} object.
                from bondforge.analyze import analyze_rows

                sess = _get_session(body.get("session"))
                quotes_raw = body.get("quotes") or {}
                if not isinstance(quotes_raw, dict) or len(quotes_raw) > MAX_SESSION_BONDS:
                    raise ValidationError("quotes must be an object of bond_id -> clean price per 100", field="quotes")
                quotes: dict[str, float] = {}
                for bid, px in quotes_raw.items():
                    # the strict JSON reader yields exact Decimals for numbers; strings and booleans are refused
                    if (
                        isinstance(px, bool)
                        or not isinstance(px, int | float | Decimal)
                        or not (math.isfinite(px) and px > 0)
                    ):
                        raise ValidationError(f"quote for {bid!r} must be a positive finite number", field="quotes")
                    quotes[str(bid)] = float(px)
                eff_rows = _effective_resolved(sess, body.get("settlement_date"))
                self._send_json(HTTPStatus.OK, analyze_rows(eff_rows, sess.market, quotes))
                return

            if path == "/api/verify":
                sess = _get_session(body.get("session"))
                eff_rows = _effective_resolved(sess, body.get("settlement_date"))
                checks = run_verification(eff_rows, sess.market, sess.calendars)
                # `outcome` is PASS | FAIL | INCOMPLETE; HTTP 200 either way (the request succeeded), so clients must
                # look at `outcome`, never at the status code or at the absence of FAIL rows.
                self._send_json(
                    HTTPStatus.OK,
                    verification_report(checks, body.get("settlement_date") or None),
                )
                return

            if path == "/api/elasticity":
                sess = _get_session(body.get("session"))
                if sess.demand_csv is None:
                    raise ValidationError("no demand CSV loaded in this session", field="demand")
                controls_raw = body.get("controls", ["market_rate", "liquidity_score"])
                if not isinstance(controls_raw, list) or not all(isinstance(c, str) for c in controls_raw):
                    raise ValidationError("controls must be a list of column names", field="controls")
                instruments_raw = body.get("instruments", [])
                if not isinstance(instruments_raw, list) or not all(isinstance(c, str) for c in instruments_raw):
                    raise ValidationError("instruments must be a list of column names", field="instruments")
                cluster_by_bond = body.get("cluster_by_bond", False)
                if not isinstance(cluster_by_bond, bool):
                    raise ValidationError("cluster_by_bond must be true or false", field="cluster_by_bond")
                shift_bp = _validate_shift_bp(body.get("shift_bp", 0), "shift_bp")
                eff_rows = _effective_resolved(sess, body.get("settlement_date"))
                eff_market = _shifted_market(sess.market, shift_bp)
                with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", encoding="utf-8", delete=False) as tmp:
                    tmp.write(sess.demand_csv)
                    tmp_path = tmp.name
                try:
                    report = elasticity_report(
                        tmp_path, tuple(controls_raw), eff_rows, eff_market, tuple(instruments_raw), cluster_by_bond
                    )
                finally:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
                self._send_json(HTTPStatus.OK, report)
                return

            self._send_json(HTTPStatus.NOT_FOUND, ValidationError(f"unknown path {path}").to_dict())
        except _SessionNotFound as e:
            self._send_json(int(HTTPStatus.NOT_FOUND), e.payload)
        except _PayloadTooLarge as e:
            self._send_error_obj(e.err, status=int(HTTPStatus.REQUEST_ENTITY_TOO_LARGE))
        except BondforgeError as e:
            self._send_error_obj(e)
        except Exception as e:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error_type": type(e).__name__, "message": str(e), "field": None, "bond_id": None},
            )


DEFAULT_HOST = "127.0.0.1"


def is_loopback(host: str) -> bool:
    return host in ("127.0.0.1", "localhost", "::1")


def main() -> None:
    host = os.environ.get("BONDFORGE_API_HOST", DEFAULT_HOST)
    port = int(os.environ.get("BONDFORGE_API_PORT", "8000"))
    if not is_loopback(host):
        print(
            f"WARNING: binding to {host}. This demo service has NO authentication, no TLS and in-memory sessions; "
            "it is meant for localhost only. Do not expose it publicly.",
            file=sys.stderr,
        )
    server = ThreadingHTTPServer((host, port), BondforgeHandler)
    print(f"bondforge API wrapper listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
