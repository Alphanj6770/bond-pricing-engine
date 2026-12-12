"""Combinatorial QuantLib oracle (end-phase E05): day count x frequency x EOM x payment convention x calendar x stub
pattern x settlement lag, sampled with a FIXED seed from raw term sheets (QuantLib never sees our cash flows).

Kept apart from test_quantlib_parity.py so the committed oracle matrix (289 rows) is not touched. The two documented
exclusions are the same as there: the deliberate entitlement-gap rejection, and the ICMA front-stub reference period
that QuantLib re-anchors at the first coupon date. Every other combination must agree, in dates, amounts, accrued,
clean/dirty price per 100 and yield. Skips are counted and bounded so exclusions cannot quietly grow."""

import random
from collections import Counter

import pytest
from test_quantlib_parity import (
    SD,
    TOL_PRICE,
    TOL_YIELD,
    build_ql_bond,
    pd,
    prepare,
    qd,
    ql,
    ql_calendar,
    ql_curve,
)

from bondforge.analytics.yield_risk import ytm_from_clean_price
from bondforge.errors import SettlementError, UnsupportedConventionError
from bondforge.io import load_json, parse_bond, parse_calendars, parse_market
from bondforge.market.curve import compile_market
from bondforge.pricing.reference import price_reference

pytestmark = pytest.mark.oracle
N_SAMPLES = 320
DAY_COUNTS = ("ACT_360", "ACT_365F", "E30_360", "US_30_360", "ACT_ACT_ISDA", "ACT_ACT_ICMA", "ACT_ACT_AFB")
STARTS = {  # (accrual_start, first_coupon_date or None, maturity) patterns; the roll grid is maturity-anchored
    "regular": ("2026-03-15", None, "2031-03-15"),
    "eom-31": ("2025-08-31", None, "2030-08-31"),
    "short-front": ("2026-10-20", None, "2030-06-15"),
    "long-front": ("2026-10-20", "2027-12-15", "2030-12-15"),
    "feb-29": ("2024-02-29", None, "2032-02-29"),
    "long-term": ("2026-12-10", None, "2056-12-10"),
}


def sheet(i, dc, freq, eom, pc, cal, pattern, lag):
    start, first, mat = STARTS[pattern]
    d = {
        "bond_id": f"G{i:03d}",
        "instrument_type": "FIXED_RATE_BULLET",
        "currency": "INR",
        "notional": "1000000",
        "coupon_rate": "0.0725",
        "issue_date": start,
        "accrual_start_date": start,
        "maturity_date": mat,
        "coupon_frequency": freq,
        "day_count": dc,
        "calendar_id": cal,
        "payment_convention": pc,
        "end_of_month": eom,
        "settlement_lag_business_days": lag,
        "curve_id": "INR_CORPORATE_AA",
    }
    if first:
        d["first_coupon_date"] = first
    return d


def combos():
    rng = random.Random(20261212)
    space = [
        (dc, f, e, pc, cal, pat, lag)
        for dc in DAY_COUNTS
        for f in (1, 2, 4, 12)
        for e in (False, True)
        for pc in ("UNADJUSTED", "FOLLOWING", "MODIFIED_FOLLOWING", "PRECEDING")
        for cal in ("WEEKEND_ONLY", "INR_SYNTH_HOLIDAYS")
        for pat in STARTS
        for lag in (0, 1, 2)
    ]
    return [sheet(i, *c) for i, c in enumerate(rng.sample(space, N_SAMPLES))]


def test_sampled_grid_agrees_with_quantlib_everywhere_except_the_two_documented_exclusions():
    if ql is None:
        pytest.skip("QuantLib not installed")
    cals = parse_calendars(load_json(SD / "calendars.json"))
    market = compile_market(parse_market(load_json(SD / "market.json")))
    ql.Settings.instance().evaluationDate = qd(market.valuation_date)
    outcome: Counter[str] = Counter()
    failures: list[str] = []
    for raw in combos():
        bid = raw["bond_id"]
        spec = parse_bond(raw)
        try:
            _, contract, rb = prepare(raw, cals, market)
        except SettlementError as e:
            assert "gap" in str(e) or "before accrual start" in str(e) or "on/after final" in str(e), (bid, e)
            outcome["excluded: settlement rule"] += 1
            continue
        except UnsupportedConventionError as e:
            assert "roll grid" in str(e) or "front stub" in str(e), (bid, e)
            outcome["excluded: documented unsupported stub"] += 1
            continue
        bond, sched = build_ql_bond(raw, ql_calendar(cals[spec.calendar_id]))
        bond.setPricingEngine(ql.DiscountingBondEngine(ql.YieldTermStructureHandle(ql_curve(market, spec.curve_id))))
        # schedule and flows
        ours_dates = [contract.periods[0].accrual_start] + [p.accrual_end for p in contract.periods]
        if ours_dates != [pd(d) for d in sched]:
            failures.append(f"{bid} {raw}: schedule {ours_dates[:3]} vs {[pd(d) for d in sched][:3]}")
            continue
        qf: dict = {}
        for cf in bond.cashflows():
            qf[pd(cf.date())] = qf.get(pd(cf.date()), 0.0) + cf.amount()
        of: dict = {}
        for i, p in enumerate(contract.periods):
            of[p.payment_date] = of.get(p.payment_date, 0.0) + float(contract.flow_amount(i))
        if set(of) != set(qf):
            failures.append(f"{bid} {raw}: payment dates differ")
            continue
        worst = max(abs(of[d] - qf[d]) / max(1.0, abs(qf[d])) for d in of)
        if worst > 1e-9:
            if raw["day_count"] == "ACT_ACT_ICMA" and raw.get("first_coupon_date"):
                outcome["excluded: ICMA stub reference (documented)"] += 1
                continue
            failures.append(f"{bid} {raw}: coupon amounts differ by {worst:.2e}")
            continue
        n = float(spec.notional)
        ref = price_reference(rb, market.curve(spec.curve_id))
        checks = {
            "settlement": pd(bond.settlementDate()) == rb.settlement,
            "accrued": abs(float(rb.accrued) / n * 100 - bond.accruedAmount(bond.settlementDate())) < TOL_PRICE,
            "dirty": abs(float(ref.dirty_per_100) - bond.dirtyPrice()) < TOL_PRICE,
            "clean": abs(float(ref.clean_per_100) - bond.cleanPrice()) < TOL_PRICE,
        }
        y_ql = bond.bondYield(
            ql.BondPrice(bond.cleanPrice(), ql.BondPrice.Clean),
            ql.Actual365Fixed(),
            ql.Compounded,
            {1: ql.Annual, 2: ql.Semiannual, 4: ql.Quarterly, 12: ql.Monthly}[spec.yield_frequency],
        )
        checks["ytm"] = abs(ytm_from_clean_price(rb, float(ref.clean_per_100)).ytm - y_ql) < TOL_YIELD
        bad = [k for k, ok in checks.items() if not ok]
        if bad:
            failures.append(f"{bid} {raw}: {bad}")
        else:
            outcome["compared and matched"] += 1
    assert not failures, "\n".join(failures[:8]) + f"\n({len(failures)} failures; outcomes {dict(outcome)})"
    excluded = sum(v for k, v in outcome.items() if k.startswith("excluded"))
    assert outcome["compared and matched"] >= 0.6 * N_SAMPLES, dict(outcome)  # exclusions must stay a minority
    assert excluded <= 0.4 * N_SAMPLES, dict(outcome)
    print("oracle grid outcomes:", dict(outcome))
