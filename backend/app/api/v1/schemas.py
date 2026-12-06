"""Pydantic v2 request and response schemas for BondForge API v1."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.precision import RoundingMode, to_decimal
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
    RoundingConfig,
    ScheduleDirection,
    YieldCurvePoint,
    YieldCurveSpec,
)


def _parse_finite_decimal(value: Decimal | int | float | str) -> Decimal:
    return to_decimal(value)


class StrictSchema(BaseModel):
    """Base input schema rejecting unknown fields and trimming whitespace."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ResponseSchema(BaseModel):
    """Base output schema for consistent OpenAPI/Swagger serialization."""

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Common Error, Pagination & Health Schemas
# ---------------------------------------------------------------------------


class ErrorDetailOut(ResponseSchema):
    code: str
    message: str
    trace_id: str
    timestamp: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorEnvelopeOut(ResponseSchema):
    error: ErrorDetailOut


class PaginationMetaOut(ResponseSchema):
    total: int = Field(..., ge=0)
    limit: int = Field(..., ge=1)
    offset: int = Field(..., ge=0)
    returned: int = Field(..., ge=0)
    has_more: bool


class HealthResponse(ResponseSchema):
    status: Literal["ok", "degraded"]
    service: str = "bondforge-api"
    api_version: str = "v1"
    engine_version: str
    environment: str
    database: Literal["connected", "unavailable"]
    timestamp: datetime
    uptime_seconds: float


class ReadyResponse(ResponseSchema):
    status: Literal["ready"]
    database: Literal["connected"]
    engine_version: str


class ConventionsResponse(ResponseSchema):
    supported: dict[str, list[str | int]]
    unsupported: list[str]


# ---------------------------------------------------------------------------
# Financial Convention & Instrument Input Schemas
# ---------------------------------------------------------------------------


class RoundingConfigIn(StrictSchema):
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN
    price_decimals: int = Field(default=8, ge=2, le=12)
    yield_decimals: int = Field(default=10, ge=4, le=14)
    risk_decimals: int = Field(default=8, ge=2, le=12)

    def to_domain(self) -> RoundingConfig:
        return RoundingConfig(
            rounding_mode=self.rounding_mode,
            price_decimals=self.price_decimals,
            yield_decimals=self.yield_decimals,
            risk_decimals=self.risk_decimals,
        )


class BondSpecIn(StrictSchema):
    name: str = Field(default="Fixed-Rate Bond", min_length=1, max_length=160)
    isin: str | None = Field(default=None, min_length=12, max_length=12)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    face_value: Decimal = Field(..., gt=Decimal("0"))
    redemption_value: Decimal | None = Field(default=None, gt=Decimal("0"))
    coupon_rate: Decimal = Field(..., ge=Decimal("0"), le=Decimal("2"))
    coupon_frequency: CouponFrequency = CouponFrequency.SEMI_ANNUAL
    issue_date: date
    dated_date: date
    maturity_date: date
    first_coupon_date: date | None = None
    last_coupon_date: date | None = None
    day_count_convention: DayCountConvention = DayCountConvention.ACT_ACT_ICMA
    compounding_convention: CompoundingConvention = CompoundingConvention.PERIODIC
    business_day_convention: BusinessDayConvention = BusinessDayConvention.UNADJUSTED
    schedule_direction: ScheduleDirection = ScheduleDirection.BACKWARD_FROM_MATURITY
    adjusted_accrual: bool = False
    end_of_month: bool = False
    ex_dividend_days: int = Field(default=0, ge=0, le=60)
    calendar_id: UUID | None = None

    @field_validator("face_value", "redemption_value", "coupon_rate", mode="before")
    @classmethod
    def check_finite_decimal(cls, v: Any) -> Decimal | None:
        if v is None:
            return None
        return _parse_finite_decimal(v)

    @field_validator("isin", mode="before")
    @classmethod
    def normalize_isin(cls, v: Any) -> str | None:
        if v is None:
            return None
        return str(v).strip().upper()

    def to_domain(self, calendar: HolidayCalendarSpec | None = None) -> BondSpec:
        return BondSpec(
            face_value=self.face_value,
            redemption_value=self.redemption_value if self.redemption_value is not None else self.face_value,
            coupon_rate=self.coupon_rate,
            coupon_frequency=self.coupon_frequency,
            issue_date=self.issue_date,
            dated_date=self.dated_date,
            maturity_date=self.maturity_date,
            day_count_convention=self.day_count_convention,
            compounding_convention=self.compounding_convention,
            business_day_convention=self.business_day_convention,
            schedule_direction=self.schedule_direction,
            adjusted_accrual=self.adjusted_accrual,
            end_of_month=self.end_of_month,
            first_coupon_date=self.first_coupon_date,
            last_coupon_date=self.last_coupon_date,
            ex_dividend_days=self.ex_dividend_days,
            currency=self.currency.upper(),
            isin=self.isin,
            name=self.name,
            calendar=calendar,
        )


