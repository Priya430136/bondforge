"""Module 1: Bond Data Models.

Defines immutable domain data structures and explicit convention enumerations for
fixed-income valuation, risk analytics, numerical yield solving, and a strictly
separated demand-response (Price Elasticity of Demand) model.

All monetary values, rates, prices, yields, and risk sensitivities are represented
using :class:`decimal.Decimal` to eliminate binary floating-point rounding drift.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import IntEnum, StrEnum

from app.core.precision import RoundingMode


# ---------------------------------------------------------------------------
# Supported Financial Convention Enumerations
# ---------------------------------------------------------------------------


class CouponFrequency(IntEnum):
    """Contractual coupon payment frequency per year."""

    ZERO = 0
    ANNUAL = 1
    SEMI_ANNUAL = 2
    QUARTERLY = 4
    MONTHLY = 12


class DayCountConvention(StrEnum):
    """Explicitly supported day-count convention variants."""

    ACT_ACT_ICMA = "ACT_ACT_ICMA"       # Actual/Actual (ICMA / Bond Basis)
    ACT_ACT_ISDA = "ACT_ACT_ISDA"       # Actual/Actual (ISDA / Calendar Year Split)
    ACT_365_FIXED = "ACT_365_FIXED"     # Actual/365 (Fixed)
    ACT_360 = "ACT_360"                 # Actual/360 (Money Market Basis)
    THIRTY_360_US = "THIRTY_360_US"     # 30/360 (US / NASD Bond Basis)
    THIRTY_E_360 = "THIRTY_E_360"       # 30E/360 (Eurobond Basis)


class CompoundingConvention(StrEnum):
    """Explicit yield compounding convention."""

    PERIODIC = "PERIODIC"       # Frequency-matched compounding: (1 + y/m)^(-m*t)
    ANNUAL = "ANNUAL"           # Annual effective compounding: (1 + y)^(-t)
    CONTINUOUS = "CONTINUOUS"   # Continuous compounding: exp(-y*t)


class BusinessDayConvention(StrEnum):
    """Payment and optional accrual date adjustment rule for non-business days."""

    UNADJUSTED = "UNADJUSTED"
    FOLLOWING = "FOLLOWING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"
    PRECEDING = "PRECEDING"


class ScheduleDirection(StrEnum):
    """Anchor direction for rolling regular coupon dates."""

    BACKWARD_FROM_MATURITY = "BACKWARD_FROM_MATURITY"
    FORWARD_FROM_ISSUE = "FORWARD_FROM_ISSUE"


class StubType(StrEnum):
    """Classification of an accrual period relative to a regular coupon interval."""

    REGULAR = "REGULAR"
    SHORT_FIRST = "SHORT_FIRST"
    LONG_FIRST = "LONG_FIRST"
    SHORT_LAST = "SHORT_LAST"
    LONG_LAST = "LONG_LAST"
    ZERO_COUPON = "ZERO_COUPON"


class InterpolationMethod(StrEnum):
    """Zero-coupon yield curve interpolation scheme."""

    LINEAR_ZERO = "LINEAR_ZERO"
    LOG_LINEAR_DF = "LOG_LINEAR_DF"
    CUBIC_SPLINE_ZERO = "CUBIC_SPLINE_ZERO"


class ExtrapolationPolicy(StrEnum):
    """Behavior when a cash-flow tenor falls outside observed curve knots."""

    REJECT = "REJECT"
    FLAT = "FLAT"


class PriceBasis(StrEnum):
    """Quotation basis for bond prices."""

    CLEAN = "CLEAN"
    DIRTY = "DIRTY"


# ---------------------------------------------------------------------------
# Financial Bond Instrument & Valuation Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class HolidayCalendarSpec:
    """Weekend and holiday schedule for business-day adjustments.

    ``weekend_days`` uses ISO weekday numbering (0=Monday .. 6=Sunday).
    """

    code: str
    weekend_days: frozenset[int] = field(default_factory=lambda: frozenset({5, 6}))
    holidays: frozenset[date] = field(default_factory=frozenset)


@dataclass(frozen=True, slots=True)
class RoundingConfig:
    """Explicit decimal quantization and rounding policy."""

    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN
    price_decimals: int = 8
    yield_decimals: int = 10
    risk_decimals: int = 8


@dataclass(frozen=True, slots=True)
class BondSpec:
    """Immutable contractual term-sheet specification for a fixed-rate or zero-coupon bond."""

    face_value: Decimal
    redemption_value: Decimal
    coupon_rate: Decimal
    coupon_frequency: CouponFrequency
    issue_date: date
    dated_date: date
    maturity_date: date
    day_count_convention: DayCountConvention
    compounding_convention: CompoundingConvention = CompoundingConvention.PERIODIC
    business_day_convention: BusinessDayConvention = BusinessDayConvention.UNADJUSTED
    schedule_direction: ScheduleDirection = ScheduleDirection.BACKWARD_FROM_MATURITY
    adjusted_accrual: bool = False
    end_of_month: bool = False
    first_coupon_date: date | None = None
    last_coupon_date: date | None = None
    ex_dividend_days: int = 0
    currency: str = "INR"
    isin: str | None = None
    name: str = "Fixed-Rate Bond"
    calendar: HolidayCalendarSpec | None = None


@dataclass(frozen=True, slots=True)
class CouponPeriod:
    """Single contractual accrual period produced by the coupon schedule generator."""

    period_index: int
    accrual_start_date: date
    accrual_end_date: date
    payment_date: date
    reference_start_date: date
    reference_end_date: date
    stub_type: StubType
    is_stub: bool
    is_final_period: bool
    ex_dividend_date: date | None = None


@dataclass(frozen=True, slots=True)
class CashFlowItem:
    """Contractual cash-flow entry with optional present-value attribution."""

    sequence_no: int
    accrual_start_date: date
    accrual_end_date: date
    payment_date: date
    accrual_days: int
    day_count_fraction: Decimal
    coupon_amount: Decimal
    principal_amount: Decimal
    total_cashflow: Decimal
    stub_type: StubType = StubType.REGULAR
    is_stub: bool = False
    is_ex_dividend_excluded: bool = False
    time_to_payment_years: Decimal | None = None
    discount_factor: Decimal | None = None
    present_value: Decimal | None = None


@dataclass(frozen=True, slots=True)
class AccruedInterestResult:
    """Detailed breakdown of contractual accrued interest as of settlement date."""

    settlement_date: date
    accrued_interest: Decimal
    accrued_interest_per_100: Decimal
    accrued_days: int
    accrued_day_count_fraction: Decimal
    is_ex_dividend: bool
    active_period_index: int | None


@dataclass(frozen=True, slots=True)
class YieldCurvePoint:
    """Single knot on a zero-coupon yield curve."""

    tenor_years: Decimal
    rate: Decimal


@dataclass(frozen=True, slots=True)
class YieldCurveSpec:
    """Immutable zero-coupon term-structure specification."""

    as_of_date: date
    points: tuple[YieldCurvePoint, ...]
    interpolation_method: InterpolationMethod = InterpolationMethod.LINEAR_ZERO
    extrapolation_policy: ExtrapolationPolicy = ExtrapolationPolicy.REJECT
    compounding_convention: CompoundingConvention = CompoundingConvention.ANNUAL
    day_count_convention: DayCountConvention = DayCountConvention.ACT_365_FIXED


@dataclass(frozen=True, slots=True)
class BondPriceResult:
    """Dirty present-value pricing output and exact analytical yield derivatives."""

    dirty_price: Decimal
    first_derivative_dy: Decimal | None
    second_derivative_dy2: Decimal | None
    valued_cashflows: tuple[CashFlowItem, ...]


@dataclass(frozen=True, slots=True)
class CleanDirtyPriceResult:
    """Full contractual clean/dirty/accrued breakdown for a bond settlement."""

    settlement_date: date
    dirty_price: Decimal
    clean_price: Decimal
    accrued_interest: Decimal
    dirty_price_per_100: Decimal
    clean_price_per_100: Decimal
    accrued_interest_per_100: Decimal
    units: Decimal
    invoice_amount: Decimal
    is_ex_dividend: bool


@dataclass(frozen=True, slots=True)
class YieldSolverConfig:
    """Explicit numerical configuration for Yield to Maturity root-finding."""

    tolerance: Decimal = Decimal("1e-12")
    max_iterations: int = 100
    allow_negative_yields: bool = True
    min_yield_bound: Decimal | None = None
    max_yield_bound: Decimal = Decimal("50")


@dataclass(frozen=True, slots=True)
class DurationResult:
    """Analytical and bump-and-reprice duration metrics."""

    macaulay_duration: Decimal
    modified_duration: Decimal
    effective_duration: Decimal
    dollar_duration: Decimal
    dv01: Decimal
    bump_bps: Decimal


@dataclass(frozen=True, slots=True)
class ConvexityResult:
    """Analytical and bump-and-reprice convexity metrics."""

    convexity: Decimal
    effective_convexity: Decimal
    dollar_convexity: Decimal
    bump_bps: Decimal


@dataclass(frozen=True, slots=True)
class RiskMetrics:
    """Aggregated duration and convexity risk summary."""

    macaulay_duration: Decimal
    modified_duration: Decimal
    effective_duration: Decimal
    convexity: Decimal
    effective_convexity: Decimal
    dv01: Decimal
    bump_bps: Decimal
    dollar_duration: Decimal | None = None
    dollar_convexity: Decimal | None = None


@dataclass(frozen=True, slots=True)
class ValuationResult:
    """Complete deterministic bond valuation output."""

    settlement_date: date
    dirty_price: Decimal
    clean_price: Decimal
    accrued_interest: Decimal
    dirty_price_per_100: Decimal
    clean_price_per_100: Decimal
    accrued_interest_per_100: Decimal
    ytm: Decimal
    risk_metrics: RiskMetrics
    cashflows: tuple[CashFlowItem, ...]
    assumptions: dict[str, str | int | bool]


@dataclass(frozen=True, slots=True)
class YieldSolveResult:
    """Deterministic YTM root-finding output with solver convergence telemetry."""

    ytm: Decimal
    implied_clean_price: Decimal
    implied_dirty_price: Decimal
    accrued_interest: Decimal
    iterations: int
    residual: Decimal
    method_used: str
    risk_metrics: RiskMetrics


@dataclass(frozen=True, slots=True)
class SensitivityScenario:
    """Single rate-shock revaluation and Taylor approximation comparison."""

    shock_bps: Decimal
    shocked_yield: Decimal
    exact_clean_price: Decimal
    exact_dirty_price: Decimal
    price_change: Decimal
    pct_change: Decimal
    duration_approx_price: Decimal
    duration_convexity_approx_price: Decimal
    duration_approx_error: Decimal
    duration_convexity_approx_error: Decimal


# ---------------------------------------------------------------------------
# Separate Demand-Response (Price Elasticity of Demand) Models
# ---------------------------------------------------------------------------


class ElasticityModelType(StrEnum):
    """Configurable analytical demand-function forms (separate from bond valuation)."""

    CONSTANT_ELASTICITY = "CONSTANT_ELASTICITY"
    LINEAR = "LINEAR"
    PIECEWISE = "PIECEWISE"


class NegativeQuantityPolicy(StrEnum):
    """Guardrail when a linear demand specification crosses below zero quantity."""

    CLAMP_ZERO = "CLAMP_ZERO"
    REJECT_NEGATIVE = "REJECT_NEGATIVE"


@dataclass(frozen=True, slots=True)
class PiecewiseRegime:
    """Price interval and local elasticity parameter for piecewise demand models."""

    min_price: Decimal
    max_price: Decimal | None
    elasticity: Decimal


@dataclass(frozen=True, slots=True)
class ElasticitySpec:
    """Caller-configured demand-response model specification.

    NOTE: This models an analytical demand curve parameterized by caller inputs.
    Unless ``is_calibrated_market_data`` is explicitly set after empirical estimation,
    outputs represent deterministic scenario simulations, not observed market demand.
    """

    model_type: ElasticityModelType
    price_basis: PriceBasis
    base_price: Decimal
    base_quantity: Decimal
    elasticity_coefficient: Decimal | None = None
    piecewise_regimes: tuple[PiecewiseRegime, ...] = ()
    negative_quantity_policy: NegativeQuantityPolicy = NegativeQuantityPolicy.REJECT_NEGATIVE
    is_calibrated_market_data: bool = False
    calibration_note: str = (
        "Analytical demand-response parameterization; does not represent empirical "
        "market behavior without calibrated order-book or issuance data."
    )


@dataclass(frozen=True, slots=True)
class DemandResponsePoint:
    """Pure demand-function output evaluated at a single bond price (decoupled from valuation)."""

    evaluated_price: Decimal
    projected_quantity: Decimal
    quantity_delta: Decimal
    quantity_pct_change: Decimal
    issuance_value: Decimal
    revenue_delta: Decimal
    point_elasticity: Decimal


@dataclass(frozen=True, slots=True)
class ElasticityPointResult:
    """Coupled output linking a bond yield shock to its demand-response projection."""

    shock_bps: Decimal
    shocked_yield: Decimal
    clean_price: Decimal
    dirty_price: Decimal
    evaluated_price: Decimal
    projected_quantity: Decimal
    quantity_delta: Decimal
    quantity_pct_change: Decimal
    issuance_value: Decimal
    revenue_delta: Decimal
    point_elasticity: Decimal
    yield_elasticity_of_demand: Decimal
    model_disclaimer: str = (
        "Simulated demand response based on configured elasticity parameters; "
        "not empirical market demand without calibrated data."
    )
