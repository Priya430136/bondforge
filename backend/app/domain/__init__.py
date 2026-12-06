"""BondForge Core Financial Calculation Engine.

Public exports for the 14 modular financial calculation components:
1. models             — Bond & demand-response data models
2. validation         — Term-sheet, settlement, matured-bond & yield-domain validation
3. day_count          — Day-count fraction variants (ACT/ACT ICMA/ISDA, ACT/360, ACT/365F, 30/360 US, 30E/360)
4. coupon_schedule    — Coupon schedule generation (regular, irregular stubs, EOM, calendars)
5. cashflows          — Contractual cash-flow generation & time-to-payment fractions
6. accrued_interest   — Accrued interest & ex-dividend calculation
7. discounting        — Exact Decimal & vectorized NumPy discount factors
8. pricing            — Bond present-value price & analytical derivatives
9. clean_dirty        — Clean & dirty price separation and full bond valuation
10. yield_to_maturity — Safeguarded Newton-Raphson + Brent's method YTM solver
11. duration          — Macaulay, Modified, Effective, Dollar Duration & DV01
12. convexity         — Analytical, Dollar & Effective Convexity
13. sensitivity       — Parallel rate-shock sensitivity & Taylor error analysis
14. price_elasticity  — Separate configurable Price Elasticity of Demand model
"""

from app.domain.accrued_interest import calculate_accrued_interest_detail, compute_accrued_interest
from app.domain.cashflows import compute_remaining_cashflow_times, generate_cashflows
from app.domain.clean_dirty import calculate_clean_and_dirty_price, valuate_bond
from app.domain.convexity import calculate_convexity
from app.domain.coupon_schedule import generate_coupon_schedule
from app.domain.day_count import is_leap_year, year_fraction
from app.domain.discounting import (
    discount_factor,
    discount_factor_and_derivatives,
    vectorized_discount_factors,
)
from app.domain.duration import calculate_duration
from app.domain.models import (
    AccruedInterestResult,
    BondPriceResult,
    BondSpec,
    BusinessDayConvention,
    CashFlowItem,
    CleanDirtyPriceResult,
    CompoundingConvention,
    ConvexityResult,
    CouponFrequency,
    CouponPeriod,
    DayCountConvention,
    DemandResponsePoint,
    DurationResult,
    ElasticityModelType,
    ElasticityPointResult,
    ElasticitySpec,
    ExtrapolationPolicy,
    HolidayCalendarSpec,
    InterpolationMethod,
    NegativeQuantityPolicy,
    PiecewiseRegime,
    PriceBasis,
    RiskMetrics,
    RoundingConfig,
    ScheduleDirection,
    SensitivityScenario,
    StubType,
    ValuationResult,
    YieldCurvePoint,
    YieldCurveSpec,
    YieldSolveResult,
    YieldSolverConfig,
)
from app.domain.price_elasticity import (
    compute_elasticity_analysis,
    evaluate_demand_curve,
    evaluate_demand_response,
    validate_elasticity_spec,
)
from app.domain.pricing import price_bond_from_curve, price_bond_from_yield
from app.domain.sensitivity import compute_rate_sensitivity, compute_sensitivity_grid_numpy
from app.domain.validation import (
    compounding_frequency_divisor,
    validate_bond_term_sheet,
    validate_settlement_date,
    validate_solver_config,
    validate_yield_curve,
    validate_yield_domain,
)
from app.domain.yield_to_maturity import solve_ytm, solve_ytm_raw

__all__ = [
    "AccruedInterestResult",
    "BondPriceResult",
    "BondSpec",
    "BusinessDayConvention",
    "CashFlowItem",
    "CleanDirtyPriceResult",
    "CompoundingConvention",
    "ConvexityResult",
    "CouponFrequency",
    "CouponPeriod",
    "DayCountConvention",
    "DemandResponsePoint",
    "DurationResult",
    "ElasticityModelType",
    "ElasticityPointResult",
    "ElasticitySpec",
    "ExtrapolationPolicy",
    "HolidayCalendarSpec",
    "InterpolationMethod",
    "NegativeQuantityPolicy",
    "PiecewiseRegime",
    "PriceBasis",
    "RiskMetrics",
    "RoundingConfig",
    "ScheduleDirection",
    "SensitivityScenario",
    "StubType",
    "ValuationResult",
    "YieldCurvePoint",
    "YieldCurveSpec",
    "YieldSolveResult",
    "YieldSolverConfig",
    "calculate_accrued_interest_detail",
    "calculate_clean_and_dirty_price",
    "calculate_convexity",
    "calculate_duration",
    "compounding_frequency_divisor",
    "compute_accrued_interest",
    "compute_elasticity_analysis",
    "compute_rate_sensitivity",
    "compute_remaining_cashflow_times",
    "compute_sensitivity_grid_numpy",
    "discount_factor",
    "discount_factor_and_derivatives",
    "evaluate_demand_curve",
    "evaluate_demand_response",
    "generate_cashflows",
    "generate_coupon_schedule",
    "is_leap_year",
    "price_bond_from_curve",
    "price_bond_from_yield",
    "solve_ytm",
    "solve_ytm_raw",
    "valuate_bond",
    "validate_bond_term_sheet",
    "validate_elasticity_spec",
    "validate_settlement_date",
    "validate_solver_config",
    "validate_yield_curve",
    "validate_yield_domain",
    "vectorized_discount_factors",
    "year_fraction",
]