class BondResponse(ResponseSchema):
    id: UUID
    name: str
    isin: str | None = None
    currency: str
    face_value: str
    redemption_value: str
    coupon_rate: str
    coupon_frequency: int
    issue_date: date
    dated_date: date
    first_coupon_date: date | None = None
    last_coupon_date: date | None = None
    maturity_date: date
    day_count_convention: str
    compounding_convention: str
    business_day_convention: str
    schedule_direction: str
    adjusted_accrual: bool
    end_of_month: bool
    ex_dividend_days: int
    calendar_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class PaginatedBondsResponse(ResponseSchema):
    items: list[BondResponse]
    pagination: PaginationMetaOut


# ---------------------------------------------------------------------------
# Curve & Schedule Schemas
# ---------------------------------------------------------------------------


class CurvePointIn(StrictSchema):
    tenor_years: Decimal = Field(..., gt=Decimal("0"))
    rate: Decimal

    @field_validator("tenor_years", "rate", mode="before")
    @classmethod
    def check_finite_decimal(cls, v: Any) -> Decimal:
        return _parse_finite_decimal(v)


class CurvePointOut(ResponseSchema):
    tenor_years: str
    rate: str


class InlineCurveIn(StrictSchema):
    as_of_date: date
    interpolation_method: InterpolationMethod = InterpolationMethod.LINEAR_ZERO
    extrapolation_policy: ExtrapolationPolicy = ExtrapolationPolicy.REJECT
    compounding_convention: CompoundingConvention = CompoundingConvention.ANNUAL
    day_count_convention: DayCountConvention = DayCountConvention.ACT_365_FIXED
    points: list[CurvePointIn] = Field(..., min_length=1, max_length=200)

    def to_domain(self) -> YieldCurveSpec:
        return YieldCurveSpec(
            as_of_date=self.as_of_date,
            points=tuple(YieldCurvePoint(p.tenor_years, p.rate) for p in self.points),
            interpolation_method=self.interpolation_method,
            extrapolation_policy=self.extrapolation_policy,
            compounding_convention=self.compounding_convention,
            day_count_convention=self.day_count_convention,
        )


class ScheduleRequest(StrictSchema):
    bond: BondSpecIn | None = None
    bond_id: UUID | None = None
    settlement_date: date | None = None

    @model_validator(mode="after")
    def require_bond_source(self) -> ScheduleRequest:
        if (self.bond is None) == (self.bond_id is None):
            raise ValueError("Provide exactly one of 'bond' or 'bond_id'.")
        return self


class CashFlowItemOut(ResponseSchema):
    sequence_no: int
    accrual_start_date: str
    accrual_end_date: str
    payment_date: str
    accrual_days: int
    day_count_fraction: str
    coupon_amount: str
    principal_amount: str
    total_cashflow: str
    stub_type: str
    is_stub: bool
    is_ex_dividend_excluded: bool
    time_to_payment_years: str | None = None
    discount_factor: str | None = None
    present_value: str | None = None


