"""Human-readable hand-trace of one bond: term sheet -> schedule -> settlement -> discounting -> price."""

from __future__ import annotations

from fractions import Fraction

from bondforge.analytics.yield_risk import YIELD_CONVENTION, flows_of, solve_ytm_detailed, yield_risk
from bondforge.contract.settlement import ResolvedBond
from bondforge.conventions.daycount import year_fraction
from bondforge.errors import BondforgeError
from bondforge.market.curve import CompiledCurve
from bondforge.pricing.reference import price_reference
from bondforge.pricing.scalar import price_scalar


def _fr(x: Fraction) -> str:
    return f"{x.numerator}/{x.denominator}" if x.denominator != 1 else str(x.numerator)


def explain_bond(rb: ResolvedBond, curve: CompiledCurve) -> str:
    c, s = rb.contract, rb.contract.spec
    L: list[str] = []
    L.append(f"BOND {s.bond_id}   {s.instrument_type.value}   {s.currency}   notional {float(s.notional):,.2f}")
    if s.is_zero:
        L.append(f"  zero coupon; redemption {float(s.redemption_percent)}% of notional; maturity {s.maturity}")
    else:
        L.append(
            f"  coupon {float(s.coupon_rate) * 100:g}% p.a., {s.frequency}x/year, day count {s.day_count}, "
            f"EOM={s.end_of_month}, first_coupon_date={s.first_coupon_date}"
        )
        L.append(f"  accrual start {s.accrual_start}, maturity {s.maturity}, redemption {float(s.redemption_percent)}%")
    L.append(
        f"  calendar {s.calendar_id}, payment convention {s.payment_convention.value} (accrual dates stay unadjusted)"
    )
    L.append(f"\nMARKET  curve {curve.curve_id} ({curve.quote_type.value}), valuation {curve.valuation_date}")
    L.append(f"SETTLEMENT {rb.settlement}  (flows paid on/before this date belong to the seller)")
    L.append(
        "\nSCHEDULE   # kind        accrual_start  accrual_end   payment_date  factor (exact)    coupon        live"
    )
    for i, p in enumerate(c.periods):
        L.append(
            f"           {i + 1:<2} {p.kind:<10}  {p.accrual_start}    {p.accrual_end}    {p.payment_date}    "
            f"{_fr(p.factor):<16}  {float(c.coupons[i]):>12,.4f}  {'yes' if i >= rb.first_live else 'paid'}"
        )
        if p.refs and p.kind != "REGULAR":
            L.append("              ICMA reference periods: " + "; ".join(f"[{u}, {v})" for u, v in p.refs))
    cur = c.periods[rb.first_live]
    L.append("\nACCRUED INTEREST")
    if s.is_zero:
        L.append("  zero coupon -> 0")
    else:
        assert s.day_count is not None
        yf = year_fraction(s.day_count, cur.accrual_start, rb.settlement, refs=cur.refs, freq=s.frequency)
        L.append(
            f"  current period [{cur.accrual_start}, {cur.accrual_end}); accrued from {cur.accrual_start} to {rb.settlement}"
        )
        if s.day_count == "ACT_ACT_ICMA":
            assert s.frequency is not None
            for u, v in cur.refs:
                lo, hi = max(u, cur.accrual_start), min(v, rb.settlement)
                n = max(0, (hi - lo).days)
                if n:
                    L.append(
                        f"    reference [{u}, {v}): {n} days / ({s.frequency} x {(v - u).days}) = {_fr(Fraction(n, s.frequency * (v - u).days))}"
                    )
        L.append(f"  year fraction = {_fr(yf)} = {float(yf):.10f}")
        L.append(
            f"  accrued = {float(s.notional):,.2f} x {float(s.coupon_rate):g} x {float(yf):.10f} = {float(rb.accrued):,.6f}"
        )
    pr = price_scalar(rb, curve, audit=True)
    ls = curve.log_df(rb.settlement)
    L.append(
        f"\nDISCOUNTING   D_v(s) = exp({ls:.10f}) = {2.718281828459045**ls:.10f}   (flows are discounted FROM settlement: D_s(d) = D_v(d)/D_v(s))"
    )
    L.append("   payment_date      amount          D_v(d)        D_s(d)          PV")
    for row in pr.cashflows:
        dv = 2.718281828459045 ** curve.log_df(row.payment_date)
        L.append(f"   {row.payment_date}  {row.amount:>16,.4f}  {dv:.10f}  {row.df:.10f}  {row.pv:>16,.6f}")
    ref = price_reference(rb, curve)
    L.append(f"\nPRICE   dirty = sum of PVs = {pr.dirty:,.6f}")
    L.append(f"        clean = dirty - accrued = {pr.dirty:,.6f} - {pr.accrued:,.6f} = {pr.clean:,.6f}")
    L.append(f"        per 100: dirty {pr.dirty_per_100:.10f}   clean {pr.clean_per_100:.10f}")
    L.append(
        f"REFERENCE (Decimal, 50 digits): dirty per 100 = {ref.dirty_per_100:.20f};  |float64 - reference| = "
        f"{abs(pr.dirty_per_100 - float(ref.dirty_per_100)):.2e}"
    )
    try:  # the yield that reprices the model clean price, with the solver evidence (never fatal for the trace)
        m = s.yield_frequency
        sol = solve_ytm_detailed(flows_of(rb), pr.dirty, m)
        yr = yield_risk(flows_of(rb), sol.ytm, m)
        L.append(
            f"YIELD   {YIELD_CONVENTION} (compounded {m}x/year, ACT/365F from settlement): y = {sol.ytm * 100:.8f}%  "
            f"(solver bracket [{sol.bracket[0]:.6f}, {sol.bracket[1]:.6f}], {sol.evaluations} evaluations, "
            f"relative price residual {sol.residual:.1e})"
        )
        L.append(
            f"        Macaulay duration {yr.macaulay_duration:.6f} y, modified duration {yr.modified_duration:.6f} y (on dirty price), convexity {yr.convexity:.6f}, "
            f"DV01 {yr.yield_dv01:,.6f} per +1 bp of yield"
        )
    except BondforgeError as e:
        L.append(f"YIELD   not available: {e.error_type}: {e.message}")
    return "\n".join(L)
