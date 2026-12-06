"""Category 1: Unit tests for all 10 core financial calculation modules.

Every expected value in this module is independently derived from closed-form
financial formulas, exact calendar arithmetic, or direct numerical finite
differences rather than reusing internal engine helpers.
"""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal

import numpy as np
import pytest

from app.core.exceptions import (
    CurveExtrapolationError,
    ElasticityDomainError,
    InvalidTermSheetError,
    YieldConvergenceError,
)
from app.domain.accrued_interest import calculate_accrued_interest_detail, compute_accrued_interest
from app.domain.cashflows import compute_remaining_cashflow_times, generate_cashflows
from app.domain.clean_dirty import calculate_clean_and_dirty_price, valuate_bond
from app.domain.convexity import calculate_convexity
from app.domain.conventions.calendars import adjust_business_day
from app.domain.coupon_schedule import generate_coupon_schedule
from app.domain.day_count import is_leap_year, year_fraction
from app.domain.discounting import (
    discount_factor,
    discount_factor_and_derivatives,
    vectorized_discount_factors,
)
from app.domain.duration import calculate_duration
from app.domain.engine.curve import curve_discount_factor, interpolate_zero_rate
from app.domain.models import (
    BondSpec,
    BusinessDayConvention,
    CompoundingConvention,
    CouponFrequency,
    DayCountConvention,
    ElasticityModelType,
    ElasticitySpec,
    ExtrapolationPolicy,
    HolidayCalendarSpec,
    InterpolationMethod,
    NegativeQuantityPolicy,
    PiecewiseRegime,
    PriceBasis,
    ScheduleDirection,
    StubType,
    YieldCurvePoint,
    YieldCurveSpec,
)
from app.domain.price_elasticity import compute_elasticity_analysis, evaluate_demand_response
from app.domain.pricing import price_bond_from_curve, price_bond_from_yield
from app.domain.yield_to_maturity import solve_ytm


# ---------------------------------------------------------------------------
# 1. Day-count calculations
# ---------------------------------------------------------------------------


def test_day_count_all_six_conventions_independent_reference():
    # Leap year 2024: Jan 1 -> Jul 1 is 31+29+31+30+31+30 = 182 actual days
    start, end = date(2024, 1, 1), date(2024, 7, 1)
    assert is_leap_year(2024) is True
    assert is_leap_year(2025) is False
    assert is_leap_year(2100) is False
    assert is_leap_year(2000) is True

    d_365, f_365 = year_fraction(start, end, DayCountConvention.ACT_365_FIXED)
    assert d_365 == 182
    assert f_365 == Decimal(182) / Decimal(365)

    d_360, f_360 = year_fraction(start, end, DayCountConvention.ACT_360)
    assert d_360 == 182
    assert f_360 == Decimal(182) / Decimal(360)

    d_isda, f_isda = year_fraction(start, end, DayCountConvention.ACT_ACT_ISDA)
    assert d_isda == 182
    assert f_isda == Decimal(182) / Decimal(366)

    d_icma, f_icma = year_fraction(
        start,
        end,
        DayCountConvention.ACT_ACT_ICMA,
        frequency=CouponFrequency.SEMI_ANNUAL,
        ref_start=date(2024, 1, 1),
        ref_end=date(2024, 7, 1),
    )
    assert d_icma == 182
    assert f_icma == Decimal("0.5")

    # 30/360 US and 30E/360 for Jan 1 -> Jul 1: 6 * 30 = 180 days -> 0.5
    d_30us, f_30us = year_fraction(start, end, DayCountConvention.THIRTY_360_US)
    d_30e, f_30e = year_fraction(start, end, DayCountConvention.THIRTY_E_360)
    assert d_30us == 180 and f_30us == Decimal("0.5")
    assert d_30e == 180 and f_30e == Decimal("0.5")