class ScheduleResponse(ResponseSchema):
    bond_name: str
    settlement_date: str | None = None
    total_periods: int
    cashflows: list[CashFlowItemOut]


# ---------------------------------------------------------------------------
# Valuation & Pricing Schemas
# ---------------------------------------------------------------------------


class RiskMetricsOut(ResponseSchema):
    macaulay_duration: str
    modified_duration: str
    effective_duration: str
    convexity: str
    effective_convexity: str
    dv01: str
    bump_bps: str
    dollar_duration: str | None = None
    dollar_convexity: str | None = None


class ValuateRequest(StrictSchema):
    bond: BondSpecIn | None = None
    bond_id: UUID | None = None
    settlement_date: date
    flat_yield: Decimal | None = None
    market_snapshot_id: UUID | None = None
    inline_curve: InlineCurveIn | None = None
    spread_bps: Decimal = Decimal("0")
    bump_bps: Decimal = Field(default=Decimal("1"), gt=Decimal("0"), le=Decimal("100"))
    allow_negative_yields: bool = True
    rounding_config: RoundingConfigIn = Field(default_factory=RoundingConfigIn)
    include_schedule: bool = True
    persist: bool = False

    @field_validator("flat_yield", "spread_bps", "bump_bps", mode="before")
    @classmethod
    def check_finite_decimal(cls, v: Any) -> Decimal | None:
        if v is None:
            return None
        return _parse_finite_decimal(v)

    @model_validator(mode="after")
    def validate_sources(self) -> ValuateRequest:
        if (self.bond is None) == (self.bond_id is None):
            raise ValueError("Provide exactly one of 'bond' or 'bond_id'.")
        yield_sources = sum(
            1 for x in (self.flat_yield, self.market_snapshot_id, self.inline_curve) if x is not None
        )
        if yield_sources != 1:
            raise ValueError(
                "Provide exactly one of 'flat_yield', 'market_snapshot_id', or 'inline_curve'."
            )
        return self


class ValuationResponse(ResponseSchema):
    settlement_date: str
    dirty_price: str
    clean_price: str
    accrued_interest: str
    dirty_price_per_100: str
    clean_price_per_100: str
    accrued_interest_per_100: str
    ytm: str
    risk_metrics: RiskMetricsOut
    cashflows: list[CashFlowItemOut]
    assumptions: dict[str, str | int | bool]
    run_id: str | None = None
    input_hash: str
    engine_version: str
    compute_time_ms: str


# ---------------------------------------------------------------------------
# Batch Pricing Schemas (Independent Per-Item Validation)
# ---------------------------------------------------------------------------


class BatchItemIn(StrictSchema):
    """Canonical schema validated independently for every batch record."""

    item_id: str | None = Field(default=None, min_length=1, max_length=128)
    bond: BondSpecIn | None = None
    bond_id: UUID | None = None
    settlement_date: date
    flat_yield: Decimal
    allow_negative_yields: bool = True

    @field_validator("flat_yield", mode="before")
    @classmethod
    def check_yield(cls, v: Any) -> Decimal:
        return _parse_finite_decimal(v)

    @model_validator(mode="after")
    def require_bond_source(self) -> BatchItemIn:
        if (self.bond is None) == (self.bond_id is None):
            raise ValueError("Provide exactly one of 'bond' or 'bond_id'.")
        return self


