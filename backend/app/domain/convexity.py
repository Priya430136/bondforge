"""Module 12: Convexity Calculation.

Computes second-order interest-rate curvature metrics for fixed-rate and zero-coupon bonds:

Formulas:
- **Analytical Convexity** (exact second derivative normalized by dirty price):
  ``C = (1 / P_dirty) * (d2P_dirty / dy2)``
  - Periodic (``m`` payments/year):
    ``C = (1 / P_dirty) * sum_i [ t_i * (t_i + 1/m) * PV_i ] / (1 + y/m)^2``
  - Continuous compounding:
    ``C = (1 / P_dirty) * sum_i [ t_i^2 * PV_i ]``
- **Dollar Convexity**:
  ``C_$ = d2P_dirty / dy2 = P_dirty * C``
- **Effective Convexity** (central finite-difference bump-and-reprice):
  ``C_eff = (P(y - dy) + P(y + dy) - 2 * P(y)) / (P(y) * dy^2)``
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.core.exceptions import InvalidTermSheetError
from app.core.precision import financial_context, quantize_decimal
from app.domain.cashflows import compute_remaining_cashflow_times
from app.domain.models import (
    BondSpec,
    CashFlowItem,
    ConvexityResult,
    CouponPeriod,
    RoundingConfig,
    YieldCurveSpec,
)
from app.domain.pricing import (
    _price_cf_times_from_yield_impl,
    dirty_price_only_from_yield,
    price_bond_from_curve,
)
from app.domain.validation import validate_bond_term_sheet, validate_settlement_date, validate_yield_domain


def calculate_convexity(
    bond: BondSpec,
    settlement_date: date,
    ytm: Decimal,
    *,
    curve: YieldCurveSpec | None = None,
    spread_bps: Decimal = Decimal("0"),
    bump_bps: Decimal = Decimal("1"),
    allow_negative_yields: bool = True,
    rounding_config: RoundingConfig | None = None,
    cashflows: tuple[CashFlowItem, ...] | None = None,
    periods: tuple[CouponPeriod, ...] | None = None,
) -> ConvexityResult:
    """Compute analytical convexity, dollar convexity, and effective convexity."""
    if not bump_bps.is_finite() or bump_bps <= Decimal("0"):
        raise InvalidTermSheetError(
            "Convexity bump_bps must be a strictly positive finite Decimal.",
            details={"bump_bps": str(bump_bps)},
        )

    rc = rounding_config or RoundingConfig()
    with financial_context(rc.rounding_mode):
        validate_bond_term_sheet(bond)
        validate_settlement_date(bond, settlement_date)

        cf_times = compute_remaining_cashflow_times(
            bond, settlement_date, cashflows=cashflows, periods=periods
        )
        if not cf_times:
            raise InvalidTermSheetError(
                "No future cash flows remain after settlement date.",
                details={"settlement_date": settlement_date.isoformat()},
            )

        dirty, _, d2, _, _ = _price_cf_times_from_yield_impl(
            cf_times,
            ytm,
            bond.compounding_convention,
            bond.coupon_frequency,
            allow_negative_yields=allow_negative_yields,
            compute_derivatives=True,
            build_cashflows=False,
        )

        if dirty <= Decimal("0"):
            raise InvalidTermSheetError("Dirty price must be strictly positive to compute convexity.")

        analytical_convexity = d2 / dirty
        dollar_convexity = d2

        dy = bump_bps / Decimal("10000")
        if curve is not None:
            p0 = price_bond_from_curve(
                bond, settlement_date, curve, spread_bps=spread_bps, cf_times=cf_times, build_cashflows=False, _validated=True
            ).dirty_price
            p_up = price_bond_from_curve(
                bond, settlement_date, curve, spread_bps=spread_bps + bump_bps, cf_times=cf_times, build_cashflows=False, _validated=True
            ).dirty_price
            p_dn = price_bond_from_curve(
                bond, settlement_date, curve, spread_bps=spread_bps - bump_bps, cf_times=cf_times, build_cashflows=False, _validated=True
            ).dirty_price
            effective_convexity = (p_dn + p_up - Decimal("2") * p0) / (p0 * dy * dy)
        else:
            p0 = dirty
            p_up = dirty_price_only_from_yield(
                cf_times,
                ytm + dy,
                bond.compounding_convention,
                bond.coupon_frequency,
                allow_negative_yields=allow_negative_yields,
            )
            can_bump_down = True
            try:
                validate_yield_domain(
                    ytm - dy,
                    bond.compounding_convention,
                    bond.coupon_frequency,
                    allow_negative_yields=allow_negative_yields,
                )
            except InvalidTermSheetError:
                can_bump_down = False

            if can_bump_down:
                p_dn = dirty_price_only_from_yield(
                    cf_times,
                    ytm - dy,
                    bond.compounding_convention,
                    bond.coupon_frequency,
                    allow_negative_yields=allow_negative_yields,
                )
                effective_convexity = (p_dn + p_up - Decimal("2") * p0) / (p0 * dy * dy)
            else:
                p_up2 = dirty_price_only_from_yield(
                    cf_times,
                    ytm + Decimal("2") * dy,
                    bond.compounding_convention,
                    bond.coupon_frequency,
                    allow_negative_yields=allow_negative_yields,
                )
                effective_convexity = (p0 - Decimal("2") * p_up + p_up2) / (p0 * dy * dy)

        q_risk = lambda v: quantize_decimal(v, rc.risk_decimals, rc.rounding_mode)
        q_price = lambda v: quantize_decimal(v, rc.price_decimals, rc.rounding_mode)

        return ConvexityResult(
            convexity=q_risk(analytical_convexity),
            effective_convexity=q_risk(effective_convexity),
            dollar_convexity=q_price(dollar_convexity),
            bump_bps=bump_bps,
        )