def test_day_count_thirty_360_us_february_end_rules():
    # 30/360 US: Feb 28 (non-leap) to Feb 28 next year (non-leap) -> both D1, D2 become 30 -> 360 days = 1.0
    d_us, f_us = year_fraction(date(2025, 2, 28), date(2026, 2, 28), DayCountConvention.THIRTY_360_US)
    assert d_us == 360
    assert f_us == Decimal("1")

    # 30/360 US: Feb 29, 2024 to Mar 31, 2024 -> D1=30 (last day of Feb), D2=30 (since D2=31 and D1>=30) -> 30 days
    d_leap, f_leap = year_fraction(date(2024, 2, 29), date(2024, 3, 31), DayCountConvention.THIRTY_360_US)
    assert d_leap == 30
    assert f_leap == Decimal("30") / Decimal("360")

    # Zero-length interval returns (0, 0)
    assert year_fraction(date(2026, 6, 15), date(2026, 6, 15), DayCountConvention.ACT_ACT_ISDA) == (
        0,
        Decimal("0"),
    )


def test_day_count_act_act_isda_multi_year_span():
    # 2023-10-01 to 2025-04-01 spans:
    # - 2023 (non-leap): Oct(31)+Nov(30)+Dec(31) = 92 days / 365
    # - 2024 (full leap year): 1.0
    # - 2025 (non-leap): Jan(31)+Feb(28)+Mar(31) = 90 days / 365
    days, dcf = year_fraction(date(2023, 10, 1), date(2025, 4, 1), DayCountConvention.ACT_ACT_ISDA)
    expected = Decimal(92) / Decimal(365) + Decimal("1") + Decimal(90) / Decimal(365)
    assert days == 92 + 366 + 90
    assert abs(dcf - expected) < Decimal("1e-24")


# ---------------------------------------------------------------------------
# 2. Coupon schedule generation
# ---------------------------------------------------------------------------


def test_coupon_schedule_frequencies_and_eom_and_holidays():
    # 2-year monthly bond with EOM starting Feb 29, 2024 (leap day)
    cal = HolidayCalendarSpec(
        code="TEST_CAL",
        weekend_days=frozenset({5, 6}),
        holidays=frozenset({date(2025, 2, 28)}),
    )
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.MONTHLY,
        issue_date=date(2024, 2, 29),
        dated_date=date(2024, 2, 29),
        maturity_date=date(2026, 2, 28),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        business_day_convention=BusinessDayConvention.MODIFIED_FOLLOWING,
        end_of_month=True,
        ex_dividend_days=5,
        calendar=cal,
    )
    periods = generate_coupon_schedule(bond)
    assert len(periods) == 24
    # Period 12 ends unadjusted on Feb 28, 2025 (a Friday holiday) -> MODIFIED_FOLLOWING rolls back to Thu Feb 27
    p12 = periods[11]
    assert p12.accrual_end_date == date(2025, 2, 28)
    assert p12.payment_date == date(2025, 2, 27)
    assert p12.ex_dividend_date is not None and p12.ex_dividend_date < p12.payment_date
    # All periods preserve month-end dates
    assert periods[0].accrual_end_date == date(2024, 3, 31)
    assert periods[1].accrual_end_date == date(2024, 4, 30)
    assert periods[-1].is_final_period is True


@pytest.mark.parametrize(
    ("convention", "expected"),
    [
        (BusinessDayConvention.UNADJUSTED, date(2026, 1, 30)),
        (BusinessDayConvention.FOLLOWING, date(2026, 2, 2)),
        (BusinessDayConvention.MODIFIED_FOLLOWING, date(2026, 1, 29)),
        (BusinessDayConvention.PRECEDING, date(2026, 1, 29)),
    ],
)
def test_business_day_conventions_adjust_holidays_and_month_end(
    convention: BusinessDayConvention,
    expected: date,
):
    calendar = HolidayCalendarSpec(
        code="JAN_END_HOLIDAY",
        weekend_days=frozenset({5, 6}),
        holidays=frozenset({date(2026, 1, 30)}),
    )

    adjusted = adjust_business_day(date(2026, 1, 30), convention, calendar)

    assert adjusted == expected