class BatchPricingRequest(StrictSchema):
    """Batch pricing request accepting raw item dicts for independent per-record validation.

    Each element of ``items`` is validated independently against ``BatchItemIn`` so a single
    malformed or financially invalid record never fails the remaining valid records in the batch.
    """

    items: list[Any] = Field(
        ...,
        min_length=1,
        description=(
            "List of batch pricing records conforming to BatchItemIn "
            "(optional item_id, either bond or bond_id, settlement_date, flat_yield). "
            "Each record is validated independently."
        ),
    )
    execution_mode: Literal["EXACT_DECIMAL", "VECTORIZED_NUMPY"] = Field(
        default="EXACT_DECIMAL",
        description=(
            "VECTORIZED_NUMPY runs the float64 engine and checks every result against Decimal; "
            "response prices and risk metrics always come from the authoritative Decimal engine."
        ),
    )


class BatchItemErrorOut(ResponseSchema):
    code: str
    message: str
    field_errors: list[dict[str, str]] = Field(default_factory=list)


class BatchItemResultOut(ResponseSchema):
    item_id: str
    index: int
    bond_id: str | None = None
    status: Literal["OK", "INVALID_INPUT", "CALCULATION_ERROR"]
    clean_price: str | None = None
    dirty_price: str | None = None
    accrued_interest: str | None = None
    macaulay_duration: str | None = None
    modified_duration: str | None = None
    convexity: str | None = None
    dv01: str | None = None
    calculation_engine: Literal[
        "DECIMAL",
        "NUMPY_PARITY_CHECKED_DECIMAL",
        "DECIMAL_FALLBACK",
    ] | None = Field(
        default=None,
        description="Decimal is authoritative; NUMPY_PARITY_CHECKED_DECIMAL means float64 parity passed.",
    )
    fallback_reason: str | None = Field(
        default=None,
        description="Reason Decimal was used after vectorized calculation failed or exceeded tolerance.",
    )
    error: BatchItemErrorOut | None = None


class BatchSummaryOut(ResponseSchema):
    total: int
    succeeded: int
    failed: int
    invalid_inputs: int
    calculation_errors: int
    compute_time_ms: str
    vectorized_compared: int = Field(
        default=0,
        description="Vectorized results successfully compared against Decimal results.",
    )
    vectorized_fallbacks: int = Field(
        default=0,
        description="Records where vectorized results failed or did not pass Decimal parity.",
    )


class BatchPricingResponse(ResponseSchema):
    execution_mode: Literal["EXACT_DECIMAL", "VECTORIZED_NUMPY"]
    engine_version: str
    summary: BatchSummaryOut
    results: list[BatchItemResultOut]


# ---------------------------------------------------------------------------
# Analytics Schemas: Yield, Duration & Convexity, Sensitivity, Elasticity
# ---------------------------------------------------------------------------


class YieldSolveRequest(StrictSchema):
    bond: BondSpecIn | None = None
    bond_id: UUID | None = None
    settlement_date: date
    target_price: Decimal = Field(..., gt=Decimal("0"))
    price_basis: PriceBasis = PriceBasis.CLEAN
    tolerance: Decimal = Field(default=Decimal("1e-12"), gt=Decimal("0"), le=Decimal("1e-4"))
    max_iterations: int = Field(default=100, ge=5, le=500)
    allow_negative_yields: bool = True
    bump_bps: Decimal = Field(default=Decimal("1"), gt=Decimal("0"), le=Decimal("100"))
    rounding_config: RoundingConfigIn = Field(default_factory=RoundingConfigIn)
    persist: bool = False

    @field_validator("target_price", "tolerance", "bump_bps", mode="before")
    @classmethod
    def check_finite_decimal(cls, v: Any) -> Decimal:
        return _parse_finite_decimal(v)

    @model_validator(mode="after")
    def require_bond_source(self) -> YieldSolveRequest:
        if (self.bond is None) == (self.bond_id is None):
            raise ValueError("Provide exactly one of 'bond' or 'bond_id'.")
        return self


class YieldSolveResponse(ResponseSchema):
    ytm: str
    implied_clean_price: str
    implied_dirty_price: str
    accrued_interest: str
    iterations: int
    residual: str
    method_used: str
    risk_metrics: RiskMetricsOut
    run_id: str | None = None
    input_hash: str
    engine_version: str
    compute_time_ms: str


