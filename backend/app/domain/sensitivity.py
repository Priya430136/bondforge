"""Module 13: Interest-Rate Sensitivity Analysis.

Evaluates full revaluation of a bond across an explicit grid of parallel yield
shocks ``Delta_y`` and compares exact repricing against Taylor approximations:

1. Exact full revaluation:
   ``P_exact(y_0 + Delta_y)`` (dirty and clean price)
2. First-order (Duration) linear tangent approximation:
   ``P_approx_1 = P_dirty(y_0) * (1 - D_mod * Delta_y) - AI``
3. Second-order (Duration + Convexity) quadratic approximation:
   ``P_approx_2 = P_dirty(y_0) * (1 - D_mod * Delta_y + 0.5 * C * (Delta_y)^2) - AI``

Also provides a ``NumPy`` vectorized sensitivity grid evaluator for large
numerical sweep grids while preserving exact ``Decimal`` revaluation for audit APIs.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

from app.core.exceptions import InvalidTermSheetError
from app.core.precision import financial_context, quantize_decimal
from app.domain.accrued_interest import calculate_accrued_interest_detail
from app.domain.cashflows import compute_remaining_cashflow_times, generate_cashflows
from app.domain.clean_dirty import valuate_bond
from app.domain.coupon_schedule import generate_coupon_schedule
from app.domain.discounting import vectorized_discount_factors
from app.domain.models import (
    BondSpec,
    RoundingConfig,
    SensitivityScenario,
    ValuationResult,
)
from app.domain.pricing import price_bond_from_yield
from app.domain.validation import validate_bond_term_sheet, validate_settlement_date, validate_yield_domain


def compute_rate_sensitivity(
    bond: BondSpec,
    settlement_date: date,
    base_yield: Decimal,
    shock_bps_list: list[Decimal],
    *,
    allow_negative_yields: bool = True,
    rounding_config: RoundingConfig | None = None,
) -> tuple[ValuationResult, tuple[SensitivityScenario, ...]]:
    """Run exact ``Decimal`` parallel yield-shock revaluation and Taylor approximation analysis."""
    if not shock_bps_list:
        raise InvalidTermSheetError("shock_bps_list must contain at least one basis-point shock.")

    rc = rounding_config or RoundingConfig()
    with financial_context(rc.rounding_mode):
        validate_bond_term_sheet(bond)
        validate_settlement_date(bond, settlement_date)
        validate_yield_domain(
            base_yield,
            bond.compounding_convention,
            bond.coupon_frequency,
            allow_negative_yields=allow_negative_yields,
        )

        base_val = valuate_bond(
            bond,
            settlement_date,
            flat_yield=base_yield,
            allow_negative_yields=allow_negative_yields,
            rounding_config=rc,
        )
        coupon_periods = generate_coupon_schedule(bond)
        cfs = generate_cashflows(bond, settlement_date, periods=coupon_periods)
        accrued_raw = calculate_accrued_interest_detail(bond, settlement_date, periods=coupon_periods).accrued_interest

        base_price = price_bond_from_yield(
            bond,
            settlement_date,
            base_yield,
            allow_negative_yields=allow_negative_yields,
            cashflows=cfs,
            periods=coupon_periods,
        )
        p0_dirty = base_price.dirty_price
        assert base_price.first_derivative_dy is not None
        assert base_price.second_derivative_dy2 is not None
        mod_dur = -base_price.first_derivative_dy / p0_dirty
        conv = base_price.second_derivative_dy2 / p0_dirty

        q_price = lambda v: quantize_decimal(v, rc.price_decimals, rc.rounding_mode)
        q_yield = lambda v: quantize_decimal(v, rc.yield_decimals, rc.rounding_mode)
        q_pct = lambda v: quantize_decimal(v, 8, rc.rounding_mode)

        scenarios: list[SensitivityScenario] = []
        for shock_bps in shock_bps_list:
            if not shock_bps.is_finite():
                raise InvalidTermSheetError("Shock basis points must be finite Decimals.")
            dy = shock_bps / Decimal("10000")
            shocked_y = base_yield + dy
            shocked_dirty = price_bond_from_yield(
                bond,
                settlement_date,
                shocked_y,
                allow_negative_yields=allow_negative_yields,
                cashflows=cfs,
                periods=coupon_periods,
            ).dirty_price
            shocked_clean = shocked_dirty - accrued_raw
            price_change = shocked_dirty - p0_dirty
            pct_change = (price_change / p0_dirty) * Decimal("100")

            approx_d1_clean = p0_dirty * (Decimal("1") - mod_dur * dy) - accrued_raw
            approx_d2_clean = (
                p0_dirty * (Decimal("1") - mod_dur * dy + Decimal("0.5") * conv * dy * dy)
                - accrued_raw
            )

            scenarios.append(
                SensitivityScenario(
                    shock_bps=shock_bps,
                    shocked_yield=q_yield(shocked_y),
                    exact_clean_price=q_price(shocked_clean),
                    exact_dirty_price=q_price(shocked_dirty),
                    price_change=q_price(price_change),
                    pct_change=q_pct(pct_change),
                    duration_approx_price=q_price(approx_d1_clean),
                    duration_convexity_approx_price=q_price(approx_d2_clean),
                    duration_approx_error=q_price(shocked_clean - approx_d1_clean),
                    duration_convexity_approx_error=q_price(shocked_clean - approx_d2_clean),
                )
            )

        return base_val, tuple(scenarios)


def compute_sensitivity_grid_numpy(
    bond: BondSpec,
    settlement_date: date,
    yield_grid: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized ``NumPy`` float64 evaluation of ``(clean_prices, dirty_prices)`` over a yield grid."""
    import numpy as np

    validate_bond_term_sheet(bond)
    validate_settlement_date(bond, settlement_date)

    coupon_periods = generate_coupon_schedule(bond)
    cfs = generate_cashflows(bond, settlement_date, periods=coupon_periods)
    accrued = float(calculate_accrued_interest_detail(bond, settlement_date, periods=coupon_periods).accrued_interest)
    cf_times = compute_remaining_cashflow_times(bond, settlement_date, cashflows=cfs, periods=coupon_periods)

    cf_vec = np.array([float(cf.total_cashflow) for cf, _ in cf_times], dtype=np.float64)[None, :]
    t_vec = np.array([float(t) for _, t in cf_times], dtype=np.float64)[None, :]
    y_col = np.asarray(yield_grid, dtype=np.float64).reshape(-1, 1)

    df_mat = vectorized_discount_factors(
        y_col, t_vec, bond.compounding_convention, bond.coupon_frequency
    )
    dirty_prices = np.sum(cf_vec * df_mat, axis=1)
    clean_prices = dirty_prices - accrued
    return clean_prices, dirty_prices
