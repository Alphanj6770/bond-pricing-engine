"""Thorough endpoint verification suite for the thin api/ wrapper."""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from api.server import BondforgeHandler

SAMPLE = Path(__file__).resolve().parent.parent / "sample_data"
RESULTS = Path(__file__).resolve().parent.parent / "results"


class EndpointTests(unittest.TestCase):
    srv: ThreadingHTTPServer
    base: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), BondforgeHandler)
        port = cls.srv.server_address[1]
        cls.base = f"http://127.0.0.1:{port}"
        t = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        t.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.srv.shutdown()
        cls.srv.server_close()

    def _req(
        self,
        method: str,
        path: str,
        body: object | None = None,
        headers: dict[str, str] | None = None,
        raw_bytes: bytes | None = None,
    ) -> tuple[int, object]:
        data: bytes | None
        req_headers = dict(headers or {})
        if raw_bytes is not None:
            data = raw_bytes
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        else:
            data = None
        req = urllib.request.Request(f"{self.base}{path}", data=data, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req) as resp:
                raw = resp.read().decode("utf-8")
                ct = resp.headers.get("Content-Type", "")
                return resp.status, (json.loads(raw) if "json" in ct else raw)
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8")
            return e.code, json.loads(raw)

    def test_01_health_and_results(self) -> None:
        st, d = self._req("GET", "/api/health")
        self.assertEqual(st, 200)
        assert isinstance(d, dict)
        self.assertEqual(d["status"], "ok")
        self.assertIn("max_upload_mb", d)

        st, nf = self._req("GET", "/api/results/does_not_exist")
        self.assertEqual(st, 404)
        assert isinstance(nf, dict)
        self.assertEqual(nf["error_type"], "ValidationError")

    @unittest.skipUnless(
        all((RESULTS / n).exists() for n in ("benchmark.json", "montecarlo.json", "oracle_matrix.csv")),
        "committed evidence files are not in this checkout/image (the Docker image excludes results/)",
    )
    def test_01b_committed_evidence_is_served(self) -> None:
        st, bm = self._req("GET", "/api/results/benchmark")
        self.assertEqual(st, 200)
        assert isinstance(bm, dict)
        self.assertIn("W1", bm["workloads"])

        st, mc = self._req("GET", "/api/results/montecarlo")
        self.assertEqual(st, 200)
        assert isinstance(mc, list)
        self.assertEqual(len(mc), 6)

        st, om = self._req("GET", "/api/results/oracle_matrix")
        self.assertEqual(st, 200)
        assert isinstance(om, str)
        self.assertTrue(om.startswith("fixture,layer,status,reason,detail"))

    def test_02_load_multipart_and_sample(self) -> None:
        boundary = "----bondforgeBoundary123"
        parts = [
            ("bonds", (SAMPLE / "bonds.json").read_text(encoding="utf-8")),
            ("calendars", (SAMPLE / "calendars.json").read_text(encoding="utf-8")),
            ("market", (SAMPLE / "market.json").read_text(encoding="utf-8")),
            ("demand", (SAMPLE / "demand.csv").read_text(encoding="utf-8")),
        ]
        chunks: list[str] = []
        for name, val in parts:
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n')
        chunks.append(f"--{boundary}--\r\n")
        payload = "".join(chunks).encode("utf-8")
        st, res = self._req(
            "POST",
            "/api/load",
            raw_bytes=payload,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        self.assertEqual(st, 200)
        assert isinstance(res, dict)
        self.assertEqual(res["counts"]["bonds_input"], 25)
        self.assertEqual(res["counts"]["bonds_resolved"], 21)
        self.assertEqual(len(res["parse_failures"]), 4)
        self.assertTrue(res["has_demand"])

    def test_02b_multipart_invalid_field_returns_422_typed_error(self) -> None:
        boundary = "----bondforgeBadBoundary"
        bad_market = json.dumps(
            {"schema_version": 999, "snapshot_id": "bad", "valuation_date": "2026-12-10", "curves": []}
        )
        parts = [
            ("bonds", (SAMPLE / "bonds.json").read_text(encoding="utf-8")),
            ("calendars", (SAMPLE / "calendars.json").read_text(encoding="utf-8")),
            ("market", bad_market),
        ]
        chunks = [
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n' for name, val in parts
        ]
        chunks.append(f"--{boundary}--\r\n")
        st, err = self._req(
            "POST",
            "/api/load",
            raw_bytes="".join(chunks).encode("utf-8"),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        self.assertEqual(st, 422)
        assert isinstance(err, dict)
        self.assertEqual(err["error_type"], "ValidationError")
        self.assertIn("message", err)
        self.assertIn("field", err)
        self.assertIn("bond_id", err)

    def test_02c_multipart_preserves_invalid_json_bytes(self) -> None:
        boundary = "----bondforgeRawBoundary"
        valid_prefix = b'{"schema_version":1,"bonds":[]'
        invalid_files = (
            (valid_prefix + b',"bonds":[]}', "duplicate"),
            (valid_prefix + b',"note":"\xff"}', "UTF-8"),
        )
        for bonds, message in invalid_files:
            with self.subTest(message=message):
                fields = {
                    "bonds": bonds,
                    "calendars": (SAMPLE / "calendars.json").read_bytes(),
                    "market": (SAMPLE / "market.json").read_bytes(),
                }
                raw = (
                    b"".join(
                        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
                        + value
                        + b"\r\n"
                        for name, value in fields.items()
                    )
                    + f"--{boundary}--\r\n".encode()
                )
                status, error = self._req(
                    "POST",
                    "/api/load",
                    raw_bytes=raw,
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                )
                self.assertEqual(status, 422)
                assert isinstance(error, dict)
                self.assertEqual(error["error_type"], "ValidationError")
                self.assertIn(message, error["message"])

    def test_api_bounds_portfolios_and_scenario_work(self) -> None:
        with patch("api.server.MAX_SESSION_BONDS", 24):
            status, error = self._req("POST", "/api/load", {"sample": True})
        self.assertEqual(status, 422)
        assert isinstance(error, dict)
        self.assertEqual(error["field"], "bonds")
        self.assertEqual(error["error_type"], "ValidationError")

        _, session = self._req("POST", "/api/load", {"sample": True})
        assert isinstance(session, dict)
        for path in ("/api/price", "/api/risk"):
            with self.subTest(path=path), patch("api.server.MAX_SCENARIO_ROWS", 25):
                status, error = self._req("POST", path, {"session": session["session_id"], "shifts_bp": [0, 1]})
                self.assertEqual(status, 422)
                assert isinstance(error, dict)
                self.assertEqual(error["field"], "shifts_bp")
                self.assertEqual(error["error_type"], "ValidationError")

        status, error = self._req("POST", "/api/verify", {"session": ["not-a-session"]})
        self.assertEqual(status, 422)
        assert isinstance(error, dict)
        self.assertEqual(error["field"], "session")

    def test_03_price_engines_multishift_and_errors(self) -> None:
        _, load_res = self._req("POST", "/api/load", {"sample": True})
        assert isinstance(load_res, dict)
        sid = load_res["session_id"]

        # Scalar vs Batch vs float64_batch alias
        st1, p_scalar = self._req("POST", "/api/price", {"session": sid, "engine": "scalar", "shift_bp": 25})
        st2, p_batch = self._req("POST", "/api/price", {"session": sid, "engine": "float64_batch", "shift_bp": 25})
        self.assertEqual((st1, st2), (200, 200))
        assert isinstance(p_scalar, list) and isinstance(p_batch, list)
        self.assertEqual(len(p_scalar), 25)
        for a, b in zip(p_scalar, p_batch, strict=True):
            self.assertEqual(a["status"], b["status"])
            self.assertEqual(a["bond_id"], b["bond_id"])
            if a["status"] == "OK":
                self.assertAlmostEqual(a["dirty_price_per_100"], b["dirty_price_per_100"], places=11)

        # Multi-shift batch call
        st, multi = self._req(
            "POST",
            "/api/price",
            {"session": sid, "engine": "batch", "shifts_bp": [-25, 0, 25]},
        )
        self.assertEqual(st, 200)
        assert isinstance(multi, dict)
        self.assertEqual(multi["shifts_bp"], [-25, 0, 25])
        self.assertEqual(len(multi["results"]["25"]), 25)

        # Decimal50 reference returns strings
        st, p_ref = self._req("POST", "/api/price", {"session": sid, "engine": "decimal50_reference", "shift_bp": 0})
        self.assertEqual(st, 200)
        assert isinstance(p_ref, list)
        self.assertIsInstance(p_ref[0]["dirty_amount"], str)
        self.assertGreater(len(p_ref[0]["dirty_amount"]), 20)

        # shift_bp out of bounds -> 422
        st, err = self._req("POST", "/api/price", {"session": sid, "engine": "scalar", "shift_bp": 10001})
        self.assertEqual(st, 422)
        assert isinstance(err, dict)
        self.assertEqual(err["error_type"], "ValidationError")

        # settlement_date < valuation_date -> 409 SettlementError
        st, err = self._req(
            "POST",
            "/api/price",
            {"session": sid, "engine": "scalar", "shift_bp": 0, "settlement_date": "2026-12-09"},
        )
        self.assertEqual(st, 409)
        assert isinstance(err, dict)
        self.assertEqual(err["error_type"], "SettlementError")

    def test_04_explain_curve_risk_verify_elasticity_and_context_alignment(self) -> None:
        _, load_res = self._req("POST", "/api/load", {"sample": True})
        assert isinstance(load_res, dict)
        self.assertNotIn("curves", load_res)
        sid = load_res["session_id"]

        st, cv = self._req("GET", f"/api/curve?session={sid}")
        self.assertEqual(st, 200)
        assert isinstance(cv, dict)
        self.assertEqual(len(cv["curves"]), 2)

        # Verify price, explain, risk, verify, elasticity align on settlement_date + shift_bp
        settle = "2026-12-14"
        shift = 50
        st, priced = self._req(
            "POST",
            "/api/price",
            {"session": sid, "engine": "scalar", "shift_bp": shift, "settlement_date": settle},
        )
        self.assertEqual(st, 200)
        assert isinstance(priced, list)
        longstub_p = next(r for r in priced if r.get("bond_id") == "CORP-LONGSTUB")

        st, ex = self._req(
            "GET",
            f"/api/explain/CORP-LONGSTUB?session={sid}&shift_bp={shift}&settlement_date={settle}",
        )
        self.assertEqual(st, 200)
        assert isinstance(ex, dict)
        self.assertEqual(ex["structured"]["settlement_date"], settle)
        self.assertEqual(ex["structured"]["shift_bp"], shift)
        self.assertAlmostEqual(ex["structured"]["clean_per_100"], longstub_p["clean_price_per_100"], places=12)
        self.assertEqual(ex["structured"]["periods"][0]["accrual_factor"], "72/91")

        st, rk = self._req(
            "POST",
            "/api/risk",
            {"session": sid, "shift_bp": shift, "settlement_date": settle, "shifts_bp": [-50, 0, 50]},
        )
        self.assertEqual(st, 200)
        assert isinstance(rk, dict)
        self.assertEqual(rk["settlement_date"], settle)
        self.assertEqual(rk["shift_bp"], shift)
        self.assertEqual(len(rk["risk"]), 21)
        self.assertEqual(len(rk["scenarios"]), 21 * 3)
        longstub_r = next(r for r in rk["risk"] if r["bond_id"] == "CORP-LONGSTUB")
        self.assertAlmostEqual(longstub_r["dirty_amount"], longstub_p["dirty_amount"], places=10)

        st, vf = self._req("POST", "/api/verify", {"session": sid, "settlement_date": settle})
        self.assertEqual(st, 200)
        assert isinstance(vf, dict)
        self.assertEqual(vf["outcome"], "PASS")
        self.assertTrue(all(c["status"] == "PASS" for c in vf["checks"]))

        st, el = self._req(
            "POST",
            "/api/elasticity",
            {
                "session": sid,
                "controls": ["market_rate", "liquidity_score"],
                "shift_bp": shift,
                "settlement_date": settle,
            },
        )
        self.assertEqual(st, 200)
        assert isinstance(el, dict)
        self.assertEqual(el["n_used"], 400)
        self.assertEqual(el["price_basis"], "CLEAN_PER_100")

        # Unknown / expired session -> 404 SessionNotFoundError
        st, missing_sess = self._req("GET", "/api/curve?session=nonexistent123")
        self.assertEqual(st, 404)
        assert isinstance(missing_sess, dict)
        self.assertEqual(missing_sess["error_type"], "SessionNotFoundError")

    def test_05_verify_fail_returns_200_and_empty_all_invalid(self) -> None:
        cals = json.loads((SAMPLE / "calendars.json").read_text(encoding="utf-8"))
        mkt = json.loads((SAMPLE / "market.json").read_text(encoding="utf-8"))
        bonds = json.loads((SAMPLE / "bonds.json").read_text(encoding="utf-8"))

        # Empty portfolio
        st, empty_l = self._req(
            "POST", "/api/load", {"bonds": {"schema_version": 1, "bonds": []}, "calendars": cals, "market": mkt}
        )
        self.assertEqual(st, 200)
        assert isinstance(empty_l, dict)
        st, empty_p = self._req(
            "POST", "/api/price", {"session": empty_l["session_id"], "engine": "batch", "shift_bp": 0}
        )
        self.assertEqual((st, empty_p), (200, []))

        # Missing demand -> 422 on elasticity
        st, no_dem = self._req("POST", "/api/elasticity", {"session": empty_l["session_id"], "controls": []})
        self.assertEqual(st, 422)
        assert isinstance(no_dem, dict)
        self.assertEqual(no_dem["error_type"], "ValidationError")

        # Bond beyond curve domain -> PRICE check FAILs with HTTP 200
        long_bond = dict(bonds["bonds"][0])
        long_bond["bond_id"] = "TOO-LONG-2080"
        long_bond["maturity_date"] = "2080-01-01"
        st, bad_l = self._req(
            "POST",
            "/api/load",
            {"bonds": {"schema_version": 1, "bonds": [long_bond]}, "calendars": cals, "market": mkt},
        )
        self.assertEqual(st, 200)
        assert isinstance(bad_l, dict)
        st, bad_vf = self._req("POST", "/api/verify", {"session": bad_l["session_id"]})
        self.assertEqual(st, 200)
        assert isinstance(bad_vf, dict)
        self.assertEqual(bad_vf["outcome"], "FAIL")
        self.assertTrue(any(c["status"] == "FAIL" for c in bad_vf["checks"]))

        # Empty portfolio: HTTP 200 but the outcome is INCOMPLETE, never PASS
        st, empty_vf = self._req("POST", "/api/verify", {"session": empty_l["session_id"]})
        self.assertEqual(st, 200)
        assert isinstance(empty_vf, dict)
        self.assertEqual(empty_vf["outcome"], "INCOMPLETE")
        self.assertEqual(empty_vf["pass"], 0)

    def test_06_analyze_quotes_and_iv_elasticity_fields(self) -> None:
        _, load_res = self._req("POST", "/api/load", {"sample": True})
        assert isinstance(load_res, dict)
        sid = load_res["session_id"]
        st, rep = self._req("POST", "/api/analyze", {"session": sid})
        self.assertEqual(st, 200)
        assert isinstance(rep, dict)
        self.assertEqual((rep["n_rows"], rep["n_ok"], rep["n_quoted"]), (25, 21, 0))
        ok = [r for r in rep["rows"] if r["status"] == "OK"]
        for r in ok:
            self.assertAlmostEqual(r["krd_sum"], r["curve_duration"], places=10)
        model = next(r for r in ok if r["bond_id"] == "ZC-2029")["model_clean_per_100"]
        st, q = self._req("POST", "/api/analyze", {"session": sid, "quotes": {"ZC-2029": model - 1, "NOPE": 99}})
        self.assertEqual(st, 200)
        assert isinstance(q, dict)
        zc = next(r for r in q["rows"] if r["bond_id"] == "ZC-2029")
        self.assertGreater(zc["z_spread_bp"], 0)
        self.assertEqual(q["unmatched_quotes"], ["NOPE"])
        for bad in ({"ZC-2029": -1}, {"ZC-2029": "99"}, ["ZC-2029"], {"ZC-2029": True}):
            st, err = self._req("POST", "/api/analyze", {"session": sid, "quotes": bad})
            self.assertEqual(st, 422, bad)
        # the sample demand file has no instrument column: a typed 422, not a crash
        st, err = self._req("POST", "/api/elasticity", {"session": sid, "instruments": ["cost_shifter"]})
        self.assertEqual(st, 422)
        st, err = self._req("POST", "/api/elasticity", {"session": sid, "instruments": "cost_shifter"})
        self.assertEqual(st, 422)

    def test_07_hostile_input_gets_typed_errors_not_tracebacks(self) -> None:
        _, load_res = self._req("POST", "/api/load", {"sample": True})
        assert isinstance(load_res, dict)
        sid = load_res["session_id"]
        for raw in (b"{not json", b"[1,2]", b'"text"', b'{"session": ' + b"9" * 400 + b"}", b"\xff\xfe"):
            with self.subTest(raw=raw[:20]):
                st, err = self._req("POST", "/api/price", raw_bytes=raw, headers={"Content-Type": "application/json"})
                self.assertEqual(st, 422)
                assert isinstance(err, dict)
                self.assertEqual(err["error_type"], "ValidationError")
        for sd in ("2026-02-30", "0001-01-01", "9999-12-31", "tomorrow", 20261211):
            with self.subTest(settlement_date=sd):
                st, err = self._req("POST", "/api/price", {"session": sid, "settlement_date": sd})
                self.assertIn(st, (409, 422))
                assert isinstance(err, dict)
                self.assertIn("error_type", err)
        st, err = self._req("POST", "/api/price", {"session": sid, "settlement_date": "2026-12-09"})  # before valuation
        self.assertEqual(st, 409)
        st, err = self._req("POST", "/api/price", {"session": "nope"})
        self.assertEqual(st, 404)

    def test_08_scenario_memory_limit_and_clustering_options_are_typed(self) -> None:
        _, load_res = self._req("POST", "/api/load", {"sample": True})
        assert isinstance(load_res, dict)
        sid = load_res["session_id"]
        with patch("api.server.MAX_SCENARIO_ROWS", 10**9):  # lift the row cap so the engine's own limit is what answers
            st, err = self._req("POST", "/api/price", {"session": sid, "engine": "batch", "shifts_bp": [0] * 10_001})
        self.assertEqual(st, 422)
        assert isinstance(err, dict)
        self.assertEqual(err["error_type"], "ResourceLimitError")
        st, err = self._req("POST", "/api/elasticity", {"session": sid, "cluster_by_bond": "yes"})
        self.assertEqual(st, 422)
        assert isinstance(err, dict)
        self.assertEqual(err["field"], "cluster_by_bond")

    def test_09_default_bind_is_loopback_and_public_binds_are_flagged(self) -> None:
        from api import server

        self.assertEqual(server.DEFAULT_HOST, "127.0.0.1")
        self.assertTrue(server.is_loopback("127.0.0.1") and server.is_loopback("::1"))
        self.assertFalse(server.is_loopback("0.0.0.0"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
