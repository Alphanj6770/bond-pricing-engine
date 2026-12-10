"""Hand-derived schedule / stub / accrual fixtures (FINAL_PLAN section 8.1: G3 family)."""

from datetime import date
from fractions import Fraction as F

import pytest

from bondforge.contract.schedule import compile_contract
from bondforge.contract.settlement import resolve_settlement
from bondforge.conventions.calendars import Calendar, PaymentConvention
from bondforge.errors import MaturedError, SettlementError, UnsupportedConventionError, ValidationError
from conftest import WEEKEND, make_spec, zero_spec

D = date


def test_g3_long_front_stub():
    c = compile_contract(
        make_spec(
            accrual_start=D(2026, 3, 1),
            issue_date=D(2026, 3, 1),
            first_coupon_date=D(2026, 12, 15),
            maturity=D(2029, 6, 15),
        ),
        WEEKEND,
    )
    p0 = c.periods[0]
    assert p0.kind == "LONG_STUB" and p0.accrual_end == D(2026, 12, 15)
    assert p0.refs == ((D(2025, 12, 15), D(2026, 6, 15)), (D(2026, 6, 15), D(2026, 12, 15)))
    assert p0.factor == F(72, 91) and c.coupons[0] == F(5760, 91)
    assert len(c.periods) == 6
    assert all(p.factor == F(1, 2) and p.kind == "REGULAR" for p in c.periods[1:])
    assert all(cp == 40 for cp in c.coupons[1:])
    assert c.flow_amount(5) == 1040  # coupon + redemption on the last period


def test_g3b_icma_anchor_is_the_maturity_grid_not_the_clamped_first_coupon():
    c = compile_contract(
        make_spec(
            frequency=12,
            accrual_start=D(2027, 1, 15),
            issue_date=D(2027, 1, 15),
            first_coupon_date=D(2027, 2, 28),
            maturity=D(2027, 5, 30),
            end_of_month=False,
        ),
        WEEKEND,
    )
    p0 = c.periods[0]
    assert p0.refs == ((D(2026, 12, 30), D(2027, 1, 30)), (D(2027, 1, 30), D(2027, 2, 28)))
    assert p0.factor == F(23, 186)  # re-anchoring at 2027-02-28 would wrongly give 11/93
    assert [p.accrual_end for p in c.periods] == [D(2027, 2, 28), D(2027, 3, 30), D(2027, 4, 30), D(2027, 5, 30)]


def test_g3c_eom_long_stub():
    c = compile_contract(
        make_spec(
            frequency=12,
            accrual_start=D(2027, 1, 15),
            issue_date=D(2027, 1, 15),
            first_coupon_date=D(2027, 2, 28),
            maturity=D(2027, 4, 30),
            end_of_month=True,
        ),
        WEEKEND,
    )
    p0 = c.periods[0]
    assert p0.refs == ((D(2026, 12, 31), D(2027, 1, 31)), (D(2027, 1, 31), D(2027, 2, 28)))
    assert p0.factor == F(47, 372) and c.coupons[0] == F(940, 93)
    assert [p.accrual_end for p in c.periods] == [D(2027, 2, 28), D(2027, 3, 31), D(2027, 4, 30)]
    assert c.periods[1].factor == F(1, 12)


def test_g3c_prime_same_inputs_eom_off():
    c = compile_contract(
        make_spec(
            frequency=12,
            accrual_start=D(2027, 1, 15),
            issue_date=D(2027, 1, 15),
            first_coupon_date=D(2027, 2, 28),
            maturity=D(2027, 4, 30),
            end_of_month=False,
        ),
        WEEKEND,
    )
    assert c.periods[0].factor == F(23, 186) and c.coupons[0] == F(920, 93)
    assert [p.accrual_end for p in c.periods] == [D(2027, 2, 28), D(2027, 3, 30), D(2027, 4, 30)]


def test_g3d_explicit_first_coupon_on_regular_grid_is_regular():
    c = compile_contract(
        make_spec(
            accrual_start=D(2026, 12, 15),
            issue_date=D(2026, 12, 15),
            first_coupon_date=D(2027, 6, 15),
            maturity=D(2028, 6, 15),
        ),
        WEEKEND,
    )
    assert c.periods[0].kind == "REGULAR" and c.periods[0].factor == F(1, 2)


def test_g3e_short_stub_without_first_coupon():
    c = compile_contract(
        make_spec(accrual_start=D(2026, 9, 1), issue_date=D(2026, 9, 1), maturity=D(2028, 6, 15)), WEEKEND
    )
    p0 = c.periods[0]
    assert p0.kind == "SHORT_STUB" and p0.accrual_end == D(2026, 12, 15)
    assert p0.refs == ((D(2026, 6, 15), D(2026, 12, 15)),)
    assert p0.factor == F(105, 2 * 183) and p0.factor < F(1, 2)


def test_stub_validation():
    with pytest.raises(UnsupportedConventionError):  # not on the maturity grid
        compile_contract(make_spec(first_coupon_date=D(2026, 7, 2), maturity=D(2029, 1, 1)), WEEKEND)
    with pytest.raises(UnsupportedConventionError):  # stub longer than two tenors
        compile_contract(
            make_spec(
                accrual_start=D(2026, 1, 1),
                issue_date=D(2026, 1, 1),
                first_coupon_date=D(2027, 7, 1),
                maturity=D(2029, 1, 1),
            ),
            WEEKEND,
        )
    with pytest.raises(ValidationError):  # first coupon after maturity
        compile_contract(make_spec(first_coupon_date=D(2029, 7, 1)), WEEKEND)
    with pytest.raises(ValidationError):  # maturity before start
        compile_contract(make_spec(maturity=D(2025, 1, 1)), WEEKEND)
    with pytest.raises(ValidationError):  # wrong calendar object
        compile_contract(make_spec(calendar_id="OTHER"), WEEKEND)


