export type DayCountConvention =
  | 'ACT_ACT_ICMA'
  | 'ACT_ACT_ISDA'
  | 'ACT_365_FIXED'
  | 'ACT_360'
  | 'THIRTY_360_US'
  | 'THIRTY_E_360';

export type CompoundingConvention = 'PERIODIC' | 'ANNUAL' | 'CONTINUOUS';
export type BusinessDayConvention = 'UNADJUSTED' | 'FOLLOWING' | 'MODIFIED_FOLLOWING' | 'PRECEDING';
export type ScheduleDirection = 'BACKWARD_FROM_MATURITY' | 'FORWARD_FROM_ISSUE';
export type InterpolationMethod = 'LINEAR_ZERO' | 'LOG_LINEAR_DF' | 'CUBIC_SPLINE_ZERO';
export type ExtrapolationPolicy = 'REJECT' | 'FLAT';
export type RoundingMode = 'ROUND_HALF_EVEN' | 'ROUND_HALF_UP';
export type PriceBasis = 'CLEAN' | 'DIRTY';
export type ElasticityModelType = 'CONSTANT_ELASTICITY' | 'LINEAR' | 'PIECEWISE';
export type NegativeQuantityPolicy = 'CLAMP_ZERO' | 'REJECT_NEGATIVE';

export interface PaginationMeta {
  total: number;
  limit: number;
  offset: number;
  returned: number;
  has_more: boolean;
}

export interface PaginatedResponse<T> {
  items: T[];
  pagination: PaginationMeta;
}

export interface BondFormState {
  name: string;
  isin: string;
  currency: string;
  face_value: string;
  redemption_value: string;
  coupon_rate: string;
  coupon_frequency: 0 | 1 | 2 | 4 | 12;
  issue_date: string;
  dated_date: string;
  maturity_date: string;
  first_coupon_date: string;
  last_coupon_date: string;
  day_count_convention: DayCountConvention;
  compounding_convention: CompoundingConvention;
  business_day_convention: BusinessDayConvention;
  schedule_direction: ScheduleDirection;
  adjusted_accrual: boolean;
  end_of_month: boolean;
  ex_dividend_days: number;
  calendar_id: string;
}

