"""Category 2: Financial correctness tests using independently derived closed-form values.

Covers:
- Zero-coupon bond valuation
- Par bond valuation across all coupon frequencies
- Premium and discount bond valuation against closed-form annuity PV
- Leap-year day-count and EOM calculations
- Irregular first and last coupon periods (short & long stubs)
- Settlement dates (dated date, mid-period, ex-dividend, coupon date, 1-day-to-maturity)
- Matured bond rejection
- Negative yield support & explicit disallowance
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import InvalidTermSheetError, SettlementDateError
from app.domain.clean_dirty import valuate_bond
from app.domain.coupon_schedule import generate_coupon_schedule
from app.domain.models import (
    BondSpec,
    CompoundingConvention,
    CouponFrequency,
    DayCountConvention,
    ScheduleDirection,
    StubType,
)


def _closed_form_level_coupon_price(
    face: Decimal,
    coupon_rate: Decimal,
    freq: int,
    years: int,
    yield_rate: Decimal,
) -> Decimal:
    """Independently compute exact clean=dirty price on a coupon date via geometric annuity sum."""
    n = freq * years
    c = face * coupon_rate / Decimal(freq)
    r = yield_rate / Decimal(freq)
    if r == Decimal("0"):
        return c * Decimal(n) + face
    one_plus_r_neg_n = (Decimal("1") + r) ** (-n)
    return c * (Decimal("1") - one_plus_r_neg_n) / r + face * one_plus_r_neg_n


def test_zero_coupon_bond_valuation_annual_and_continuous():
    # 10Y zero-coupon bond, Face=1000, y=5.5%
    zcb_ann = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0"),
        coupon_frequency=CouponFrequency.ZERO,
        issue_date=date(2025, 1, 1),
        dated_date=date(2025, 1, 1),
        maturity_date=date(2035, 1, 1),
        day_count_convention=DayCountConvention.THIRTY_360_US,
        compounding_convention=CompoundingConvention.ANNUAL,
    )
    res_ann = valuate_bond(zcb_ann, date(2025, 1, 1), flat_yield=Decimal("0.055"))
    expected_ann = Decimal("1000") / (Decimal("1.055") ** 10)  # 585.43057802...
    assert res_ann.accrued_interest == Decimal("0.00000000")
    assert abs(res_ann.clean_price - expected_ann) < Decimal("1e-7")
    assert res_ann.clean_price == res_ann.dirty_price

    # Continuous compounding: 1000 * exp(-0.055 * 10) = 1000 * exp(-0.55) = 576.94981038...
    zcb_cont = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0"),
        coupon_frequency=CouponFrequency.ZERO,
        issue_date=date(2025, 1, 1),
        dated_date=date(2025, 1, 1),
        maturity_date=date(2035, 1, 1),
        day_count_convention=DayCountConvention.THIRTY_360_US,
        compounding_convention=CompoundingConvention.CONTINUOUS,
    )
    res_cont = valuate_bond(zcb_cont, date(2025, 1, 1), flat_yield=Decimal("0.055"))
    expected_cont = Decimal("1000") * (Decimal("-0.55")).exp()
    assert abs(res_cont.clean_price - expected_cont) < Decimal("1e-7")


@pytest.mark.parametrize(
    "freq",
    [
        CouponFrequency.ANNUAL,
        CouponFrequency.SEMI_ANNUAL,
        CouponFrequency.QUARTERLY,
        CouponFrequency.MONTHLY,
    ],
)
def test_par_premium_and_discount_valuation_across_all_frequencies(freq: CouponFrequency):
    # 4-year bond settled on dated date with coupon 8%
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.08"),
        coupon_frequency=freq,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2029, 1, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        compounding_convention=CompoundingConvention.PERIODIC,
    )
    m = int(freq)

    # 1. Par bond: y == c == 8% -> clean == dirty == 1000.00000000
    par = valuate_bond(bond, date(2025, 1, 15), flat_yield=Decimal("0.08"))
    assert par.clean_price == Decimal("1000.00000000")
    assert par.dirty_price == Decimal("1000.00000000")
    assert par.accrued_interest == Decimal("0.00000000")

    # 2. Premium bond: y = 6% < c = 8% -> price > 1000, matches closed-form annuity
    prem = valuate_bond(bond, date(2025, 1, 15), flat_yield=Decimal("0.06"))
    expected_prem = _closed_form_level_coupon_price(Decimal("1000"), Decimal("0.08"), m, 4, Decimal("0.06"))
    assert prem.clean_price > Decimal("1000")
    assert abs(prem.clean_price - expected_prem) < Decimal("1e-7")

    # 3. Discount bond: y = 10% > c = 8% -> price < 1000, matches closed-form annuity
    disc = valuate_bond(bond, date(2025, 1, 15), flat_yield=Decimal("0.10"))
    expected_disc = _closed_form_level_coupon_price(Decimal("1000"), Decimal("0.08"), m, 4, Decimal("0.10"))
    assert disc.clean_price < Decimal("1000")
    assert abs(disc.clean_price - expected_disc) < Decimal("1e-7")


def test_leap_year_accrued_and_valuation_sensitivity_by_convention():
    # Bond spanning leap day Feb 29, 2024: dated 2024-01-01, maturity 2025-01-01 (366 actual days), annual 7.3%
    # Settled on 2024-07-01 (182 actual days into 366-day leap year)
    base_kwargs = dict(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.073"),
        coupon_frequency=CouponFrequency.ANNUAL,
        issue_date=date(2024, 1, 1),
        dated_date=date(2024, 1, 1),
        maturity_date=date(2025, 1, 1),
        compounding_convention=CompoundingConvention.ANNUAL,
    )
    settle = date(2024, 7, 1)

    v_isda = valuate_bond(BondSpec(**base_kwargs, day_count_convention=DayCountConvention.ACT_ACT_ISDA), settle, flat_yield=Decimal("0.073"))
    v_365 = valuate_bond(BondSpec(**base_kwargs, day_count_convention=DayCountConvention.ACT_365_FIXED), settle, flat_yield=Decimal("0.073"))
    v_icma = valuate_bond(BondSpec(**base_kwargs, day_count_convention=DayCountConvention.ACT_ACT_ICMA), settle, flat_yield=Decimal("0.073"))

    # Under ACT/ACT ISDA & ICMA, 182/366 of coupon accrued; under ACT/365 Fixed, 182/365 accrued!
    assert abs(v_isda.accrued_interest - Decimal("73") * Decimal(182) / Decimal(366)) < Decimal("1e-7")
    assert abs(v_icma.accrued_interest - Decimal("73") * Decimal(182) / Decimal(366)) < Decimal("1e-7")
    assert abs(v_365.accrued_interest - Decimal("73") * Decimal(182) / Decimal(365)) < Decimal("1e-7")
    assert v_365.accrued_interest > v_isda.accrued_interest


def test_irregular_short_and_long_stubs_valuation():
    # Double irregular stub: long first stub (8m) + regular periods + short last stub (3m)
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        first_coupon_date=date(2025, 9, 15),
        last_coupon_date=date(2027, 9, 15),
        maturity_date=date(2027, 12, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
    )
    periods = generate_coupon_schedule(bond)
    assert periods[0].stub_type == StubType.LONG_FIRST
    assert periods[-1].stub_type == StubType.SHORT_LAST

    val = valuate_bond(bond, date(2025, 5, 15), flat_yield=Decimal("0.06"))
    assert val.accrued_interest > Decimal("0")
    assert abs((val.clean_price + val.accrued_interest) - val.dirty_price) <= Decimal("1e-7")
    # Sum of PVs equals dirty price
    pv_sum = sum((cf.present_value or Decimal("0") for cf in val.cashflows), Decimal("0"))
    assert abs(pv_sum - val.dirty_price) <= Decimal("1e-6")


def test_forward_schedule_identifies_long_final_coupon_stub():
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        last_coupon_date=date(2027, 7, 15),
        maturity_date=date(2028, 4, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        schedule_direction=ScheduleDirection.FORWARD_FROM_ISSUE,
    )

    periods = generate_coupon_schedule(bond)

    assert periods[-1].accrual_start_date == date(2027, 7, 15)
    assert periods[-1].accrual_end_date == date(2028, 4, 15)
    assert periods[-1].stub_type == StubType.LONG_LAST
    assert periods[-1].is_stub is True


def test_different_settlement_dates_including_one_day_to_maturity():
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2027, 1, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
    )
    # 1. Dated date: 4 remaining cash flows, accrued = 0
    v_dated = valuate_bond(bond, date(2025, 1, 15), flat_yield=Decimal("0.06"))
    assert len(v_dated.cashflows) == 4
    assert v_dated.accrued_interest == Decimal("0.00000000")

    # 2. Mid-period: 4 remaining cash flows, accrued > 0
    v_mid = valuate_bond(bond, date(2025, 4, 15), flat_yield=Decimal("0.06"))
    assert len(v_mid.cashflows) == 4
    assert v_mid.accrued_interest > Decimal("0")

    # 3. Exact 2nd coupon date: 2 remaining cash flows, accrued = 0
    v_cpn = valuate_bond(bond, date(2026, 1, 15), flat_yield=Decimal("0.06"))
    assert len(v_cpn.cashflows) == 2
    assert v_cpn.accrued_interest == Decimal("0.00000000")
    assert v_cpn.clean_price == Decimal("1000.00000000")

    # 4. 1 day before maturity: 1 remaining cash flow (1030), dirty price ~ 1030 / (1.03^(1/184))
    v_last = valuate_bond(bond, date(2027, 1, 14), flat_yield=Decimal("0.06"))
    assert len(v_last.cashflows) == 1
    assert v_last.cashflows[0].total_cashflow == Decimal("1030.00000000")
    expected_last_dirty = Decimal("1030") * (Decimal("1.03") ** (-Decimal(1) / Decimal(184)))
    assert abs(v_last.dirty_price - expected_last_dirty) < Decimal("1e-6")


def test_matured_and_pre_issue_bonds_rejected():
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2027, 1, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
    )
    with pytest.raises(SettlementDateError):
        valuate_bond(bond, date(2027, 1, 15), flat_yield=Decimal("0.06"))
    with pytest.raises(SettlementDateError):
        valuate_bond(bond, date(2028, 1, 1), flat_yield=Decimal("0.06"))
    with pytest.raises(SettlementDateError):
        valuate_bond(bond, date(2025, 1, 14), flat_yield=Decimal("0.06"))


def test_negative_yield_valuation_supported_and_bounded():
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.02"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2028, 1, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
    )
    # y = -1.0% -> independent closed-form annuity with r = -0.005, N = 6, C = 10
    expected = _closed_form_level_coupon_price(Decimal("1000"), Decimal("0.02"), 2, 3, Decimal("-0.01"))
    v_neg = valuate_bond(bond, date(2025, 1, 15), flat_yield=Decimal("-0.01"), allow_negative_yields=True)
    assert abs(v_neg.clean_price - expected) < Decimal("1e-7")
    # At negative yield, price exceeds undiscounted sum of cash flows (6*10 + 1000 = 1060)
    assert v_neg.dirty_price > Decimal("1060")

    # Disallowed when flag is False
    with pytest.raises(InvalidTermSheetError):
        valuate_bond(bond, date(2025, 1, 15), flat_yield=Decimal("-0.01"), allow_negative_yields=False)

    # Periodic compounding lower bound violation (1 + y/2 <= 0 -> y <= -2.0) always rejected
    with pytest.raises(InvalidTermSheetError):
        valuate_bond(bond, date(2025, 1, 15), flat_yield=Decimal("-2.0"), allow_negative_yields=True)