def test_coupon_schedule_forward_vs_backward_rolling_stub_placement():
    # Dated 2025-01-15 to 2026-10-15 (21 months, semiannual -> 3 regular + 1 3-month stub)
    b_back = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2026, 10, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        schedule_direction=ScheduleDirection.BACKWARD_FROM_MATURITY,
    )
    p_back = generate_coupon_schedule(b_back)
    assert len(p_back) == 4
    assert p_back[0].stub_type == StubType.SHORT_FIRST
    assert p_back[0].accrual_end_date == date(2025, 4, 15)
    assert p_back[-1].stub_type == StubType.REGULAR

    b_fwd = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2026, 10, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        schedule_direction=ScheduleDirection.FORWARD_FROM_ISSUE,
    )
    p_fwd = generate_coupon_schedule(b_fwd)
    assert len(p_fwd) == 4
    assert p_fwd[0].stub_type == StubType.REGULAR
    assert p_fwd[-1].stub_type == StubType.SHORT_LAST
    assert p_fwd[-1].accrual_start_date == date(2026, 7, 15)


# ---------------------------------------------------------------------------
# 3 & 4. Cash-flow generation & Accrued interest (including ICMA long stub additivity)
# ---------------------------------------------------------------------------


def test_cashflows_and_icma_long_stub_additivity():
    # Long first stub: dated 2025-01-01, first coupon 2025-10-01 (9 months for semiannual)
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.08"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 1),
        dated_date=date(2025, 1, 1),
        first_coupon_date=date(2025, 10, 1),
        maturity_date=date(2027, 10, 1),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
    )
    periods = generate_coupon_schedule(bond)
    assert periods[0].stub_type == StubType.LONG_FIRST
    cfs = generate_cashflows(bond, periods=periods)

    # Independent ICMA two-segment calculation for [2025-01-01, 2025-10-01]:
    # Notional regular period backward from 2025-10-01 is [2025-04-01, 2025-10-01] (183 days)
    # Prior notional period is [2024-10-01, 2025-04-01] (182 days)
    # Stub segment 1: [2025-01-01, 2025-04-01] = 90 days -> 90 / (2 * 182)
    # Stub segment 2: [2025-04-01, 2025-10-01] = 183 days -> 183 / (2 * 183) = 0.5
    expected_full_dcf = Decimal(90) / (Decimal(2) * Decimal(182)) + Decimal("0.5")
    assert abs(cfs[0].day_count_fraction - expected_full_dcf) < Decimal("1e-24")
    assert abs(cfs[0].coupon_amount - Decimal("1000") * Decimal("0.08") * expected_full_dcf) < Decimal("1e-20")

    # Verify exact additivity at multiple settlement dates inside the long first stub:
    # accrued_dcf(dated -> settle) + remaining_time(settle -> first_coupon) == full_period_dcf
    for settle in (date(2025, 2, 15), date(2025, 4, 1), date(2025, 7, 1)):
        acc = calculate_accrued_interest_detail(bond, settle, periods=periods)
        rem = compute_remaining_cashflow_times(bond, settle, cashflows=cfs, periods=periods)
        first_rem_t = rem[0][1]
        assert abs((acc.accrued_day_count_fraction + first_rem_t) - expected_full_dcf) < Decimal("1e-22")


def test_accrued_interest_cum_dividend_vs_ex_dividend():
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2026, 1, 1),
        dated_date=date(2026, 1, 1),
        maturity_date=date(2028, 1, 1),
        day_count_convention=DayCountConvention.ACT_365_FIXED,
        ex_dividend_days=5,
    )
    # Cum-dividend on Apr 1, 2026: Jan(31)+Feb(28)+Mar(31) = 90 days
    cum = calculate_accrued_interest_detail(bond, date(2026, 4, 1))
    assert cum.is_ex_dividend is False
    assert cum.accrued_days == 90
    assert abs(cum.accrued_interest - (Decimal("1000") * Decimal("0.06") * Decimal(90) / Decimal(365))) < Decimal("1e-24")

    # Ex-dividend on Jun 29, 2026 (2 days before Jul 1 payment; within 5 biz-day ex-div window)
    ex = calculate_accrued_interest_detail(bond, date(2026, 6, 29))
    assert ex.is_ex_dividend is True
    assert ex.accrued_days == -2
    assert abs(ex.accrued_interest - (-(Decimal("1000") * Decimal("0.06") * Decimal(2) / Decimal(365)))) < Decimal("1e-24")
    assert compute_accrued_interest(bond, date(2026, 6, 29)) == ex.accrued_interest


