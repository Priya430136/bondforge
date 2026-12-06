"""Module 14: Price Elasticity of Demand (Configurable Demand-Response Model).

ARCHITECTURAL SEPARATION NOTICE
-------------------------------
This module implements an **analytical demand-response model** that is strictly
decoupled from deterministic fixed-income bond valuation (:mod:`app.domain.pricing`).
- Pure demand evaluation (:func:`evaluate_demand_response`) takes only a bond price
  and an explicit caller-configured :class:`ElasticitySpec`.
- Coupled analysis (:func:`compute_elasticity_analysis`) connects repriced bond
  values under parallel yield shocks to the demand-response function to report
  projected quantity, issuance value, and Yield Elasticity of Demand.

IMPORTANT ECONOMIC DISCLAIMER
-----------------------------
Simulated demand responses generated from user-configured parameters are purely
analytical sensitivity projections. They do **not** represent empirical fixed-income
market demand or order-book clearing behavior unless parameters have been explicitly
calibrated against historical primary/secondary market data.

Supported Configurable Functional Forms:
1. ``CONSTANT_ELASTICITY`` (Isoelastic / Log-Linear):
   ``Q(P) = Q_0 * (P / P_0)^(epsilon_d)``  (requires ``P > 0, P_0 > 0``)
   Point elasticity is constant: ``epsilon(P) = epsilon_d``.
2. ``LINEAR``:
   ``Q(P) = Q_0 * [1 + epsilon_0 * (P - P_0) / P_0]``
   Point elasticity varies along the curve: ``epsilon(P) = (dQ/dP) * (P / Q(P))``.
   Negative implied demand is explicitly governed by ``NegativeQuantityPolicy``
   (``REJECT_NEGATIVE`` by default, or ``CLAMP_ZERO``).
3. ``PIECEWISE``:
   Non-overlapping price regimes ``[min_price, max_price]`` each with an explicit
   elasticity parameter, evaluated relative to ``(P_0, Q_0)``.

Coupled Yield Elasticity of Demand:
   ``epsilon_y = (dQ / Q) / dy = epsilon_d(P) * (dP / dy) / P``
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.core.exceptions import ElasticityDomainError, InvalidTermSheetError, UnsupportedConventionError
from app.core.precision import financial_context, quantize_decimal
from app.domain.accrued_interest import calculate_accrued_interest_detail
from app.domain.cashflows import generate_cashflows
from app.domain.clean_dirty import valuate_bond
from app.domain.coupon_schedule import generate_coupon_schedule
from app.domain.models import (
    BondSpec,
    DemandResponsePoint,
    ElasticityModelType,
    ElasticityPointResult,
    ElasticitySpec,
    NegativeQuantityPolicy,
    PriceBasis,
    RoundingConfig,
    ValuationResult,
)
from app.domain.pricing import price_bond_from_yield
from app.domain.validation import validate_bond_term_sheet, validate_settlement_date, validate_yield_domain


def validate_elasticity_spec(spec: ElasticitySpec) -> None:
    """Validate all parameters of a caller-configured demand-response specification."""
    if not spec.base_price.is_finite() or spec.base_price <= Decimal("0"):
        raise ElasticityDomainError(
            "Elasticity base_price must be a strictly positive finite Decimal.",
            details={"base_price": str(spec.base_price)},
        )
    if not spec.base_quantity.is_finite() or spec.base_quantity < Decimal("0"):
        raise ElasticityDomainError(
            "Elasticity base_quantity must be a non-negative finite Decimal.",
            details={"base_quantity": str(spec.base_quantity)},
        )

    if spec.model_type in (ElasticityModelType.CONSTANT_ELASTICITY, ElasticityModelType.LINEAR):
        if spec.elasticity_coefficient is None or not spec.elasticity_coefficient.is_finite():
            raise ElasticityDomainError(
                f"Demand model '{spec.model_type.value}' requires an explicit finite elasticity_coefficient."
            )
    elif spec.model_type == ElasticityModelType.PIECEWISE:
        if not spec.piecewise_regimes:
            raise ElasticityDomainError("PIECEWISE demand model requires at least one configured price regime.")
        sorted_regimes = sorted(spec.piecewise_regimes, key=lambda r: r.min_price)
        for idx, reg in enumerate(sorted_regimes):
            if not reg.min_price.is_finite() or reg.min_price <= Decimal("0"):
                raise ElasticityDomainError("Piecewise regime min_price must be strictly positive.")
            if not reg.elasticity.is_finite():
                raise ElasticityDomainError("Piecewise regime elasticity must be finite.")
            if reg.max_price is not None:
                if not reg.max_price.is_finite() or reg.max_price <= reg.min_price:
                    raise ElasticityDomainError("Piecewise regime max_price must be strictly greater than min_price.")
            if idx > 0:
                prev = sorted_regimes[idx - 1]
                if prev.max_price is None or reg.min_price < prev.max_price:
                    raise ElasticityDomainError(
                        "Piecewise price regimes must be non-overlapping with finite interior boundaries."
                    )
    else:
        raise UnsupportedConventionError(
            f"Elasticity model type '{spec.model_type}' is not supported.",
            details={"model_type": str(spec.model_type)},
        )


def evaluate_demand_curve(spec: ElasticitySpec, price: Decimal) -> tuple[Decimal, Decimal]:
    """Pure demand-function evaluator returning unrounded ``(projected_quantity, point_elasticity)``."""
    validate_elasticity_spec(spec)
    if not price.is_finite() or price <= Decimal("0"):
        raise ElasticityDomainError(
            "Evaluated bond price must be strictly positive for demand evaluation.",
            details={"price": str(price)},
        )

    p0 = spec.base_price
    q0 = spec.base_quantity

    if spec.model_type == ElasticityModelType.CONSTANT_ELASTICITY:
        assert spec.elasticity_coefficient is not None
        e = spec.elasticity_coefficient
        q = q0 * (e * (price / p0).ln()).exp()
        return q, e

    if spec.model_type == ElasticityModelType.LINEAR:
        assert spec.elasticity_coefficient is not None
        e0 = spec.elasticity_coefficient
        q = q0 * (Decimal("1") + e0 * ((price - p0) / p0))
        if q < Decimal("0"):
            if spec.negative_quantity_policy == NegativeQuantityPolicy.CLAMP_ZERO:
                return Decimal("0"), Decimal("0")
            raise ElasticityDomainError(
                "Linear demand specification produced a negative quantity under REJECT_NEGATIVE policy.",
                details={"price": str(price), "implied_quantity": str(q)},
            )
        if q == Decimal("0"):
            return Decimal("0"), Decimal("0")
        slope = e0 * (q0 / p0)
        point_e = slope * (price / q)
        return q, point_e

    if spec.model_type == ElasticityModelType.PIECEWISE:
        regimes = sorted(spec.piecewise_regimes, key=lambda r: r.min_price)
        matched = None
        for reg in regimes:
            if price >= reg.min_price and (reg.max_price is None or price <= reg.max_price):
                matched = reg
                break
        if matched is None:
            raise ElasticityDomainError(
                "Evaluated bond price falls outside all configured piecewise demand regimes.",
                details={"price": str(price)},
            )
        e = matched.elasticity
        q = q0 * (e * (price / p0).ln()).exp()
        return q, e

    raise UnsupportedConventionError(f"Unsupported elasticity model: {spec.model_type}")


def evaluate_demand_response(
    spec: ElasticitySpec,
    price: Decimal,
    *,
    rounding_config: RoundingConfig | None = None,
) -> DemandResponsePoint:
    """Evaluate the standalone demand-response model at a single price (decoupled from bond valuation)."""
    rc = rounding_config or RoundingConfig()
    with financial_context(rc.rounding_mode):
        proj_q, point_e = evaluate_demand_curve(spec, price)
        q_delta = proj_q - spec.base_quantity
        q_pct = (
            (q_delta / spec.base_quantity) * Decimal("100")
            if spec.base_quantity > Decimal("0")
            else Decimal("0")
        )
        base_rev = spec.base_price * spec.base_quantity
        issuance_val = price * proj_q
        rev_delta = issuance_val - base_rev

        q_price = lambda v: quantize_decimal(v, rc.price_decimals, rc.rounding_mode)
        q_qty = lambda v: quantize_decimal(v, 6, rc.rounding_mode)
        q_e = lambda v: quantize_decimal(v, 8, rc.rounding_mode)

        return DemandResponsePoint(
            evaluated_price=q_price(price),
            projected_quantity=q_qty(proj_q),
            quantity_delta=q_qty(q_delta),
            quantity_pct_change=q_e(q_pct),
            issuance_value=q_price(issuance_val),
            revenue_delta=q_price(rev_delta),
            point_elasticity=q_e(point_e),
        )


def compute_elasticity_analysis(
    bond: BondSpec,
    settlement_date: date,
    base_yield: Decimal,
    elasticity_spec: ElasticitySpec,
    shock_bps_list: list[Decimal],
    *,
    allow_negative_yields: bool = True,
    rounding_config: RoundingConfig | None = None,
) -> tuple[ValuationResult, tuple[ElasticityPointResult, ...]]:
    """Couple deterministic bond repricing under rate shocks with the separate PED demand model."""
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
        validate_elasticity_spec(elasticity_spec)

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

        base_rev = elasticity_spec.base_price * elasticity_spec.base_quantity

        q_price = lambda v: quantize_decimal(v, rc.price_decimals, rc.rounding_mode)
        q_qty = lambda v: quantize_decimal(v, 6, rc.rounding_mode)
        q_yield = lambda v: quantize_decimal(v, rc.yield_decimals, rc.rounding_mode)
        q_e = lambda v: quantize_decimal(v, 8, rc.rounding_mode)

        results: list[ElasticityPointResult] = []
        for shock_bps in shock_bps_list:
            if not shock_bps.is_finite():
                raise InvalidTermSheetError("Shock basis points must be finite Decimals.")
            dy = shock_bps / Decimal("10000")
            shocked_y = base_yield + dy
            priced = price_bond_from_yield(
                bond,
                settlement_date,
                shocked_y,
                allow_negative_yields=allow_negative_yields,
                cashflows=cfs,
                periods=coupon_periods,
            )
            dirty_p = priced.dirty_price
            assert priced.first_derivative_dy is not None
            d1 = priced.first_derivative_dy
            clean_p = dirty_p - accrued_raw
            eval_p = clean_p if elasticity_spec.price_basis == PriceBasis.CLEAN else dirty_p

            proj_q, point_e = evaluate_demand_curve(elasticity_spec, eval_p)
            q_delta = proj_q - elasticity_spec.base_quantity
            q_pct = (
                (q_delta / elasticity_spec.base_quantity) * Decimal("100")
                if elasticity_spec.base_quantity > Decimal("0")
                else Decimal("0")
            )
            issuance_val = eval_p * proj_q
            rev_delta = issuance_val - base_rev

            # Yield Elasticity of Demand: (dQ/Q) / dy = point_e * (dP/dy) / eval_p
            yield_elasticity = point_e * (d1 / eval_p)

            results.append(
                ElasticityPointResult(
                    shock_bps=shock_bps,
                    shocked_yield=q_yield(shocked_y),
                    clean_price=q_price(clean_p),
                    dirty_price=q_price(dirty_p),
                    evaluated_price=q_price(eval_p),
                    projected_quantity=q_qty(proj_q),
                    quantity_delta=q_qty(q_delta),
                    quantity_pct_change=q_e(q_pct),
                    issuance_value=q_price(issuance_val),
                    revenue_delta=q_price(rev_delta),
                    point_elasticity=q_e(point_e),
                    yield_elasticity_of_demand=q_e(yield_elasticity),
                    model_disclaimer=elasticity_spec.calibration_note,
                )
            )

        return base_val, tuple(results)
