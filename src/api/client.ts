import type {
  ApiErrorInfo,
  BatchResponse,
  BondFormState,
  CalendarWritePayload,
  ConventionsMetadata,
  DurationConvexityResponse,
  ElasticityConfig,
  ElasticityConfigWritePayload,
  ElasticityResponse,
  HealthResponse,
  HolidayCalendar,
  MarketSnapshot,
  MarketSnapshotWritePayload,
  PaginatedResponse,
  ReadyResponse,
  RegisteredBond,
  ReplayResponse,
  RoundingConfig,
  ScheduleResponse,
  SensitivityResponse,
  SystemMetricsResponse,
  ValuationResponse,
  ValuationRunRecord,
  YieldSolveResponse,
} from './types';

export const DEFAULT_ROUNDING: RoundingConfig = {
  rounding_mode: 'ROUND_HALF_EVEN',
  price_decimals: 8,
  yield_decimals: 10,
  risk_decimals: 8,
};

export class BondForgeApiError extends Error {
  public readonly info: ApiErrorInfo;
  public readonly status: number;

  constructor(info: ApiErrorInfo, status: number) {
    super(info.message);
    this.info = info;
    this.status = status;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api/v1${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
  });

  const payload = await res.json().catch(() => null);
  if (!res.ok) {
    const errObj: ApiErrorInfo = payload?.error ?? {
      code: `HTTP_${res.status}`,
      message: res.statusText || 'API request failed.',
    };
    throw new BondForgeApiError(errObj, res.status);
  }
  return payload as T;
}

export function buildBondPayload(bond: BondFormState) {
  return {
    name: bond.name.trim() || 'Fixed-Rate Bond',
    isin: bond.isin.trim() ? bond.isin.trim().toUpperCase() : null,
    currency: bond.currency.trim().toUpperCase() || 'INR',
    face_value: bond.face_value.trim(),
    redemption_value: bond.redemption_value.trim() || bond.face_value.trim(),
    coupon_rate: bond.coupon_rate.trim(),
    coupon_frequency: bond.coupon_frequency,
    issue_date: bond.issue_date,
    dated_date: bond.dated_date,
    maturity_date: bond.maturity_date,
    first_coupon_date: bond.first_coupon_date.trim() || null,
    last_coupon_date: bond.last_coupon_date.trim() || null,
    day_count_convention: bond.day_count_convention,
    compounding_convention: bond.compounding_convention,
    business_day_convention: bond.business_day_convention,
    schedule_direction: bond.schedule_direction,
    adjusted_accrual: bond.adjusted_accrual,
    end_of_month: bond.end_of_month,
    ex_dividend_days: bond.ex_dividend_days,
    calendar_id: bond.calendar_id || null,
  };
}

export function bondToFormState(bond: RegisteredBond): BondFormState {
  return {
    name: bond.name,
    isin: bond.isin ?? '',
    currency: bond.currency,
    face_value: bond.face_value,
    redemption_value: bond.redemption_value,
    coupon_rate: bond.coupon_rate,
    coupon_frequency: bond.coupon_frequency,
    issue_date: bond.issue_date,
    dated_date: bond.dated_date,
    maturity_date: bond.maturity_date,
    first_coupon_date: bond.first_coupon_date ?? '',
    last_coupon_date: bond.last_coupon_date ?? '',
    day_count_convention: bond.day_count_convention,
    compounding_convention: bond.compounding_convention,
    business_day_convention: bond.business_day_convention,
    schedule_direction: bond.schedule_direction,
    adjusted_accrual: bond.adjusted_accrual,
    end_of_month: bond.end_of_month,
    ex_dividend_days: bond.ex_dividend_days,
    calendar_id: bond.calendar_id ?? '',
  };
}