@pytest.mark.parametrize(
    ("day_count", "expected_accrued"),
    [
        (DayCountConvention.ACT_ACT_ICMA, -(Decimal("1000") * Decimal("0.06") * Decimal("2") / (Decimal("2") * Decimal("181")))),
        (DayCountConvention.ACT_ACT_ISDA, -(Decimal("1000") * Decimal("0.06") * Decimal("2") / Decimal("365"))),
        (DayCountConvention.ACT_365_FIXED, -(Decimal("1000") * Decimal("0.06") * Decimal("2") / Decimal("365"))),
        (DayCountConvention.ACT_360, -(Decimal("1000") * Decimal("0.06") * Decimal("2") / Decimal("360"))),
        (DayCountConvention.THIRTY_360_US, -(Decimal("1000") * Decimal("0.06") * Decimal("2") / Decimal("360"))),
        (DayCountConvention.THIRTY_E_360, -(Decimal("1000") * Decimal("0.06") * Decimal("2") / Decimal("360"))),
    ],
)
def test_ex_dividend_accrued_across_supported_day_counts(
    day_count: DayCountConvention,
    expected_accrued: Decimal,
) -> None:
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2026, 1, 1),
        dated_date=date(2026, 1, 1),
        maturity_date=date(2028, 1, 1),
        day_count_convention=day_count,
        ex_dividend_days=5,
    )
    ex = calculate_accrued_interest_detail(bond, date(2026, 6, 29))
    assert ex.is_ex_dividend is True
    assert abs(ex.accrued_interest - expected_accrued) < Decimal("1e-24")


# ---------------------------------------------------------------------------
# 5. Discount factors and analytical derivatives
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "compounding,freq",
    [
        (CompoundingConvention.PERIODIC, CouponFrequency.SEMI_ANNUAL),
        (CompoundingConvention.PERIODIC, CouponFrequency.QUARTERLY),
        (CompoundingConvention.ANNUAL, CouponFrequency.SEMI_ANNUAL),
        (CompoundingConvention.CONTINUOUS, CouponFrequency.SEMI_ANNUAL),
    ],
)
def test_discount_factor_and_derivatives_match_independent_formulas_and_finite_diffs(compounding, freq):
    y = Decimal("0.064")
    t = Decimal("3.75")
    df, d1, d2 = discount_factor_and_derivatives(y, t, compounding, freq)

    # Independent reference via Python float math
    yf, tf = float(y), float(t)
    if compounding == CompoundingConvention.CONTINUOUS:
        expected_df = math.exp(-yf * tf)
    else:
        m = 1.0 if compounding == CompoundingConvention.ANNUAL else float(int(freq))
        expected_df = (1.0 + yf / m) ** (-m * tf)
    assert abs(float(df) - expected_df) < 1e-13

    # Independent central-difference check for 1st and 2nd derivatives
    h = Decimal("1e-7")
    df_up = discount_factor(y + h, t, compounding, freq)
    df_dn = discount_factor(y - h, t, compounding, freq)
    num_d1 = (df_up - df_dn) / (Decimal("2") * h)
    num_d2 = (df_up + df_dn - Decimal("2") * df) / (h * h)
    assert abs(d1 - num_d1) < Decimal("1e-10")
    assert abs(d2 - num_d2) < Decimal("1e-6")

    # Vectorized NumPy helper parity
    vec = vectorized_discount_factors(np.array([[yf]]), np.array([[tf]]), compounding, freq)
    assert abs(float(vec[0, 0]) - float(df)) < 1e-13

    # t = 0 identity
    assert discount_factor_and_derivatives(y, Decimal("0"), compounding, freq) == (
        Decimal("1"),
        Decimal("0"),
        Decimal("0"),
    )


# ---------------------------------------------------------------------------
# 6. Bond price (flat yield & zero curves)
# ---------------------------------------------------------------------------