class DurationConvexityRequest(StrictSchema):
    bond: BondSpecIn | None = None
    bond_id: UUID | None = None
    settlement_date: date
    flat_yield: Decimal | None = None
    market_snapshot_id: UUID | None = None
    inline_curve: InlineCurveIn | None = None
    spread_bps: Decimal = Decimal("0")
    bump_bps: Decimal = Field(default=Decimal("1"), gt=Decimal("0"), le=Decimal("100"))
    allow_negative_yields: bool = True
    rounding_config: RoundingConfigIn = Field(default_factory=RoundingConfigIn)
    persist: bool = False

    @field_validator("flat_yield", "spread_bps", "bump_bps", mode="before")
    @classmethod
    def check_finite_decimal(cls, v: Any) -> Decimal | None:
        if v is None:
            return None
        return _parse_finite_decimal(v)

    @model_validator(mode="after")
    def validate_sources(self) -> DurationConvexityRequest:
        if (self.bond is None) == (self.bond_id is None):
            raise ValueError("Provide exactly one of 'bond' or 'bond_id'.")
        yield_sources = sum(
            1 for x in (self.flat_yield, self.market_snapshot_id, self.inline_curve) if x is not None
        )
        if yield_sources != 1:
            raise ValueError(
                "Provide exactly one of 'flat_yield', 'market_snapshot_id', or 'inline_curve'."
            )
        return self


class DurationConvexityResponse(ResponseSchema):
    settlement_date: str
    ytm: str
    clean_price: str
    dirty_price: str
    accrued_interest: str
    macaulay_duration: str
    modified_duration: str
    effective_duration: str
    dollar_duration: str
    dv01: str
    convexity: str
    effective_convexity: str
    dollar_convexity: str
    bump_bps: str
    run_id: str | None = None
    input_hash: str
    engine_version: str
    compute_time_ms: str


class SensitivityRequest(StrictSchema):
    bond: BondSpecIn | None = None
    bond_id: UUID | None = None
    settlement_date: date
    base_yield: Decimal
    shock_bps: list[Decimal] = Field(..., min_length=1, max_length=201)
    allow_negative_yields: bool = True
    rounding_config: RoundingConfigIn = Field(default_factory=RoundingConfigIn)
    persist: bool = False

    @field_validator("base_yield", mode="before")
    @classmethod
    def check_base_yield(cls, v: Any) -> Decimal:
        return _parse_finite_decimal(v)

    @field_validator("shock_bps", mode="before")
    @classmethod
    def check_shocks(cls, v: Any) -> list[Decimal]:
        if not isinstance(v, list):
            raise ValueError("shock_bps must be a list of decimal values.")
        return [_parse_finite_decimal(x) for x in v]

    @model_validator(mode="after")
    def require_bond_source(self) -> SensitivityRequest:
        if (self.bond is None) == (self.bond_id is None):
            raise ValueError("Provide exactly one of 'bond' or 'bond_id'.")
        return self


class SensitivityScenarioOut(ResponseSchema):
    shock_bps: str
    shocked_yield: str
    exact_clean_price: str
    exact_dirty_price: str
    price_change: str
    pct_change: str
    duration_approx_price: str
    duration_convexity_approx_price: str
    duration_approx_error: str
    duration_convexity_approx_error: str


class SensitivityResponse(ResponseSchema):
    base_valuation: dict[str, Any]
    scenarios: list[SensitivityScenarioOut]
    run_id: str | None = None
    input_hash: str
    engine_version: str
    compute_time_ms: str