export const api = {
  // System & Monitoring
  getHealth: () => requestJson<HealthResponse>('/health'),
  getReady: () => requestJson<ReadyResponse>('/ready'),
  getMetrics: () => requestJson<SystemMetricsResponse>('/metrics'),
  getConventions: () => requestJson<ConventionsMetadata>('/conventions'),

  // Bond Management (1, 2, 3)
  registerBond: (body: ReturnType<typeof buildBondPayload>) =>
    requestJson<RegisteredBond>('/bonds', { method: 'POST', body: JSON.stringify(body) }),
  updateBond: (bondId: string, body: ReturnType<typeof buildBondPayload>) =>
    requestJson<RegisteredBond>(`/bonds/${encodeURIComponent(bondId)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
  deleteBond: (bondId: string) =>
    requestJson<void>(`/bonds/${encodeURIComponent(bondId)}`, { method: 'DELETE' }),

  listBonds: (params?: {
    limit?: number;
    offset?: number;
    currency?: string;
    isin?: string;
    day_count_convention?: string;
  }) => {
    const qs = new URLSearchParams();
    if (params?.limit !== undefined) qs.set('limit', String(params.limit));
    if (params?.offset !== undefined) qs.set('offset', String(params.offset));
    if (params?.currency) qs.set('currency', params.currency);
    if (params?.isin) qs.set('isin', params.isin);
    if (params?.day_count_convention) qs.set('day_count_convention', params.day_count_convention);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return requestJson<PaginatedResponse<RegisteredBond>>(`/bonds${suffix}`);
  },

  getBond: (bondId: string) => requestJson<RegisteredBond>(`/bonds/${encodeURIComponent(bondId)}`),

  // Market Data
  createCalendar: (body: CalendarWritePayload) =>
    requestJson<HolidayCalendar>('/calendars', { method: 'POST', body: JSON.stringify(body) }),
  getCalendar: (calendarId: string) =>
    requestJson<HolidayCalendar>(`/calendars/${encodeURIComponent(calendarId)}`),
  listCalendars: (limit = 50, offset = 0) =>
    requestJson<PaginatedResponse<HolidayCalendar>>(`/calendars?limit=${limit}&offset=${offset}`),

  createMarketSnapshot: (body: MarketSnapshotWritePayload) =>
    requestJson<MarketSnapshot>('/market-snapshots', { method: 'POST', body: JSON.stringify(body) }),
  getMarketSnapshot: (snapshotId: string) =>
    requestJson<MarketSnapshot>(`/market-snapshots/${encodeURIComponent(snapshotId)}`),
  listMarketSnapshots: (limit = 50, offset = 0) =>
    requestJson<PaginatedResponse<MarketSnapshot>>(`/market-snapshots?limit=${limit}&offset=${offset}`),

  // Saved analytics configurations
  createElasticityConfig: (body: ElasticityConfigWritePayload) =>
    requestJson<ElasticityConfig>('/elasticity-configs', { method: 'POST', body: JSON.stringify(body) }),
  listElasticityConfigs: (limit = 50, offset = 0) =>
    requestJson<PaginatedResponse<ElasticityConfig>>(`/elasticity-configs?limit=${limit}&offset=${offset}`),
  getElasticityConfig: (configId: string) =>
    requestJson<ElasticityConfig>(`/elasticity-configs/${encodeURIComponent(configId)}`),
  updateElasticityConfig: (configId: string, body: ElasticityConfigWritePayload) =>
    requestJson<ElasticityConfig>(`/elasticity-configs/${encodeURIComponent(configId)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
  deleteElasticityConfig: (configId: string) =>
    requestJson<void>(`/elasticity-configs/${encodeURIComponent(configId)}`, { method: 'DELETE' }),

  // Pricing (4, 5 + schedule)
  calculatePrice: (body: {
    bond?: ReturnType<typeof buildBondPayload>;
    bond_id?: string;
    settlement_date: string;
    flat_yield?: string | null;
    market_snapshot_id?: string | null;
    spread_bps?: string;
    bump_bps?: string;
    allow_negative_yields?: boolean;
    rounding_config?: RoundingConfig;
    include_schedule?: boolean;
    persist?: boolean;
  }) =>
    requestJson<ValuationResponse>('/pricing/calculate', {
      method: 'POST',
      body: JSON.stringify({
        rounding_config: DEFAULT_ROUNDING,
        include_schedule: true,
        ...body,
      }),
    }),

  generateSchedule: (body: {
    bond?: ReturnType<typeof buildBondPayload>;
    bond_id?: string;
    settlement_date?: string;
  }) => requestJson<ScheduleResponse>('/pricing/schedule', { method: 'POST', body: JSON.stringify(body) }),

  batchPrice: (body: {
    items: Array<Record<string, unknown>>;
    execution_mode: 'EXACT_DECIMAL' | 'VECTORIZED_NUMPY';
  }) => requestJson<BatchResponse>('/pricing/batch', { method: 'POST', body: JSON.stringify(body) }),

  // Analytics (6, 7, 8, 9)
  solveYield: (body: {
    bond?: ReturnType<typeof buildBondPayload>;
    bond_id?: string;
    settlement_date: string;
    target_price: string;
    price_basis: 'CLEAN' | 'DIRTY';
    tolerance?: string;
    max_iterations?: number;
    allow_negative_yields?: boolean;
    bump_bps?: string;
    rounding_config?: RoundingConfig;
    persist?: boolean;
  }) =>
    requestJson<YieldSolveResponse>('/analytics/yield', {
      method: 'POST',
      body: JSON.stringify({ rounding_config: DEFAULT_ROUNDING, ...body }),
    }),

  calculateDuration: (body: {
    bond?: ReturnType<typeof buildBondPayload>;
    bond_id?: string;
    settlement_date: string;
    flat_yield?: string | null;
    market_snapshot_id?: string | null;
    spread_bps?: string;
    bump_bps?: string;
    allow_negative_yields?: boolean;
    rounding_config?: RoundingConfig;
    persist?: boolean;
  }) =>
    requestJson<DurationConvexityResponse>('/analytics/duration', {
      method: 'POST',
      body: JSON.stringify({ rounding_config: DEFAULT_ROUNDING, ...body }),
    }),

  calculateSensitivity: (body: {
    bond?: ReturnType<typeof buildBondPayload>;
    bond_id?: string;
    settlement_date: string;
    base_yield: string;
    shock_bps: string[];
    allow_negative_yields?: boolean;
    rounding_config?: RoundingConfig;
    persist?: boolean;
  }) =>
    requestJson<SensitivityResponse>('/analytics/sensitivity', {
      method: 'POST',
      body: JSON.stringify({ rounding_config: DEFAULT_ROUNDING, ...body }),
    }),

  calculateElasticity: (body: {
    bond?: ReturnType<typeof buildBondPayload>;
    bond_id?: string;
    settlement_date: string;
    base_yield: string;
    elasticity_spec: {
      model_type: 'CONSTANT_ELASTICITY' | 'LINEAR' | 'PIECEWISE';
      price_basis: 'CLEAN' | 'DIRTY';
      base_price: string;
      base_quantity: string;
      elasticity_coefficient?: string | null;
      piecewise_regimes?: Array<{ min_price: string; max_price: string | null; elasticity: string }>;
      negative_quantity_policy: 'CLAMP_ZERO' | 'REJECT_NEGATIVE';
      is_calibrated_market_data?: boolean;
      calibration_note?: string;
    };
    shock_bps: string[];
    allow_negative_yields?: boolean;
    rounding_config?: RoundingConfig;
    persist?: boolean;
  }) =>
    requestJson<ElasticityResponse>('/analytics/elasticity', {
      method: 'POST',
      body: JSON.stringify({ rounding_config: DEFAULT_ROUNDING, ...body }),
    }),

  // Audit Runs
  listValuations: (limit = 25, offset = 0) =>
    requestJson<PaginatedResponse<ValuationRunRecord>>(`/valuations?limit=${limit}&offset=${offset}`),

  replayValuation: (runId: string) =>
    requestJson<ReplayResponse>(`/valuations/${encodeURIComponent(runId)}/replay`, { method: 'POST' }),
};