def test_periods_partition_and_each_roll_date_comes_from_the_anchor():
    c = compile_contract(
        make_spec(
            frequency=12,
            end_of_month=True,
            accrual_start=D(2026, 1, 31),
            issue_date=D(2026, 1, 31),
            maturity=D(2027, 1, 31),
            day_count="ACT_360",
        ),
        WEEKEND,
    )
    ends = [p.accrual_end for p in c.periods]
    assert ends[:3] == [D(2026, 2, 28), D(2026, 3, 31), D(2026, 4, 30)]
    assert ends[-1] == D(2027, 1, 31) and len(c.periods) == 12
    assert all(a.accrual_end == b.accrual_start for a, b in zip(c.periods, c.periods[1:], strict=False))


def test_zero_coupon_contract():
    c = compile_contract(zero_spec(maturity=D(2027, 12, 11), notional=F(1000)), WEEKEND)
    assert len(c.periods) == 1 and c.periods[0].kind == "ZERO" and c.coupons == (0,)
    assert c.redemption == 1000


def test_payment_adjustment_moves_cash_not_accrual():
    c = compile_contract(
        make_spec(
            maturity=D(2030, 8, 31),
            accrual_start=D(2030, 2, 28),
            issue_date=D(2030, 2, 28),
            end_of_month=True,
            payment_convention=PaymentConvention.FOLLOWING,
        ),
        WEEKEND,
    )
    last = c.periods[-1]
    assert last.accrual_end == D(2030, 8, 31) and last.payment_date == D(2030, 9, 2)
    assert c.periods[0].accrual_end == D(2030, 8, 31)  # first period also ends on the Saturday


# ---- settlement ---------------------------------------------------------------------------


def test_accrued_and_eligibility_mid_period():
    c = compile_contract(make_spec(), WEEKEND)  # semiannual 8% on 1000, 2026-01-01 .. 2029-01-01
    rb = resolve_settlement(c, D(2026, 4, 1))
    assert rb.first_live == 0 and len(rb.flows) == 6
    # 90 days into a 181-day reference period (2026-01-01 -> 2026-07-01)
    assert rb.accrued == 1000 * F(8, 100) * F(90, 2 * 181)


def test_coupon_boundary_resets_accrued_and_excludes_paid_coupon():
    c = compile_contract(make_spec(), WEEKEND)
    rb = resolve_settlement(c, D(2026, 7, 1))  # payment date == settlement goes to the seller
    assert rb.first_live == 1 and rb.accrued == 0 and len(rb.flows) == 5
    assert rb.flows[0][0] == D(2027, 1, 1)


def test_settlement_domain_errors():
    c = compile_contract(make_spec(), WEEKEND)
    with pytest.raises(SettlementError):
        resolve_settlement(c, D(2025, 12, 31))
    with pytest.raises(MaturedError):
        resolve_settlement(c, D(2029, 1, 1))
    with pytest.raises(MaturedError):
        resolve_settlement(c, D(2030, 1, 1))


def test_gap_rule_following():
    # 2030-08-31 is a Saturday: FOLLOWING pays Mon 2030-09-02; settlement inside [08-31, 09-02) is rejected
    c = compile_contract(
        zero_spec(
            accrual_start=D(2030, 1, 1),
            issue_date=D(2030, 1, 1),
            maturity=D(2030, 8, 31),
            payment_convention=PaymentConvention.FOLLOWING,
        ),
        WEEKEND,
    )
    assert resolve_settlement(c, D(2030, 8, 30)).flows == ((D(2030, 9, 2), c.redemption),)
    for s in (D(2030, 8, 31), D(2030, 9, 1)):
        with pytest.raises(SettlementError):
            resolve_settlement(c, s)
    with pytest.raises(MaturedError):
        resolve_settlement(c, D(2030, 9, 2))


def test_gap_rule_preceding_on_an_interior_coupon():
    # semiannual EOM, coupon on Saturday 2030-08-31 paid Friday 08-30 under PRECEDING
    c = compile_contract(
        make_spec(
            accrual_start=D(2030, 2, 28),
            issue_date=D(2030, 2, 28),
            maturity=D(2031, 8, 31),
            end_of_month=True,
            payment_convention=PaymentConvention.PRECEDING,
            day_count="ACT_360",
        ),
        WEEKEND,
    )
    assert c.periods[0].accrual_end == D(2030, 8, 31) and c.periods[0].payment_date == D(2030, 8, 30)
    with pytest.raises(SettlementError):
        resolve_settlement(c, D(2030, 8, 30))  # payment made but accrual not yet ended
    rb = resolve_settlement(c, D(2030, 8, 29))
    assert rb.first_live == 0 and rb.accrued == 1000 * F(8, 100) * F(182, 360)
    rb2 = resolve_settlement(c, D(2030, 8, 31))  # accrual restarts; paid coupon excluded
    assert rb2.first_live == 1 and rb2.accrued == 0


def test_zero_coupon_has_no_accrued():
    c = compile_contract(zero_spec(maturity=D(2027, 12, 10)), WEEKEND)
    assert resolve_settlement(c, D(2026, 12, 11)).accrued == 0


def test_t_plus_n_default_settlement():
    from bondforge.contract.settlement import default_settlement

    c = compile_contract(make_spec(settlement_lag=2), Calendar.make("WEEKEND_ONLY", [5, 6], [D(2026, 12, 14)]))
    assert default_settlement(c, D(2026, 12, 10)) == D(2026, 12, 15)  # Thu: Fri, (Mon holiday) -> Tue
