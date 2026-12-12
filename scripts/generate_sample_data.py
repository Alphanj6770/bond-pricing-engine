"""Regenerate sample_data/. All data are SYNTHETIC; nothing here is observed market data."""

from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path

from bondforge.demand import synth
from bondforge.io import parse_bonds, parse_calendars, parse_market
from bondforge.market.curve import compile_market
from bondforge.pipeline import compile_rows, price_rows, resolve_rows

OUT = Path(__file__).resolve().parent.parent / "sample_data"
VAL = date(2026, 12, 10)


def bond(bond_id, **kw):
    d = {"bond_id": bond_id, "instrument_type": "FIXED_RATE_BULLET", "currency": "INR", "notional": "1000000.00",
         "coupon_rate": "0.08", "issue_date": "2026-01-01", "accrual_start_date": "2026-01-01",
         "maturity_date": "2029-01-01", "coupon_frequency": 2, "day_count": "ACT_ACT_ICMA",
         "calendar_id": "WEEKEND_ONLY", "payment_convention": "FOLLOWING", "end_of_month": False,
         "first_coupon_date": None, "settlement_lag_business_days": 1, "redemption_percent": "100",
         "curve_id": "INR_CORPORATE_AA", "ex_coupon_days": 0}
    d.update(kw)
    for k in ("issue_date",):  # issue date follows accrual start unless overridden
        if "issue_date" not in kw:
            d["issue_date"] = d["accrual_start_date"]
    if d["instrument_type"] == "ZERO_COUPON":
        for k in ("coupon_rate", "coupon_frequency", "day_count", "first_coupon_date"):
            d.pop(k, None)
    return d


VALID = [
    bond("CORP-2029-001", accrual_start_date="2026-01-01", maturity_date="2029-01-01"),
    bond("CORP-ANN-ISDA", coupon_rate="0.075", coupon_frequency=1, day_count="ACT_ACT_ISDA",
         accrual_start_date="2024-03-15", maturity_date="2031-03-15", payment_convention="MODIFIED_FOLLOWING"),
    bond("CORP-QTR-A360", coupon_rate="0.09", coupon_frequency=4, day_count="ACT_360", accrual_start_date="2025-06-30",
         maturity_date="2030-06-30", end_of_month=True),
    bond("CORP-MTH-E30", coupon_rate="0.0625", coupon_frequency=12, day_count="E30_360", accrual_start_date="2026-01-31",
         maturity_date="2028-01-31", end_of_month=True, payment_convention="PRECEDING"),
    bond("CORP-SEMI-365", coupon_rate="0.085", day_count="ACT_365F", accrual_start_date="2022-08-31",
         maturity_date="2032-08-31", end_of_month=True, payment_convention="MODIFIED_FOLLOWING"),
    bond("CORP-LONGSTUB", accrual_start_date="2026-03-01", first_coupon_date="2026-12-15", maturity_date="2029-06-15"),
    bond("CORP-SHORTSTUB", coupon_rate="0.078", accrual_start_date="2026-09-01", maturity_date="2028-06-15"),
    bond("ZC-2029", instrument_type="ZERO_COUPON", accrual_start_date="2026-06-01", maturity_date="2029-06-01"),
    bond("ZC-SHORT", instrument_type="ZERO_COUPON", accrual_start_date="2026-11-01", maturity_date="2027-05-03"),
    bond("HOL-ACT360", coupon_rate="0.10", day_count="ACT_360", calendar_id="INR_SYNTH_HOLIDAYS",
         accrual_start_date="2025-07-26", maturity_date="2028-01-26"),
    bond("LOW-COUPON", coupon_rate="0.005", coupon_frequency=1, day_count="ACT_365F", accrual_start_date="2026-12-01",
         maturity_date="2031-12-01"),
    bond("ZERO-RATE-BULLET", coupon_rate="0", accrual_start_date="2026-06-15", maturity_date="2028-06-15"),
    bond("LONG-30Y", coupon_rate="0.072", accrual_start_date="2026-06-15", maturity_date="2056-06-15"),
    bond("SOV-DF-QTR", coupon_rate="0.0825", coupon_frequency=4, curve_id="INR_SOV_DF", accrual_start_date="2025-09-10",
         maturity_date="2030-09-10"),
    bond("SOV-DF-ANN", coupon_rate="0.069", coupon_frequency=1, day_count="ACT_ACT_ISDA", curve_id="INR_SOV_DF",
         accrual_start_date="2026-01-15", maturity_date="2036-01-15"),
    bond("PREMIUM-105", day_count="ACT_365F", redemption_percent="105", accrual_start_date="2026-04-01",
         maturity_date="2031-04-01"),
    bond("BIG-NOTIONAL", notional="1000000000", coupon_rate="0.077", accrual_start_date="2026-10-15",
         maturity_date="2029-10-15"),
    bond("SMALL-NOTIONAL", notional="0.5", coupon_frequency=4, day_count="E30_360", accrual_start_date="2026-05-20",
         maturity_date="2028-05-20"),
    bond("MTH-EOM-ICMA", coupon_rate="0.07", coupon_frequency=12, end_of_month=True, accrual_start_date="2026-02-28",
         maturity_date="2027-12-31"),
    bond("MATURING-SOON", coupon_rate="0.06", day_count="ACT_ACT_ISDA", accrual_start_date="2026-07-15",
         maturity_date="2027-01-15", payment_convention="MODIFIED_FOLLOWING"),
    bond("HOL-ZERO", instrument_type="ZERO_COUPON", calendar_id="INR_SYNTH_HOLIDAYS", accrual_start_date="2026-06-24",
         maturity_date="2027-12-24"),
]

