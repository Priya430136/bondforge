from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import InvalidTermSheetError, SettlementDateError, YieldConvergenceError
from app.domain.accrued_interest import calculate_accrued_interest_detail
from app.domain.clean_dirty import calculate_clean_and_dirty_price, valuate_bond
from app.domain.convexity import calculate_convexity
from app.domain.coupon_schedule import generate_coupon_schedule
from app.domain.duration import calculate_duration
from app.domain.engine.vectorized import (
    VECTOR_PARITY_ABSOLUTE_TOLERANCE,
    VECTOR_PARITY_RELATIVE_TOLERANCE,
    price_batch_vectorized,
)
from app.domain.models import (
    BondSpec,
    CompoundingConvention,
    CouponFrequency,
    DayCountConvention,
    ElasticityModelType,
    ElasticitySpec,
    PriceBasis,
    StubType,
)
from app.domain.price_elasticity import compute_elasticity_analysis, evaluate_demand_response
from app.domain.yield_to_maturity import solve_ytm


def _par_bond() -> BondSpec:
    return BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.075"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2030, 1, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        compounding_convention=CompoundingConvention.PERIODIC,
    )


def test_par_bond_prices_at_exact_par_on_coupon_date():
    bond = _par_bond()
    result = valuate_bond(bond, date(2026, 1, 15), flat_yield=Decimal("0.075"))
    assert result.accrued_interest == Decimal("0.00000000")
    assert result.clean_price == Decimal("1000.00000000")
    assert result.dirty_price == Decimal("1000.00000000")
    assert result.clean_price_per_100 == Decimal("100.00000000")

    cd = calculate_clean_and_dirty_price(bond, date(2026, 1, 15), flat_yield=Decimal("0.075"), units=Decimal("10"))
    assert cd.invoice_amount == Decimal("10000.00000000")


def test_irregular_first_and_last_stubs():
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 3, 1),
        dated_date=date(2025, 3, 1),
        first_coupon_date=date(2025, 7, 15),
        last_coupon_date=date(2027, 7, 15),
        maturity_date=date(2027, 10, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
    )
    periods = generate_coupon_schedule(bond)
    assert periods[0].stub_type == StubType.SHORT_FIRST
    assert periods[-1].stub_type == StubType.SHORT_LAST

    accrued = calculate_accrued_interest_detail(bond, date(2025, 5, 1), periods=periods)
    assert accrued.accrued_interest > Decimal("0")


def test_matured_bond_and_negative_yield_domain_rules():
    bond = _par_bond()
    with pytest.raises(SettlementDateError):
        valuate_bond(bond, date(2030, 1, 15), flat_yield=Decimal("0.05"))

    # Valid negative yield above periodic lower bound (-2.0) succeeds when allowed
    neg_val = valuate_bond(bond, date(2026, 1, 15), flat_yield=Decimal("-0.01"), allow_negative_yields=True)
    assert neg_val.clean_price > Decimal("1000")

    # Negative yield rejected when explicitly disallowed
    with pytest.raises(InvalidTermSheetError):
        valuate_bond(bond, date(2026, 1, 15), flat_yield=Decimal("-0.01"), allow_negative_yields=False)

    # Boundary violation (1 + y/m <= 0) always rejected
    with pytest.raises(InvalidTermSheetError):
        valuate_bond(bond, date(2026, 1, 15), flat_yield=Decimal("-2.0"))