export interface RegisteredBond {
  id: string;
  name: string;
  isin: string | null;
  currency: string;
  face_value: string;
  redemption_value: string;
  coupon_rate: string;
  coupon_frequency: 0 | 1 | 2 | 4 | 12;
  issue_date: string;
  dated_date: string;
  first_coupon_date: string | null;
  last_coupon_date: string | null;
  maturity_date: string;
  day_count_convention: DayCountConvention;
  compounding_convention: CompoundingConvention;
  business_day_convention: BusinessDayConvention;
  schedule_direction: ScheduleDirection;
  adjusted_accrual: boolean;
  end_of_month: boolean;
  ex_dividend_days: number;
  calendar_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface RoundingConfig {
  rounding_mode: RoundingMode;
  price_decimals: number;
  yield_decimals: number;
  risk_decimals: number;
}

export interface CashFlowRow {
  sequence_no: number;
  accrual_start_date: string;
  accrual_end_date: string;
  payment_date: string;
  accrual_days: number;
  day_count_fraction: string;
  coupon_amount: string;
  principal_amount: string;
  total_cashflow: string;
  stub_type?: string;
  is_stub: boolean;
  is_ex_dividend_excluded: boolean;
  time_to_payment_years: string | null;
  discount_factor: string | null;
  present_value: string | null;
}

export interface ScheduleResponse {
  bond_name: string;
  settlement_date: string | null;
  total_periods: number;
  cashflows: CashFlowRow[];
}

export interface RiskMetrics {
  macaulay_duration: string;
  modified_duration: string;
  effective_duration: string;
  convexity: string;
  effective_convexity: string;
  dv01: string;
  bump_bps: string;
  dollar_duration?: string | null;
  dollar_convexity?: string | null;
}

export interface ValuationResponse {
  settlement_date: string;
  dirty_price: string;
  clean_price: string;
  accrued_interest: string;
  dirty_price_per_100: string;
  clean_price_per_100: string;
  accrued_interest_per_100: string;
  ytm: string;
  risk_metrics: RiskMetrics;
  cashflows: CashFlowRow[];
  assumptions: Record<string, string | number | boolean>;
  run_id: string | null;
  input_hash: string;
  engine_version: string;
  compute_time_ms: string;
}

export interface YieldSolveResponse {
  ytm: string;
  implied_clean_price: string;
  implied_dirty_price: string;
  accrued_interest: string;
  iterations: number;
  residual: string;
  method_used: string;
  risk_metrics: RiskMetrics;
  run_id: string | null;
  input_hash: string;
  engine_version: string;
  compute_time_ms: string;
}

export interface DurationConvexityResponse {
  settlement_date: string;
  ytm: string;
  clean_price: string;
  dirty_price: string;
  accrued_interest: string;
  macaulay_duration: string;
  modified_duration: string;
  effective_duration: string;
  dollar_duration: string;
  dv01: string;
  convexity: string;
  effective_convexity: string;
  dollar_convexity: string;
  bump_bps: string;
  run_id: string | null;
  input_hash: string;
  engine_version: string;
  compute_time_ms: string;
}

export interface SensitivityScenario {
  shock_bps: string;
  shocked_yield: string;
  exact_clean_price: string;
  exact_dirty_price: string;
  price_change: string;
  pct_change: string;
  duration_approx_price: string;
  duration_convexity_approx_price: string;
  duration_approx_error: string;
  duration_convexity_approx_error: string;
}

export interface SensitivityResponse {
  base_valuation: ValuationResponse;
  scenarios: SensitivityScenario[];
  run_id: string | null;
  input_hash: string;
  engine_version: string;
  compute_time_ms: string;
}

export interface PiecewiseRegime {
  min_price: string;
  max_price: string | null;
  elasticity: string;
}

export interface ElasticityScenario {
  shock_bps: string;
  shocked_yield: string;
  clean_price: string;
  dirty_price: string;
  evaluated_price: string;
  projected_quantity: string;
  quantity_delta: string;
  quantity_pct_change: string;
  issuance_value: string;
  revenue_delta: string;
  point_elasticity: string;
  yield_elasticity_of_demand: string;
  model_disclaimer?: string;
}

export interface ElasticityResponse {
  base_valuation: ValuationResponse;
  elasticity_spec?: Record<string, unknown>;
  scenarios: ElasticityScenario[];
  is_calibrated_market_data: boolean;
  model_disclaimer: string;
  run_id: string | null;
  input_hash: string;
  engine_version: string;
  compute_time_ms: string;
}

export interface BatchItemError {
  code: string;
  message: string;
  field_errors: Array<{ loc: string; msg: string; type: string }>;
}

export interface BatchItemResult {
  item_id: string;
  index: number;
  bond_id: string | null;
  status: 'OK' | 'INVALID_INPUT' | 'CALCULATION_ERROR';
  clean_price: string | null;
  dirty_price: string | null;
  accrued_interest: string | null;
  macaulay_duration: string | null;
  modified_duration: string | null;
  convexity: string | null;
  dv01: string | null;
  calculation_engine: 'DECIMAL' | 'NUMPY_PARITY_CHECKED_DECIMAL' | 'DECIMAL_FALLBACK' | null;
  fallback_reason: string | null;
  error: BatchItemError | null;
}

export interface BatchResponse {
  execution_mode: 'EXACT_DECIMAL' | 'VECTORIZED_NUMPY';
  engine_version: string;
  summary: {
    total: number;
    succeeded: number;
    failed: number;
    invalid_inputs: number;
    calculation_errors: number;
    compute_time_ms: string;
    vectorized_compared: number;
    vectorized_fallbacks: number;
  };
  results: BatchItemResult[];
}

export interface MarketSnapshot {
  id: string;
  name: string;
  as_of_date: string;
  curve_type: 'ZERO_CURVE' | 'PAR_CURVE';
  interpolation_method: InterpolationMethod;
  extrapolation_policy: ExtrapolationPolicy;
  compounding_convention: CompoundingConvention;
  day_count_convention: DayCountConvention;
  points: Array<{ tenor_years: string; rate: string }>;
}

export interface HolidayCalendar {
  id: string;
  code: string;
  name: string;
  weekend_days: number[];
  holiday_count: number;
  holidays: Array<{ holiday_date: string; description?: string | null }>;
}

export interface CalendarWritePayload {
  code: string;
  name: string;
  weekend_days: number[];
  holidays: Array<{ holiday_date: string; description?: string | null }>;
}

export interface MarketSnapshotWritePayload {
  name: string;
  as_of_date: string;
  curve_type: 'ZERO_CURVE' | 'PAR_CURVE';
  interpolation_method: InterpolationMethod;
  extrapolation_policy: ExtrapolationPolicy;
  compounding_convention: CompoundingConvention;
  day_count_convention: DayCountConvention;
  points: Array<{ tenor_years: string; rate: string }>;
}

export interface ElasticitySpecPayload {
  model_type: ElasticityModelType;
  price_basis: PriceBasis;
  base_price: string;
  base_quantity: string;
  elasticity_coefficient?: string | null;
  piecewise_regimes?: PiecewiseRegime[];
  negative_quantity_policy: NegativeQuantityPolicy;
  is_calibrated_market_data?: boolean;
  calibration_note?: string;
}

export interface ElasticityConfig {
  id: string;
  name: string;
  elasticity_spec: ElasticitySpecPayload;
  created_at: string;
}

export interface ElasticityConfigWritePayload {
  name: string;
  elasticity_spec: ElasticitySpecPayload;
}

export interface ValuationRunRecord {
  id: string;
  run_type: string;
  settlement_date: string;
  engine_version: string;
  input_hash: string;
  clean_price: string | null;
  dirty_price: string | null;
  accrued_interest: string | null;
  ytm: string | null;
  modified_duration: string | null;
  convexity: string | null;
  compute_time_ms: string;
  created_at: string;
}

export interface ReplayResponse {
  run_id: string;
  run_type: string;
  matches_original: boolean;
  field_diffs: Record<string, { original: string | null; replayed: string }>;
  replay_compute_time_ms: string;
}

export interface HealthResponse {
  status: 'ok' | 'degraded';
  service: string;
  api_version: string;
  engine_version: string;
  environment: string;
  database: 'connected' | 'unavailable';
  timestamp: string;
  uptime_seconds: number;
}

export interface ReadyResponse {
  status: 'ready';
  database: 'connected';
  engine_version: string;
}

export interface RecentRequestMetric {
  timestamp: string;
  method: string;
  path: string;
  status_code: number;
  duration_ms: number;
  error_code: string | null;
}

export interface SystemMetricsResponse {
  total_requests: number;
  total_calculations: number;
  total_errors: number;
  error_rate: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
  max_latency_ms: number;
  calculations_by_type: Record<string, number>;
  errors_by_status: Record<string, number>;
  errors_by_code: Record<string, number>;
  recent_requests: RecentRequestMetric[];
}

export interface ConventionsMetadata {
  supported: {
    day_count_conventions: DayCountConvention[];
    coupon_frequencies: number[];
    compounding_conventions: CompoundingConvention[];
    business_day_conventions: BusinessDayConvention[];
    schedule_directions: ScheduleDirection[];
    interpolation_methods: InterpolationMethod[];
    extrapolation_policies: ExtrapolationPolicy[];
    rounding_modes: RoundingMode[];
    price_bases: PriceBasis[];
    elasticity_models: ElasticityModelType[];
    negative_quantity_policies: NegativeQuantityPolicy[];
  };
  unsupported: string[];
}

export interface ApiErrorInfo {
  code: string;
  message: string;
  trace_id?: string;
  details?: Record<string, unknown>;
}