def test_bond_price_matches_independent_closed_form_annuity_and_curve_interpolation():
    # 5-year semiannual 8% coupon bond on coupon date at 6% yield
    # Independent closed-form formula:
    # C = 40, N = 10, r = 0.03 -> P = 40*(1 - 1.03^-10)/0.03 + 1000*1.03^-10
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.08"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2030, 1, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        compounding_convention=CompoundingConvention.PERIODIC,
    )
    res = price_bond_from_yield(bond, date(2025, 1, 15), Decimal("0.06"))
    expected = Decimal("40") * (Decimal("1") - Decimal("1.03") ** (-10)) / Decimal("0.03") + Decimal(
        "1000"
    ) * (Decimal("1.03") ** (-10))
    assert abs(res.dirty_price - expected) < Decimal("1e-12")

    # Zero-curve pricing across all 3 interpolation methods on a flat 5% curve matches flat annual 5% yield
    for method in InterpolationMethod:
        curve = YieldCurveSpec(
            as_of_date=date(2025, 1, 15),
            points=(
                YieldCurvePoint(Decimal("0.5"), Decimal("0.05")),
                YieldCurvePoint(Decimal("2.0"), Decimal("0.05")),
                YieldCurvePoint(Decimal("5.0"), Decimal("0.05")),
                YieldCurvePoint(Decimal("10.0"), Decimal("0.05")),
            ),
            interpolation_method=method,
            extrapolation_policy=ExtrapolationPolicy.FLAT,
            compounding_convention=CompoundingConvention.ANNUAL,
        )
        assert abs(interpolate_zero_rate(curve, Decimal("3.25")) - Decimal("0.05")) < Decimal("1e-14")
        df_2y = curve_discount_factor(curve, Decimal("2.0"))
        assert abs(df_2y - Decimal("1") / (Decimal("1.05") ** 2)) < Decimal("1e-14")

        bond_ann = BondSpec(
            face_value=Decimal("1000"),
            redemption_value=Decimal("1000"),
            coupon_rate=Decimal("0.05"),
            coupon_frequency=CouponFrequency.ANNUAL,
            issue_date=date(2025, 1, 15),
            dated_date=date(2025, 1, 15),
            maturity_date=date(2030, 1, 15),
            day_count_convention=DayCountConvention.ACT_ACT_ICMA,
            compounding_convention=CompoundingConvention.ANNUAL,
        )
        c_price = price_bond_from_curve(bond_ann, date(2025, 1, 15), curve)
        assert abs(c_price.dirty_price - Decimal("1000")) < Decimal("1e-10")


def test_zero_curve_interpolation_and_flat_or_rejected_extrapolation():
    flat = YieldCurveSpec(
        as_of_date=date(2026, 1, 1),
        points=(
            YieldCurvePoint(Decimal("1"), Decimal("0.03")),
            YieldCurvePoint(Decimal("3"), Decimal("0.07")),
        ),
        interpolation_method=InterpolationMethod.LINEAR_ZERO,
        extrapolation_policy=ExtrapolationPolicy.FLAT,
    )

    assert interpolate_zero_rate(flat, Decimal("2")) == Decimal("0.05")
    assert interpolate_zero_rate(flat, Decimal("0.5")) == Decimal("0.03")
    assert interpolate_zero_rate(flat, Decimal("4")) == Decimal("0.07")

    reject = YieldCurveSpec(
        as_of_date=flat.as_of_date,
        points=flat.points,
        interpolation_method=InterpolationMethod.LINEAR_ZERO,
        extrapolation_policy=ExtrapolationPolicy.REJECT,
    )
    with pytest.raises(CurveExtrapolationError):
        interpolate_zero_rate(reject, Decimal("0.5"))
    with pytest.raises(CurveExtrapolationError):
        interpolate_zero_rate(reject, Decimal("4"))


# ---------------------------------------------------------------------------
# 7. Yield to maturity
# ---------------------------------------------------------------------------