def test_zero_coupon_bond_closed_form():
    bond = BondSpec(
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
    result = valuate_bond(bond, date(2026, 1, 1), flat_yield=Decimal("0.08"))
    expected = Decimal("1000") / (Decimal("1.08") ** 5)
    assert abs(result.clean_price - expected) < Decimal("1e-7")

    dur = calculate_duration(bond, date(2026, 1, 1), Decimal("0.08"))
    conv = calculate_convexity(bond, date(2026, 1, 1), Decimal("0.08"))
    assert abs(dur.macaulay_duration - Decimal("5")) < Decimal("1e-7")
    assert conv.convexity > Decimal("0")


def test_ytm_solver_roundtrip_and_unbracketable_error():
    bond = _par_bond()
    settle = date(2026, 4, 10)
    target_yield = Decimal("0.08125")
    val = valuate_bond(bond, settle, flat_yield=target_yield)

    solved = solve_ytm(bond, settle, val.clean_price, price_basis=PriceBasis.CLEAN)
    assert abs(solved.ytm - target_yield) < Decimal("1e-9")
    assert solved.residual < Decimal("1e-10")

    with pytest.raises(YieldConvergenceError):
        solve_ytm(bond, settle, Decimal("5000000"), price_basis=PriceBasis.CLEAN, allow_negative_yields=False)


def test_vectorized_numpy_matches_decimal_engine():
    bond = _par_bond()
    settle = date(2026, 4, 10)
    yields = [Decimal("0.05"), Decimal("0.075"), Decimal("0.105")]

    vec = price_batch_vectorized([(bond, settle, y) for y in yields])
    for idx, y in enumerate(yields):
        dec_val = valuate_bond(bond, settle, flat_yield=y)
        assert abs(Decimal(str(vec[idx].dirty_price)) - dec_val.dirty_price) < Decimal("1e-7")
        assert abs(Decimal(str(vec[idx].modified_duration)) - dec_val.risk_metrics.modified_duration) < Decimal("1e-7")
        assert abs(Decimal(str(vec[idx].convexity)) - dec_val.risk_metrics.convexity) < Decimal("1e-6")


def test_vectorized_parity_across_coupon_frequency_day_count_and_compounding():
    bonds = [
        _par_bond(),
        BondSpec(
            face_value=Decimal("1000"),
            redemption_value=Decimal("1025"),
            coupon_rate=Decimal("0"),
            coupon_frequency=CouponFrequency.ZERO,
            issue_date=date(2025, 1, 15),
            dated_date=date(2025, 1, 15),
            maturity_date=date(2030, 1, 15),
            day_count_convention=DayCountConvention.ACT_365_FIXED,
            compounding_convention=CompoundingConvention.ANNUAL,
        ),
        BondSpec(
            face_value=Decimal("1000"),
            redemption_value=Decimal("1000"),
            coupon_rate=Decimal("0.0525"),
            coupon_frequency=CouponFrequency.ANNUAL,
            issue_date=date(2024, 3, 15),
            dated_date=date(2024, 3, 15),
            maturity_date=date(2031, 3, 15),
            day_count_convention=DayCountConvention.THIRTY_E_360,
            compounding_convention=CompoundingConvention.CONTINUOUS,
        ),
    ]
    settlement_dates = [date(2026, 4, 10), date(2026, 4, 10), date(2026, 4, 10)]
    yields = [Decimal("0.071"), Decimal("0.045"), Decimal("0.058")]
    vectorized = price_batch_vectorized(
        list(zip(bonds, settlement_dates, yields, strict=True)),
    )

    fields = (
        ("dirty_price", lambda value: value.dirty_price),
        ("clean_price", lambda value: value.clean_price),
        ("accrued_interest", lambda value: value.accrued_interest),
        ("macaulay_duration", lambda value: value.risk_metrics.macaulay_duration),
        ("modified_duration", lambda value: value.risk_metrics.modified_duration),
        ("convexity", lambda value: value.risk_metrics.convexity),
        ("dv01", lambda value: value.risk_metrics.dv01),
    )
    for index, (bond, settle, yld) in enumerate(zip(bonds, settlement_dates, yields, strict=True)):
        exact = valuate_bond(bond, settle, flat_yield=yld, include_cashflows=False)
        vec = vectorized[index]
        assert vec.index == index
        for field, exact_value in fields:
            reference = exact_value(exact)
            candidate = Decimal(str(getattr(vec, field)))
            tolerance = max(
                VECTOR_PARITY_ABSOLUTE_TOLERANCE,
                VECTOR_PARITY_RELATIVE_TOLERANCE * max(abs(reference), abs(candidate)),
            )
            assert abs(candidate - reference) <= tolerance, field


def test_decoupled_and_coupled_elasticity():
    bond = _par_bond()
    settle = date(2026, 1, 15)
    spec = ElasticitySpec(
        model_type=ElasticityModelType.CONSTANT_ELASTICITY,
        price_basis=PriceBasis.CLEAN,
        base_price=Decimal("1000"),
        base_quantity=Decimal("50000"),
        elasticity_coefficient=Decimal("-1.5"),
    )
    assert spec.is_calibrated_market_data is False

    standalone = evaluate_demand_response(spec, Decimal("1000"))
    assert standalone.projected_quantity == Decimal("50000.000000")

    _, points = compute_elasticity_analysis(
        bond,
        settle,
        Decimal("0.075"),
        spec,
        [Decimal("-100"), Decimal("0"), Decimal("100")],
    )
    assert points[0].projected_quantity < Decimal("50000")
    assert points[1].projected_quantity == Decimal("50000.000000")
    assert points[2].projected_quantity > Decimal("50000")
    assert points[1].yield_elasticity_of_demand > Decimal("0")
