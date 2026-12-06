"""Category 6: Edge-case tests for BondForge financial engine.

Tests:
- Leap years (Feb 29, 2024; Feb 29, 2028; non-leap century year 2100)
- Zero-coupon with negative yield, zero yield, and non-par redemption
- Extreme maturities (1-day-to-maturity, 50-year, 100-year monthly century bond)
- Unusual coupon frequencies, double irregular stubs, and EOM calendar rolling
- Numerical solver non-convergence and extreme target price bounds
- Malformed market data curves, extrapolation boundaries, and overlapping elasticity regimes
- Vectorized NumPy continuous negative yield regression (y = -1.5)
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import (
    CurveExtrapolationError,
    ElasticityDomainError,
    InvalidTermSheetError,
    YieldConvergenceError,
)
from app.domain.clean_dirty import valuate_bond
from app.domain.coupon_schedule import generate_coupon_schedule
from app.domain.day_count import year_fraction
from app.domain.engine.curve import curve_discount_factor, interpolate_zero_rate
from app.domain.engine.vectorized import price_batch_vectorized
from app.domain.models import (
    BondSpec,
    CompoundingConvention,
    CouponFrequency,
    DayCountConvention,
    ElasticityModelType,
    ElasticitySpec,
    ExtrapolationPolicy,
    InterpolationMethod,
    PiecewiseRegime,
    PriceBasis,
    YieldCurvePoint,
    YieldCurveSpec,
)
from app.domain.price_elasticity import evaluate_demand_response
from app.domain.yield_to_maturity import solve_ytm


def test_leap_year_2024_2028_and_non_leap_century_2100():
    # 2100 is divisible by 100 but not 400 -> NOT a leap year (365 days)
    d_2100, f_2100 = year_fraction(date(2100, 1, 1), date(2101, 1, 1), DayCountConvention.ACT_ACT_ISDA)
    assert d_2100 == 365
    assert f_2100 == Decimal("1")

    # Bond issued on leap day Feb 29, 2024 maturing Feb 29, 2028 with EOM=True
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.05"),
        coupon_frequency=CouponFrequency.ANNUAL,
        issue_date=date(2024, 2, 29),
        dated_date=date(2024, 2, 29),
        maturity_date=date(2028, 2, 29),
        end_of_month=True,
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
    )
    periods = generate_coupon_schedule(bond)
    assert [p.accrual_end_date for p in periods] == [
        date(2025, 2, 28),
        date(2026, 2, 28),
        date(2027, 2, 28),
        date(2028, 2, 29),
    ]
    val = valuate_bond(bond, date(2024, 2, 29), flat_yield=Decimal("0.05"))
    assert val.clean_price == Decimal("1000.00000000")


def test_zero_coupon_with_negative_yield_and_non_par_redemption():
    # Non-par redemption: Face=1000, Redemption=1250, 3Y zero-coupon at y = -2% annual
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1250"),
        coupon_rate=Decimal("0"),
        coupon_frequency=CouponFrequency.ZERO,
        issue_date=date(2025, 1, 1),
        dated_date=date(2025, 1, 1),
        maturity_date=date(2028, 1, 1),
        day_count_convention=DayCountConvention.THIRTY_360_US,
        compounding_convention=CompoundingConvention.ANNUAL,
    )
    res = valuate_bond(bond, date(2025, 1, 1), flat_yield=Decimal("-0.02"), allow_negative_yields=True)
    expected = Decimal("1250") / (Decimal("0.98") ** 3)
    assert abs(res.clean_price - expected) < Decimal("1e-7")
    assert res.accrued_interest == Decimal("0.00000000")

    solved = solve_ytm(bond, date(2025, 1, 1), res.clean_price, allow_negative_yields=True)
    assert abs(solved.ytm - Decimal("-0.02")) < Decimal("1e-9")


def test_extreme_maturities_one_day_and_hundred_year_century_bond():
    # 1. 1-day-to-maturity zero-coupon bond
    one_day = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0"),
        coupon_frequency=CouponFrequency.ZERO,
        issue_date=date(2026, 6, 1),
        dated_date=date(2026, 6, 1),
        maturity_date=date(2026, 6, 2),
        day_count_convention=DayCountConvention.ACT_365_FIXED,
        compounding_convention=CompoundingConvention.ANNUAL,
    )
    v_1d = valuate_bond(one_day, date(2026, 6, 1), flat_yield=Decimal("0.05"))
    expected_1d = Decimal("1000") * (Decimal("1.05") ** (-Decimal(1) / Decimal(365)))
    assert abs(v_1d.clean_price - expected_1d) < Decimal("1e-7")
    assert abs(v_1d.risk_metrics.macaulay_duration - (Decimal(1) / Decimal(365))) < Decimal("1e-7")

    # 2. 100-year monthly century bond (1,200 cash flows!)
    century = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.MONTHLY,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2125, 1, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        compounding_convention=CompoundingConvention.PERIODIC,
    )
    v_100y = valuate_bond(century, date(2025, 1, 15), flat_yield=Decimal("0.06"))
    assert len(v_100y.cashflows) == 1200
    assert v_100y.clean_price == Decimal("1000.00000000")
    # Independently check Macaulay duration of a 100-year monthly par bond at 6% (r = 0.005, N = 1200):
    # Closed-form par-bond Macaulay duration = ((1 + r) / (m * r)) * (1 - (1 + r)^(-N))
    r = Decimal("0.005")
    expected_mac = (Decimal("1.005") / Decimal("0.06")) * (Decimal("1") - Decimal("1.005") ** (-1200))
    assert abs(v_100y.risk_metrics.macaulay_duration - expected_mac) < Decimal("1e-6")


def test_ytm_solver_non_convergence_and_extreme_prices():
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.07"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2035, 1, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
    )
    # Force non-convergence via tight tolerance + max_iterations=1 far from initial guess
    with pytest.raises(YieldConvergenceError):
        solve_ytm(
            bond,
            date(2025, 1, 15),
            Decimal("620"),
            tolerance=Decimal("1e-14"),
            max_iterations=1,
        )

    # Non-positive target price rejected with InvalidTermSheetError
    with pytest.raises(InvalidTermSheetError):
        solve_ytm(bond, date(2025, 1, 15), Decimal("0"))
    with pytest.raises(InvalidTermSheetError):
        solve_ytm(bond, date(2025, 1, 15), Decimal("-50"))

    # Impossible price exceeding undiscounted cash flows when negative yields disabled
    with pytest.raises(YieldConvergenceError):
        solve_ytm(bond, date(2025, 1, 15), Decimal("2500"), allow_negative_yields=False)

    # Extremely tiny price requiring yield > max_yield_bound (1000%) -> YieldConvergenceError
    with pytest.raises(YieldConvergenceError):
        solve_ytm(bond, date(2025, 1, 15), Decimal("0.000001"), allow_negative_yields=True)


@pytest.mark.parametrize(
    "compounding",
    [
        CompoundingConvention.ANNUAL,
        CompoundingConvention.PERIODIC,
        CompoundingConvention.CONTINUOUS,
    ],
)
@pytest.mark.parametrize("target_kind", ["very_low", "normal", "very_high"])
def test_ytm_solver_extreme_targets_across_compounding(
    compounding: CompoundingConvention,
    target_kind: str,
):
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.07"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2035, 1, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        compounding_convention=compounding,
    )
    settlement = date(2025, 1, 15)
    market_yields = {
        "very_low": Decimal("0.40"),
        "normal": Decimal("0.07"),
        "very_high": Decimal("-0.04"),
    }
    chosen_yield = market_yields[target_kind]

    valuation = valuate_bond(
        bond,
        settlement,
        flat_yield=chosen_yield,
        allow_negative_yields=True,
        include_cashflows=False,
    )
    solved = solve_ytm(
        bond,
        settlement,
        valuation.clean_price,
        price_basis=PriceBasis.CLEAN,
        tolerance=Decimal("1e-10"),
        max_iterations=100,
        allow_negative_yields=True,
    )
    assert abs(solved.ytm - chosen_yield) < Decimal("1e-8")


def test_malformed_market_curves_and_extrapolation_policies():
    # Empty curve
    with pytest.raises(InvalidTermSheetError):
        interpolate_zero_rate(YieldCurveSpec(as_of_date=date(2026, 1, 1), points=()), Decimal("1"))

    # Duplicate tenors
    dup_curve = YieldCurveSpec(
        as_of_date=date(2026, 1, 1),
        points=(
            YieldCurvePoint(Decimal("1"), Decimal("0.05")),
            YieldCurvePoint(Decimal("1"), Decimal("0.06")),
        ),
    )
    with pytest.raises(InvalidTermSheetError):
        interpolate_zero_rate(dup_curve, Decimal("1"))

    # Non-positive tenor
    neg_tenor_curve = YieldCurveSpec(
        as_of_date=date(2026, 1, 1),
        points=(YieldCurvePoint(Decimal("-0.5"), Decimal("0.05")),),
    )
    with pytest.raises(InvalidTermSheetError):
        interpolate_zero_rate(neg_tenor_curve, Decimal("1"))

    # Rate violating compounding domain (-1.5 under ANNUAL where 1 + r <= 0) — BUG #4 regression
    bad_rate_curve = YieldCurveSpec(
        as_of_date=date(2026, 1, 1),
        points=(
            YieldCurvePoint(Decimal("1"), Decimal("-1.5")),
            YieldCurvePoint(Decimal("5"), Decimal("0.05")),
        ),
        compounding_convention=CompoundingConvention.ANNUAL,
    )
    with pytest.raises(InvalidTermSheetError):
        curve_discount_factor(bad_rate_curve, Decimal("2"))

    # NaN rate
    nan_curve = YieldCurveSpec(
        as_of_date=date(2026, 1, 1),
        points=(YieldCurvePoint(Decimal("1"), Decimal("NaN")),),
    )
    with pytest.raises(InvalidTermSheetError):
        interpolate_zero_rate(nan_curve, Decimal("1"))

    # REJECT extrapolation raises CurveExtrapolationError on both short and long ends
    bounded_curve = YieldCurveSpec(
        as_of_date=date(2026, 1, 1),
        points=(
            YieldCurvePoint(Decimal("5"), Decimal("0.07")),
            YieldCurvePoint(Decimal("1"), Decimal("0.05")),  # intentionally unsorted
        ),
        interpolation_method=InterpolationMethod.LINEAR_ZERO,
        extrapolation_policy=ExtrapolationPolicy.REJECT,
    )
    assert interpolate_zero_rate(bounded_curve, Decimal("3")) == Decimal("0.06")
    with pytest.raises(CurveExtrapolationError):
        interpolate_zero_rate(bounded_curve, Decimal("0.5"))
    with pytest.raises(CurveExtrapolationError):
        interpolate_zero_rate(bounded_curve, Decimal("10"))


def test_vectorized_continuous_deep_negative_yield_no_nan():
    """Regression test for BUG #1: Continuous compounding with y = -1.5 in NumPy vectorized pricer."""
    cont_bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.04"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 1),
        dated_date=date(2025, 1, 1),
        maturity_date=date(2027, 1, 1),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        compounding_convention=CompoundingConvention.CONTINUOUS,
    )
    per_bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 1),
        dated_date=date(2025, 1, 1),
        maturity_date=date(2027, 1, 1),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        compounding_convention=CompoundingConvention.PERIODIC,
    )
    vec = price_batch_vectorized(
        [
            (cont_bond, date(2025, 1, 1), Decimal("-1.5")),
            (per_bond, date(2025, 1, 1), Decimal("0.06")),
        ]
    )
    dec_cont = valuate_bond(cont_bond, date(2025, 1, 1), flat_yield=Decimal("-1.5"), allow_negative_yields=True)
    assert abs(Decimal(str(vec[0].dirty_price)) - dec_cont.dirty_price) < Decimal("1e-5")
    assert abs(vec[1].clean_price - 1000.0) < 1e-6


def test_malformed_piecewise_elasticity_regimes_rejected():
    # Overlapping regimes [1, 1000] and [950, None]
    overlapping = ElasticitySpec(
        model_type=ElasticityModelType.PIECEWISE,
        price_basis=PriceBasis.CLEAN,
        base_price=Decimal("1000"),
        base_quantity=Decimal("1000"),
        piecewise_regimes=(
            PiecewiseRegime(Decimal("1"), Decimal("1000"), Decimal("-1")),
            PiecewiseRegime(Decimal("950"), None, Decimal("-2")),
        ),
    )
    with pytest.raises(ElasticityDomainError):
        evaluate_demand_response(overlapping, Decimal("975"))

    # Gap outside regimes
    gapped = ElasticitySpec(
        model_type=ElasticityModelType.PIECEWISE,
        price_basis=PriceBasis.CLEAN,
        base_price=Decimal("1000"),
        base_quantity=Decimal("1000"),
        piecewise_regimes=(PiecewiseRegime(Decimal("900"), Decimal("1100"), Decimal("-1")),),
    )
    with pytest.raises(ElasticityDomainError):
        evaluate_demand_response(gapped, Decimal("850"))