def test_ytm_closed_form_zero_coupon_and_single_period_and_dirty_basis():
    # Zero-coupon 4Y bond priced at 735.02985280 -> exact YTM = (1000 / 735.02985280)^(1/4) - 1 = 8%
    zcb = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0"),
        coupon_frequency=CouponFrequency.ZERO,
        issue_date=date(2026, 1, 1),
        dated_date=date(2026, 1, 1),
        maturity_date=date(2030, 1, 1),
        day_count_convention=DayCountConvention.THIRTY_360_US,
        compounding_convention=CompoundingConvention.ANNUAL,
    )
    target_p = Decimal("1000") / (Decimal("1.08") ** 4)
    solved = solve_ytm(zcb, date(2026, 1, 1), target_p, price_basis=PriceBasis.CLEAN)
    assert abs(solved.ytm - Decimal("0.08")) < Decimal("1e-10")

    # Dirty-basis YTM on a mid-period coupon bond reproduces exact clean-basis YTM
    cpn_bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.07"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2032, 1, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
    )
    settle = date(2026, 5, 1)
    cd = calculate_clean_and_dirty_price(cpn_bond, settle, flat_yield=Decimal("0.0625"))
    s_clean = solve_ytm(cpn_bond, settle, cd.clean_price, price_basis=PriceBasis.CLEAN)
    s_dirty = solve_ytm(cpn_bond, settle, cd.dirty_price, price_basis=PriceBasis.DIRTY)
    assert abs(s_clean.ytm - Decimal("0.0625")) < Decimal("1e-8")
    assert abs(s_dirty.ytm - Decimal("0.0625")) < Decimal("1e-8")
    assert abs(s_clean.ytm - s_dirty.ytm) < Decimal("1e-8")


# ---------------------------------------------------------------------------
# 8 & 9. Duration and Convexity (including 0% yield boundary with allow_negative=False)
# ---------------------------------------------------------------------------


def test_duration_and_convexity_closed_form_and_zero_yield_boundary():
    # 5-year zero-coupon bond under semiannual periodic compounding at y = 6% (m = 2)
    # Wait: for ZERO coupon with PERIODIC compounding, divisor m = 1 (annual equivalent).
    # Independent formulas for single cash flow at T=5, m=1, y=0.06:
    # D_mac = 5
    # D_mod = 5 / 1.06
    # Convexity = 5 * (5 + 1) / (1.06^2) = 30 / 1.1236
    zcb = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0"),
        coupon_frequency=CouponFrequency.ZERO,
        issue_date=date(2026, 1, 1),
        dated_date=date(2026, 1, 1),
        maturity_date=date(2031, 1, 1),
        day_count_convention=DayCountConvention.THIRTY_360_US,
        compounding_convention=CompoundingConvention.ANNUAL,
    )
    dur = calculate_duration(zcb, date(2026, 1, 1), Decimal("0.06"), bump_bps=Decimal("1"))
    conv = calculate_convexity(zcb, date(2026, 1, 1), Decimal("0.06"), bump_bps=Decimal("1"))
    expected_d_mod = Decimal("5") / Decimal("1.06")
    expected_conv = Decimal("30") / (Decimal("1.06") ** 2)

    assert abs(dur.macaulay_duration - Decimal("5")) < Decimal("1e-7")
    assert abs(dur.modified_duration - expected_d_mod) < Decimal("1e-7")
    assert abs(dur.effective_duration - expected_d_mod) < Decimal("1e-4")
    assert abs(conv.convexity - expected_conv) < Decimal("1e-7")
    assert abs(conv.effective_convexity - expected_conv) < Decimal("1e-3")

    # Continuous compounding: D_mod == D_mac == T, Convexity == T^2 = 25
    zcb_cont = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0"),
        coupon_frequency=CouponFrequency.ZERO,
        issue_date=date(2026, 1, 1),
        dated_date=date(2026, 1, 1),
        maturity_date=date(2031, 1, 1),
        day_count_convention=DayCountConvention.THIRTY_360_US,
        compounding_convention=CompoundingConvention.CONTINUOUS,
    )
    dur_c = calculate_duration(zcb_cont, date(2026, 1, 1), Decimal("0.06"))
    conv_c = calculate_convexity(zcb_cont, date(2026, 1, 1), Decimal("0.06"))
    assert abs(dur_c.macaulay_duration - Decimal("5")) < Decimal("1e-7")
    assert abs(dur_c.modified_duration - Decimal("5")) < Decimal("1e-7")
    assert abs(conv_c.convexity - Decimal("25")) < Decimal("1e-7")

    # Regression check for BUG #2: y = 0% with allow_negative_yields=False MUST succeed
    val_zero = valuate_bond(zcb, date(2026, 1, 1), flat_yield=Decimal("0"), allow_negative_yields=False)
    assert val_zero.clean_price == Decimal("1000.00000000")
    assert abs(val_zero.risk_metrics.modified_duration - Decimal("5")) < Decimal("1e-7")
    assert abs(val_zero.risk_metrics.effective_duration - Decimal("5")) < Decimal("1e-4")
    assert abs(val_zero.risk_metrics.convexity - Decimal("30")) < Decimal("1e-7")
    assert abs(val_zero.risk_metrics.effective_convexity - Decimal("30")) < Decimal("0.05")