INVALID = [
    (bond("X-FLOATING", instrument_type="FLOATING_RATE_NOTE"), "UnsupportedConventionError"),
    (bond("X-COUPON-UNIT", coupon_rate="8"), "ValidationError"),
    (bond("X-DAYCOUNT", day_count="30/360"), "UnsupportedConventionError"),
    (bond("X-OFF-GRID-STUB", accrual_start_date="2026-03-01", first_coupon_date="2026-12-14",
          maturity_date="2029-06-15"), "UnsupportedConventionError"),
]

ANCHORS = [("2027-06-10", "0.072"), ("2027-12-10", "0.075"), ("2029-12-10", "0.078"), ("2036-12-10", "0.082"),
           ("2046-12-10", "0.085"), ("2058-12-10", "0.087")]
SOV = [("2027-12-10", 0.062), ("2030-12-10", 0.066), ("2036-12-10", 0.071), ("2040-12-10", 0.073)]


def df_nodes():
    out = []
    for d, r in SOV:
        t = (date.fromisoformat(d) - VAL).days / 365
        out.append({"date": d, "value": f"{math.exp(-r * t):.10f}"})
    return out


def main() -> None:
    OUT.mkdir(exist_ok=True)
    (OUT / "bonds.json").write_text(json.dumps(
        {"schema_version": 1, "bonds": VALID[:10] + [INVALID[0][0]] + VALID[10:15] + [INVALID[1][0]] + VALID[15:18]
         + [INVALID[2][0]] + VALID[18:] + [INVALID[3][0]]}, indent=2) + "\n")
    (OUT / "expected_invalid.json").write_text(json.dumps({b["bond_id"]: e for b, e in INVALID}, indent=2) + "\n")
    (OUT / "calendars.json").write_text(json.dumps({"schema_version": 1, "calendars": [
        {"calendar_id": "WEEKEND_ONLY", "weekend_days": [5, 6], "holidays": []},
        {"calendar_id": "INR_SYNTH_HOLIDAYS", "weekend_days": [5, 6],
         "holidays": ["2027-01-26", "2027-04-14", "2027-12-24", "2028-01-26"]}]}, indent=2) + "\n")
    (OUT / "market.json").write_text(json.dumps({
        "schema_version": 1, "snapshot_id": "synthetic-2026-12-10-close", "valuation_date": "2026-12-10",
        "curves": [
            {"curve_id": "INR_CORPORATE_AA", "currency": "INR", "curve_day_count": "ACT_365F",
             "quote_type": "CONTINUOUS_ZERO_RATE", "interpolation": "LOG_LINEAR_DF", "extrapolation": "ERROR",
             "nodes": [{"date": d, "value": v} for d, v in ANCHORS]},
            {"curve_id": "INR_SOV_DF", "currency": "INR", "curve_day_count": "ACT_365F",
             "quote_type": "DISCOUNT_FACTOR", "interpolation": "LOG_LINEAR_DF", "extrapolation": "ERROR",
             "nodes": df_nodes()}]}, indent=2) + "\n")

    # synthetic demand, centred on the engine's own clean prices for four bonds
    rows = parse_bonds(json.loads((OUT / "bonds.json").read_text()))
    cals = parse_calendars(json.loads((OUT / "calendars.json").read_text()))
    market = compile_market(parse_market(json.loads((OUT / "market.json").read_text())))
    priced = {r["bond_id"]: r for r in price_rows(resolve_rows(compile_rows(rows, cals), market), market)}
    refs = {b: priced[b]["clean_price_per_100"] for b in ("CORP-2029-001", "CORP-ANN-ISDA", "CORP-SEMI-365", "CORP-LONGSTUB")}
    data = synth.generate(20261210, refs, 100, beta=-1.5, sigma_p=0.03, sigma_q=0.2)
    synth.write_csv(OUT / "demand.csv", data, source="synthetic_exogenous_beta_-1.5")
    # confounded design for the 2SLS showcase: an unobserved demand shock also moves price; cost_shifter is the
    # exogenous price driver and is written as an instrument column (OLS is biased here, 2SLS is not)
    endo = synth.generate(20261211, refs, 250, beta=-1.5, dgp="endogenous", sigma_p=0.03, sigma_q=0.2)
    synth.write_csv(OUT / "demand_endogenous.csv", endo, source="synthetic_endogenous_beta_-1.5", with_instrument=True)
    print(f"wrote {OUT} ({len(VALID)} valid + {len(INVALID)} invalid bonds; demand refs {refs})")


if __name__ == "__main__":
    main()