class PiecewiseRegimeIn(StrictSchema):
    min_price: Decimal = Field(..., gt=Decimal("0"))
    max_price: Decimal | None = Field(default=None, gt=Decimal("0"))
    elasticity: Decimal

    @field_validator("min_price", "max_price", "elasticity", mode="before")
    @classmethod
    def check_finite_decimal(cls, v: Any) -> Decimal | None:
        if v is None:
            return None
        return _parse_finite_decimal(v)


class ElasticitySpecIn(StrictSchema):
    model_type: ElasticityModelType
    price_basis: PriceBasis = PriceBasis.CLEAN
    base_price: Decimal = Field(..., gt=Decimal("0"))
    base_quantity: Decimal = Field(..., ge=Decimal("0"))
    elasticity_coefficient: Decimal | None = None
    piecewise_regimes: list[PiecewiseRegimeIn] = Field(default_factory=list)
    negative_quantity_policy: NegativeQuantityPolicy = NegativeQuantityPolicy.REJECT_NEGATIVE
    is_calibrated_market_data: bool = False
    calibration_note: str = Field(
        default=(
            "Analytical demand-response parameterization; does not represent empirical "
            "market behavior without calibrated order-book or issuance data."
        ),
        max_length=500,
    )

    @field_validator("base_price", "base_quantity", "elasticity_coefficient", mode="before")
    @classmethod
    def check_finite_decimal(cls, v: Any) -> Decimal | None:
        if v is None:
            return None
        return _parse_finite_decimal(v)

    def to_domain(self) -> ElasticitySpec:
        return ElasticitySpec(
            model_type=self.model_type,
            price_basis=self.price_basis,
            base_price=self.base_price,
            base_quantity=self.base_quantity,
            elasticity_coefficient=self.elasticity_coefficient,
            piecewise_regimes=tuple(
                PiecewiseRegime(r.min_price, r.max_price, r.elasticity) for r in self.piecewise_regimes
            ),
            negative_quantity_policy=self.negative_quantity_policy,
            is_calibrated_market_data=self.is_calibrated_market_data,
            calibration_note=self.calibration_note,
        )


class ElasticityConfigWriteRequest(StrictSchema):
    name: str = Field(..., min_length=2, max_length=128)
    elasticity_spec: ElasticitySpecIn


class ElasticityRequest(StrictSchema):
    bond: BondSpecIn | None = None
    bond_id: UUID | None = None
    settlement_date: date
    base_yield: Decimal
    elasticity_spec: ElasticitySpecIn
    shock_bps: list[Decimal] = Field(..., min_length=1, max_length=201)
    allow_negative_yields: bool = True
    rounding_config: RoundingConfigIn = Field(default_factory=RoundingConfigIn)
    persist: bool = False

    @field_validator("base_yield", mode="before")
    @classmethod
    def check_base_yield(cls, v: Any) -> Decimal:
        return _parse_finite_decimal(v)

    @field_validator("shock_bps", mode="before")
    @classmethod
    def check_shocks(cls, v: Any) -> list[Decimal]:
        if not isinstance(v, list):
            raise ValueError("shock_bps must be a list of decimal values.")
        return [_parse_finite_decimal(x) for x in v]

    @model_validator(mode="after")
    def require_bond_source(self) -> ElasticityRequest:
        if (self.bond is None) == (self.bond_id is None):
            raise ValueError("Provide exactly one of 'bond' or 'bond_id'.")
        return self


class ElasticityPointOut(ResponseSchema):
    shock_bps: str
    shocked_yield: str
    clean_price: str
    dirty_price: str
    evaluated_price: str
    projected_quantity: str
    quantity_delta: str
    quantity_pct_change: str
    issuance_value: str
    revenue_delta: str
    point_elasticity: str
    yield_elasticity_of_demand: str
    model_disclaimer: str


class ElasticityResponse(ResponseSchema):
    base_valuation: dict[str, Any]
    elasticity_spec: dict[str, Any]
    scenarios: list[ElasticityPointOut]
    is_calibrated_market_data: bool
    model_disclaimer: str
    run_id: str | None = None
    input_hash: str
    engine_version: str
    compute_time_ms: str