# ---------------------------------------------------------------------------
# 10. Demand elasticity (all 3 models + coupled yield elasticity)
# ---------------------------------------------------------------------------


def test_demand_elasticity_models_independent_formulas():
    # 1. Constant elasticity: Q0=1000, P0=100, e=-2.0 at P=110 -> Q = 1000 * (1.1)^(-2) = 826.44628099...
    iso_spec = ElasticitySpec(
        model_type=ElasticityModelType.CONSTANT_ELASTICITY,
        price_basis=PriceBasis.CLEAN,
        base_price=Decimal("100"),
        base_quantity=Decimal("1000"),
        elasticity_coefficient=Decimal("-2"),
    )
    pt_iso = evaluate_demand_response(iso_spec, Decimal("110"))
    expected_q = Decimal("1000") / Decimal("1.21")
    assert abs(pt_iso.projected_quantity - expected_q) < Decimal("1e-5")
    assert pt_iso.point_elasticity == Decimal("-2.00000000")

    # 2. Linear demand: Q0=1000, P0=100, e0=-2.0 at P=125 -> Q = 1000*(1 - 2*0.25) = 500
    # Slope dQ/dP = -2 * 10 = -20 -> point elasticity at (125, 500) = -20 * (125/500) = -5.0
    lin_spec = ElasticitySpec(
        model_type=ElasticityModelType.LINEAR,
        price_basis=PriceBasis.CLEAN,
        base_price=Decimal("100"),
        base_quantity=Decimal("1000"),
        elasticity_coefficient=Decimal("-2"),
        negative_quantity_policy=NegativeQuantityPolicy.REJECT_NEGATIVE,
    )
    pt_lin = evaluate_demand_response(lin_spec, Decimal("125"))
    assert pt_lin.projected_quantity == Decimal("500.000000")
    assert pt_lin.point_elasticity == Decimal("-5.00000000")

    # At P=160, Q = 1000*(1 - 1.2) = -200 -> rejected under REJECT_NEGATIVE, clamped to 0 under CLAMP_ZERO
    with pytest.raises(ElasticityDomainError):
        evaluate_demand_response(lin_spec, Decimal("160"))

    lin_clamp = ElasticitySpec(
        model_type=ElasticityModelType.LINEAR,
        price_basis=PriceBasis.CLEAN,
        base_price=Decimal("100"),
        base_quantity=Decimal("1000"),
        elasticity_coefficient=Decimal("-2"),
        negative_quantity_policy=NegativeQuantityPolicy.CLAMP_ZERO,
    )
    pt_clamped = evaluate_demand_response(lin_clamp, Decimal("160"))
    assert pt_clamped.projected_quantity == Decimal("0.000000")

    # 3. Piecewise regimes
    pw_spec = ElasticitySpec(
        model_type=ElasticityModelType.PIECEWISE,
        price_basis=PriceBasis.DIRTY,
        base_price=Decimal("1000"),
        base_quantity=Decimal("10000"),
        piecewise_regimes=(
            PiecewiseRegime(Decimal("1"), Decimal("1000"), Decimal("-1.0")),
            PiecewiseRegime(Decimal("1000"), None, Decimal("-2.5")),
        ),
    )
    assert evaluate_demand_response(pw_spec, Decimal("950")).point_elasticity == Decimal("-1.00000000")
    assert evaluate_demand_response(pw_spec, Decimal("1050")).point_elasticity == Decimal("-2.50000000")

    # Coupled yield elasticity check: on coupon date (clean==dirty), epsilon_y == -epsilon_d * D_mod
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.07"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2030, 1, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
    )
    base_val, pts = compute_elasticity_analysis(
        bond,
        date(2026, 1, 15),
        Decimal("0.07"),
        ElasticitySpec(
            model_type=ElasticityModelType.CONSTANT_ELASTICITY,
            price_basis=PriceBasis.DIRTY,
            base_price=Decimal("1000"),
            base_quantity=Decimal("10000"),
            elasticity_coefficient=Decimal("-1.5"),
        ),
        [Decimal("0")],
    )
    expected_ye = Decimal("1.5") * base_val.risk_metrics.modified_duration
    assert abs(pts[0].yield_elasticity_of_demand - expected_ye) < Decimal("1e-6")


