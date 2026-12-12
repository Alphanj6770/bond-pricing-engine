"""Reprice the RBI auction's three Treasury bills from its published cut-off yields."""

from datetime import date, timedelta
from decimal import Decimal, localcontext

from bondforge.io import parse_bonds, parse_calendars, parse_market
from bondforge.market.curve import compile_market
from bondforge.pipeline import compile_rows, price_rows, resolve_rows

# Auction prices and yields: https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=61226
# Issue date: RBI Handbook of Statistics tables 218–220.
ISSUE = date(2025, 9, 18)
AUCTION = (
    (91, "5.4976", "98.6479"),
    (182, "5.6045", "97.2814"),
    (364, "5.6349", "94.6795"),
)


def test_rbi_auction_repricing():
    nodes = []
    bonds = []
    for tenor, yield_percent, _ in AUCTION:
        maturity = (ISSUE + timedelta(days=tenor)).isoformat()
        with localcontext(prec=40):
            df = 1 / (1 + Decimal(yield_percent) / 100 * Decimal(tenor) / 365)
        nodes.append({"date": maturity, "value": str(df)})
        bonds.append({
            "bond_id": f"RBI-2025-09-17-TBILL-{tenor}D",
            "instrument_type": "ZERO_COUPON",
            "currency": "INR",
            "notional": "100",
            "issue_date": ISSUE.isoformat(),
            "accrual_start_date": ISSUE.isoformat(),
            "maturity_date": maturity,
            "calendar_id": "WEEKEND_ONLY",
            "payment_convention": "UNADJUSTED",
            "redemption_percent": "100",
            "settlement_lag_business_days": 0,
            "curve_id": "RBI_TBILL_AUCTION",
        })
    calendars = parse_calendars({
        "schema_version": 1,
        "calendars": [{"calendar_id": "WEEKEND_ONLY", "weekend_days": [5, 6], "holidays": []}],
    })
    market = compile_market(parse_market({
        "schema_version": 1,
        "snapshot_id": "rbi-tbill-auction-2025-09-17",
        "valuation_date": ISSUE.isoformat(),
        "curves": [{
            "curve_id": "RBI_TBILL_AUCTION",
            "currency": "INR",
            "curve_day_count": "ACT_365F",
            "quote_type": "DISCOUNT_FACTOR",
            "interpolation": "LOG_LINEAR_DF",
            "extrapolation": "ERROR",
            "nodes": nodes,
        }],
    }))
    resolved = resolve_rows(compile_rows(parse_bonds({"schema_version": 1, "bonds": bonds}), calendars), market)
    for engine in ("scalar", "batch", "reference"):
        priced = price_rows(resolved, market, engine=engine, audit=True)
        for row, (_, _, published_price) in zip(priced, AUCTION, strict=True):
            assert row["status"] == "OK", row
            assert row["settlement_date"] == ISSUE.isoformat()
            assert float(row["accrued_amount"]) == 0
            assert abs(float(row["clean_price_per_100"]) - float(published_price)) < 0.00005
