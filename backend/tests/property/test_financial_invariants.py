"""Categories 3 & 4: Mathematical invariants and Hypothesis property-based tests.

Validates all core BondForge system invariants over randomly generated valid
and invalid bond specifications, settlement dates, compounding modes, day-count
conventions, and yield regimes.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings, strategies as st

from app.core.exceptions import BondForgeError, InvalidTermSheetError, SettlementDateError
from app.domain.clean_dirty import valuate_bond
from app.domain.engine.vectorized import price_batch_vectorized
from app.domain.models import (
    BondSpec,
    CompoundingConvention,
    CouponFrequency,
    DayCountConvention,
    ElasticityModelType,
    ElasticitySpec,
    PriceBasis,
)
from app.domain.price_elasticity import compute_elasticity_analysis
from app.domain.sensitivity import compute_rate_sensitivity
from app.domain.yield_to_maturity import solve_ytm


@st.composite
def valid_bond_and_settlement(draw, *, include_zero_coupon: bool = True, allow_ex_div: bool = False):
    face = Decimal(draw(st.integers(min_value=100, max_value=10000)))
    redemption_mult = draw(st.sampled_from([Decimal("1"), Decimal("1"), Decimal("1.05")]))
    redemption = face * redemption_mult

    freqs = [
        CouponFrequency.ANNUAL,
        CouponFrequency.SEMI_ANNUAL,
        CouponFrequency.QUARTERLY,
        CouponFrequency.MONTHLY,
    ]
    if include_zero_coupon:
        freqs.append(CouponFrequency.ZERO)
    freq = draw(st.sampled_from(freqs))

    if freq == CouponFrequency.ZERO:
        coupon_rate = Decimal("0")
    else:
        coupon_bps = draw(st.integers(min_value=50, max_value=1400))
        coupon_rate = Decimal(coupon_bps) / Decimal("10000")

    dcc = draw(
        st.sampled_from(
            [
                DayCountConvention.ACT_ACT_ICMA,
                DayCountConvention.ACT_ACT_ISDA,
                DayCountConvention.ACT_365_FIXED,
                DayCountConvention.ACT_360,
                DayCountConvention.THIRTY_360_US,
                DayCountConvention.THIRTY_E_360,
            ]
        )
    )
    comp = draw(
        st.sampled_from(
            [
                CompoundingConvention.PERIODIC,
                CompoundingConvention.ANNUAL,
                CompoundingConvention.CONTINUOUS,
            ]
        )
    )
    start_year = draw(st.integers(min_value=2023, max_value=2026))
    start_month = draw(st.integers(min_value=1, max_value=12))
    start_day = draw(st.integers(min_value=1, max_value=28))
    years = draw(st.integers(min_value=1, max_value=15))
    issue = date(start_year, start_month, start_day)
    maturity = date(start_year + years, start_month, start_day)
    max_offset = max(1, (maturity - issue).days - 2)
    settle_offset = draw(st.integers(min_value=0, max_value=min(max_offset, 500)))
    settle = issue + timedelta(days=settle_offset)
    ex_div = draw(st.integers(min_value=0, max_value=7)) if (allow_ex_div and freq != CouponFrequency.ZERO) else 0

    bond = BondSpec(
        face_value=face,
        redemption_value=redemption,
        coupon_rate=coupon_rate,
        coupon_frequency=freq,
        issue_date=issue,
        dated_date=issue,
        maturity_date=maturity,
        day_count_convention=dcc,
        compounding_convention=comp,
        ex_dividend_days=ex_div,
    )
    return bond, settle


@settings(max_examples=50, deadline=None)
@given(
    data=valid_bond_and_settlement(include_zero_coupon=True, allow_ex_div=True),
    y1_bps=st.integers(min_value=-200, max_value=1500),
    dy_bps=st.integers(min_value=5, max_value=400),
)
def test_positivity_monotonicity_dcf_sum_and_clean_dirty_invariants(data, y1_bps, dy_bps):
    """Invariants 1, 2, 3, 4:
    - Dirty price > 0 for positive cash flows and valid yields.
    - Increasing yield strictly decreases dirty price.
    - Dirty price equals sum of discounted cash flows.
    - Dirty price == clean price + accrued interest (including ex-dividend).
    """
    bond, settle = data
    y1 = Decimal(y1_bps) / Decimal("10000")
    y2 = Decimal(y1_bps + dy_bps) / Decimal("10000")

    v1 = valuate_bond(bond, settle, flat_yield=y1, allow_negative_yields=True)
    v2 = valuate_bond(bond, settle, flat_yield=y2, allow_negative_yields=True)

    # 1. Positivity
    assert v1.dirty_price > Decimal("0")
    assert v2.dirty_price > Decimal("0")

    # 2. Strict price-yield monotonicity
    assert v2.dirty_price < v1.dirty_price

    # 3. Price equals sum of discounted cash flows (within sum-of-rounded-items tolerance)
    pv_sum = sum((cf.present_value or Decimal("0") for cf in v1.cashflows), Decimal("0"))
    tol_pv = Decimal("1e-7") * max(1, len(v1.cashflows))
    assert abs(pv_sum - v1.dirty_price) <= tol_pv

    # 4. Dirty == Clean + Accrued
    assert abs((v1.clean_price + v1.accrued_interest) - v1.dirty_price) <= Decimal("1e-7")

    # Risk metrics positivity
    assert v1.risk_metrics.macaulay_duration > Decimal("0")
    assert v1.risk_metrics.modified_duration > Decimal("0")
    assert v1.risk_metrics.convexity > Decimal("0")
    assert v1.risk_metrics.dv01 > Decimal("0")


@settings(max_examples=40, deadline=None)
@given(
    data=valid_bond_and_settlement(include_zero_coupon=True, allow_ex_div=False),
    y_bps=st.integers(min_value=-150, max_value=1400),
    basis=st.sampled_from([PriceBasis.CLEAN, PriceBasis.DIRTY]),
)
def test_ytm_solver_reproduces_observed_price_within_tolerance(data, y_bps, basis):
    """Invariant 5: YTM reproduces observed price within configured tolerance (CLEAN & DIRTY)."""
    bond, settle = data
    y = Decimal(y_bps) / Decimal("10000")
    val = valuate_bond(bond, settle, flat_yield=y, allow_negative_yields=True)
    observed_price = val.clean_price if basis == PriceBasis.CLEAN else val.dirty_price

    tol = Decimal("1e-11")
    solved = solve_ytm(
        bond,
        settle,
        observed_price,
        price_basis=basis,
        tolerance=tol,
        allow_negative_yields=True,
    )
    assert abs(solved.ytm - y) < Decimal("1e-7")
    re_val = valuate_bond(bond, settle, flat_yield=solved.ytm, allow_negative_yields=True)
    re_price = re_val.clean_price if basis == PriceBasis.CLEAN else re_val.dirty_price
    assert abs(re_price - observed_price) <= Decimal("1e-6")


@settings(max_examples=30, deadline=None)
@given(
    data=valid_bond_and_settlement(include_zero_coupon=True),
    y_bps=st.integers(min_value=0, max_value=1200),
)
def test_identical_inputs_produce_bit_identical_outputs(data, y_bps):
    """Invariant 6: Determinism across repeated evaluations."""
    bond, settle = data
    y = Decimal(y_bps) / Decimal("10000")

    r1 = valuate_bond(bond, settle, flat_yield=y, allow_negative_yields=False)
    r2 = valuate_bond(bond, settle, flat_yield=y, allow_negative_yields=False)
    assert r1 == r2


@settings(max_examples=25, deadline=None)
@given(
    portfolio=st.lists(
        st.tuples(
            valid_bond_and_settlement(include_zero_coupon=True),
            st.integers(min_value=-150, max_value=1200),
        ),
        min_size=1,
        max_size=6,
    )
)
def test_batch_vectorized_matches_individual_decimal_valuations(portfolio):
    """Invariant 7: Batch vectorized engine matches individual Decimal valuations across mixed portfolios."""
    batch_inputs = [(bond, settle, Decimal(y_bps) / Decimal("10000")) for (bond, settle), y_bps in portfolio]
    batch_results = price_batch_vectorized(batch_inputs)
    assert len(batch_results) == len(batch_inputs)

    for idx, ((bond, settle, y), b_res) in enumerate(zip(batch_inputs, batch_results, strict=True)):
        indiv = valuate_bond(bond, settle, flat_yield=y, allow_negative_yields=True)
        rel_tol = max(Decimal("1e-6"), indiv.dirty_price * Decimal("1e-9"))
        assert b_res.index == idx
        assert abs(Decimal(str(b_res.dirty_price)) - indiv.dirty_price) <= rel_tol
        assert abs(Decimal(str(b_res.clean_price)) - indiv.clean_price) <= rel_tol
        assert abs(Decimal(str(b_res.accrued_interest)) - indiv.accrued_interest) <= rel_tol
        assert abs(Decimal(str(b_res.macaulay_duration)) - indiv.risk_metrics.macaulay_duration) <= Decimal("1e-6")
        assert abs(Decimal(str(b_res.modified_duration)) - indiv.risk_metrics.modified_duration) <= Decimal("1e-6")
        assert abs(Decimal(str(b_res.convexity)) - indiv.risk_metrics.convexity) <= Decimal("1e-5")


@settings(max_examples=30, deadline=None)
@given(
    data=valid_bond_and_settlement(include_zero_coupon=True),
    y_bps=st.integers(min_value=250, max_value=1000),
    shock=st.sampled_from([Decimal("-150"), Decimal("-50"), Decimal("50"), Decimal("150")]),
)
def test_convexity_exceeds_linear_duration_approximation_and_improves_accuracy(data, y_bps, shock):
    """Positive convexity guarantees exact price lies above duration tangent and 2nd-order reduces error."""
    bond, settle = data
    y = Decimal(y_bps) / Decimal("10000")
    _, scenarios = compute_rate_sensitivity(bond, settle, y, [shock])
    sc = scenarios[0]
    assert sc.exact_clean_price >= sc.duration_approx_price - Decimal("1e-6")
    assert abs(sc.duration_convexity_approx_error) <= abs(sc.duration_approx_error) + Decimal("1e-6")


@settings(max_examples=25, deadline=None)
@given(
    data=valid_bond_and_settlement(include_zero_coupon=False),
    y_bps=st.integers(min_value=300, max_value=900),
)
def test_zero_elasticity_preserves_quantity(data, y_bps):
    bond, settle = data
    y = Decimal(y_bps) / Decimal("10000")
    base = valuate_bond(bond, settle, flat_yield=y)
    spec = ElasticitySpec(
        model_type=ElasticityModelType.CONSTANT_ELASTICITY,
        price_basis=PriceBasis.CLEAN,
        base_price=base.clean_price,
        base_quantity=Decimal("10000"),
        elasticity_coefficient=Decimal("0"),
    )
    _, pts = compute_elasticity_analysis(bond, settle, y, spec, [Decimal("-100"), Decimal("100")])
    for pt in pts:
        assert pt.projected_quantity == Decimal("10000.000000")
        assert pt.quantity_delta == Decimal("0.000000")


@settings(max_examples=30, deadline=None)
@given(
    bad_case=st.sampled_from(
        [
            "non_positive_face",
            "negative_coupon",
            "zero_freq_nonzero_coupon",
            "maturity_le_dated",
            "matured_settlement",
            "pre_issue_settlement",
            "yield_below_periodic_bound",
            "nan_yield",
        ]
    ),
    mag=st.integers(min_value=1, max_value=500),
)
def test_invalid_inputs_never_silently_succeed(bad_case, mag):
    """Invariant 8: Invalid inputs must always raise structured domain errors, never produce silent output."""
    base = dict(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2030, 1, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
    )
    settle = date(2026, 1, 15)
    yld = Decimal("0.06")

    if bad_case == "non_positive_face":
        base["face_value"] = Decimal(-mag) if mag > 1 else Decimal("0")
    elif bad_case == "negative_coupon":
        base["coupon_rate"] = -Decimal(mag) / Decimal("10000")
    elif bad_case == "zero_freq_nonzero_coupon":
        base["coupon_frequency"] = CouponFrequency.ZERO
        base["coupon_rate"] = Decimal(mag) / Decimal("10000")
    elif bad_case == "maturity_le_dated":
        base["maturity_date"] = base["dated_date"] - timedelta(days=mag % 30)
    elif bad_case == "matured_settlement":
        settle = base["maturity_date"] + timedelta(days=mag % 365)
    elif bad_case == "pre_issue_settlement":
        settle = base["issue_date"] - timedelta(days=mag)
    elif bad_case == "yield_below_periodic_bound":
        yld = Decimal("-2") - Decimal(mag) / Decimal("100")
    elif bad_case == "nan_yield":
        yld = Decimal("NaN")

    bond = BondSpec(**base)
    with pytest.raises((InvalidTermSheetError, SettlementDateError, BondForgeError)):
        valuate_bond(bond, settle, flat_yield=yld)