# ---------------------------------------------------------------------------
# Market Data & Audit Schemas
# ---------------------------------------------------------------------------


class HolidayIn(StrictSchema):
    holiday_date: date
    description: str | None = Field(default=None, max_length=128)


class HolidayOut(ResponseSchema):
    holiday_date: str
    description: str | None = None


class CalendarCreateRequest(StrictSchema):
    code: str = Field(..., min_length=2, max_length=32)
    name: str = Field(..., min_length=2, max_length=128)
    weekend_days: list[int] = Field(default_factory=lambda: [5, 6], max_length=7)
    holidays: list[HolidayIn] = Field(default_factory=list)

    @field_validator("weekend_days")
    @classmethod
    def validate_weekend_days(cls, value: list[int]) -> list[int]:
        if any(day < 0 or day > 6 for day in value):
            raise ValueError("weekend_days must use ISO weekday numbers from 0 to 6.")
        if len(set(value)) != len(value):
            raise ValueError("weekend_days must not contain duplicates.")
        return value

    @field_validator("holidays")
    @classmethod
    def validate_unique_holidays(cls, value: list[HolidayIn]) -> list[HolidayIn]:
        dates = [holiday.holiday_date for holiday in value]
        if len(set(dates)) != len(dates):
            raise ValueError("Holiday dates must be unique within a calendar.")
        return value


class CalendarResponse(ResponseSchema):
    id: UUID
    code: str
    name: str
    weekend_days: list[int]
    holiday_count: int
    holidays: list[HolidayOut]


class PaginatedCalendarsResponse(ResponseSchema):
    items: list[CalendarResponse]
    pagination: PaginationMetaOut


class MarketSnapshotCreateRequest(StrictSchema):
    name: str = Field(..., min_length=2, max_length=128)
    as_of_date: date
    curve_type: Literal["ZERO_CURVE", "PAR_CURVE"] = "ZERO_CURVE"
    interpolation_method: InterpolationMethod = InterpolationMethod.LINEAR_ZERO
    extrapolation_policy: ExtrapolationPolicy = ExtrapolationPolicy.REJECT
    compounding_convention: CompoundingConvention = CompoundingConvention.ANNUAL
    day_count_convention: DayCountConvention = DayCountConvention.ACT_365_FIXED
    points: list[CurvePointIn] = Field(..., min_length=1, max_length=200)


class MarketSnapshotResponse(ResponseSchema):
    id: UUID
    name: str
    as_of_date: str
    curve_type: str
    interpolation_method: str
    extrapolation_policy: str
    compounding_convention: str
    day_count_convention: str
    points: list[CurvePointOut]


class PaginatedMarketSnapshotsResponse(ResponseSchema):
    items: list[MarketSnapshotResponse]
    pagination: PaginationMetaOut


class ElasticityConfigResponse(ResponseSchema):
    id: UUID
    name: str
    elasticity_spec: dict[str, Any]
    created_at: datetime


class PaginatedElasticityConfigsResponse(ResponseSchema):
    items: list[ElasticityConfigResponse]
    pagination: PaginationMetaOut


class ValuationRunSummaryOut(ResponseSchema):
    id: str
    run_type: str
    settlement_date: str
    engine_version: str
    input_hash: str
    clean_price: str | None = None
    dirty_price: str | None = None
    accrued_interest: str | None = None
    ytm: str | None = None
    modified_duration: str | None = None
    convexity: str | None = None
    compute_time_ms: str
    created_at: str


class PaginatedValuationRunsResponse(ResponseSchema):
    items: list[ValuationRunSummaryOut]
    pagination: PaginationMetaOut


class ReplayValuationResponse(ResponseSchema):
    run_id: str
    run_type: str
    matches_original: bool
    field_diffs: dict[str, dict[str, str | None]]
    replay_compute_time_ms: str