@pytest.mark.parametrize(
    "compounding",
    [
        CompoundingConvention.ANNUAL,
        CompoundingConvention.PERIODIC,
        CompoundingConvention.CONTINUOUS,
    ],
)
def test_log_linear_curve_interpolation_respects_compounding(compounding: CompoundingConvention):
    curve = YieldCurveSpec(
        as_of_date=date(2026, 1, 1),
        points=(
            YieldCurvePoint(Decimal("1"), Decimal("0.04")),
            YieldCurvePoint(Decimal("2"), Decimal("0.06")),
        ),
        interpolation_method=InterpolationMethod.LOG_LINEAR_DF,
        extrapolation_policy=ExtrapolationPolicy.REJECT,
        compounding_convention=compounding,
    )

    t = Decimal("1.5")
    r1 = Decimal("0.04")
    r2 = Decimal("0.06")
    if compounding == CompoundingConvention.CONTINUOUS:
        ln_df1 = -r1
        ln_df2 = -r2 * Decimal("2")
    else:
        ln_df1 = (-(Decimal("1") + r1).ln())
        ln_df2 = -(Decimal("2") * (Decimal("1") + r2).ln())

    ln_df = ln_df1 + Decimal("0.5") * (ln_df2 - ln_df1)
    if compounding == CompoundingConvention.CONTINUOUS:
        expected = -ln_df / t
    else:
        expected = (-ln_df / t).exp() - Decimal("1")

    actual = interpolate_zero_rate(curve, t)
    assert abs(actual - expected) < Decimal("1e-12")


def test_three_day_short_stub_is_not_treated_as_regular():
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2026, 1, 1),
        dated_date=date(2026, 1, 1),
        first_coupon_date=date(2026, 1, 4),
        maturity_date=date(2027, 1, 1),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
    )
    periods = generate_coupon_schedule(bond)
    assert periods[0].stub_type == StubType.SHORT_FIRST
    assert periods[0].is_stub is True


def test_act_act_icma_when_issued_settlement_before_dated_date():
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 1),
        dated_date=date(2025, 7, 1),
        maturity_date=date(2026, 7, 1),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
    )
    settlement = date(2025, 6, 1)
    remaining = compute_remaining_cashflow_times(bond, settlement)
    assert remaining
    first_time = remaining[0][1]
    expected_days = Decimal((date(2026, 1, 1) - settlement).days)
    expected_reference_days = Decimal((date(2026, 1, 1) - bond.dated_date).days)
    assert first_time == expected_days / (Decimal(2) * expected_reference_days)

    accrued = calculate_accrued_interest_detail(bond, settlement)
    assert accrued.accrued_interest == Decimal("0")
    assert accrued.accrued_day_count_fraction == Decimal("0")

    valuation = valuate_bond(bond, settlement, flat_yield=Decimal("0.06"))
    assert valuation.dirty_price.is_finite() and valuation.dirty_price > Decimal("0")
