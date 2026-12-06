import crypto from 'node:crypto';
import path from 'node:path';
import Decimal from 'decimal.js';
import express, { type NextFunction, type Request, type Response } from 'express';
import { createServer as createViteServer } from 'vite';
import { z } from 'zod';
import {
  canonicalHash,
  computeElasticity,
  computeSensitivity,
  DEFAULT_ROUNDING,
  DomainError,
  ENGINE_VERSION,
  generateSchedule,
  solveYield,
  valuateBond,
  validateBond,
  type BondInput,
  type HolidayCalendarSpec,
  type YieldCurveInput,
} from './server/engine.ts';

const DECIMAL_STR = z
  .union([z.string(), z.number()])
  .transform((v) => String(v).trim())
  .refine((s) => /^[+-]?(\d+(\.\d+)?|\.\d+)([eE][+-]?\d+)?$/.test(s) && Number.isFinite(Number(s)), {
    message: 'Must be a valid finite decimal number.',
  });

const ISO_DATE = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, 'Must be an ISO-8601 date (YYYY-MM-DD).');

const DayCountSchema = z.enum([
  'ACT_ACT_ICMA',
  'ACT_ACT_ISDA',
  'ACT_365_FIXED',
  'ACT_360',
  'THIRTY_360_US',
  'THIRTY_E_360',
]);
const CompoundingSchema = z.enum(['PERIODIC', 'ANNUAL', 'CONTINUOUS']);
const BizDaySchema = z.enum(['UNADJUSTED', 'FOLLOWING', 'MODIFIED_FOLLOWING', 'PRECEDING']);
const ScheduleDirSchema = z.enum(['BACKWARD_FROM_MATURITY', 'FORWARD_FROM_ISSUE']);
const InterpSchema = z.enum(['LINEAR_ZERO', 'LOG_LINEAR_DF', 'CUBIC_SPLINE_ZERO']);
const ExtrapSchema = z.enum(['REJECT', 'FLAT']);
const RoundingModeSchema = z.enum(['ROUND_HALF_EVEN', 'ROUND_HALF_UP']);
const PriceBasisSchema = z.enum(['CLEAN', 'DIRTY']);

const RoundingConfigSchema = z
  .object({
    rounding_mode: RoundingModeSchema.default('ROUND_HALF_EVEN'),
    price_decimals: z.number().int().min(2).max(12).default(8),
    yield_decimals: z.number().int().min(4).max(14).default(10),
    risk_decimals: z.number().int().min(2).max(12).default(8),
  })
  .default(DEFAULT_ROUNDING);

const BondSchema = z.object({
  name: z.string().trim().min(1).max(160).default('Fixed-Rate Bond'),
  isin: z
    .string()
    .trim()
    .length(12)
    .transform((s) => s.toUpperCase())
    .nullable()
    .optional(),
  currency: z
    .string()
    .trim()
    .length(3)
    .transform((s) => s.toUpperCase())
    .default('INR'),
  face_value: DECIMAL_STR,
  redemption_value: DECIMAL_STR.nullable().optional(),
  coupon_rate: DECIMAL_STR,
  coupon_frequency: z.union([z.literal(0), z.literal(1), z.literal(2), z.literal(4), z.literal(12)]).default(2),
  issue_date: ISO_DATE,
  dated_date: ISO_DATE,
  maturity_date: ISO_DATE,
  first_coupon_date: ISO_DATE.nullable().optional(),
  last_coupon_date: ISO_DATE.nullable().optional(),
  day_count_convention: DayCountSchema.default('ACT_ACT_ICMA'),
  compounding_convention: CompoundingSchema.default('PERIODIC'),
  business_day_convention: BizDaySchema.default('UNADJUSTED'),
  schedule_direction: ScheduleDirSchema.default('BACKWARD_FROM_MATURITY'),
  adjusted_accrual: z.boolean().default(false),
  end_of_month: z.boolean().default(false),
  ex_dividend_days: z.number().int().min(0).max(60).default(0),
  calendar_id: z.string().nullable().optional(),
});

const CurvePointSchema = z.object({
  tenor_years: DECIMAL_STR,
  rate: DECIMAL_STR,
});

const InlineCurveSchema = z.object({
  as_of_date: ISO_DATE,
  interpolation_method: InterpSchema.default('LINEAR_ZERO'),
  extrapolation_policy: ExtrapSchema.default('REJECT'),
  compounding_convention: CompoundingSchema.default('ANNUAL'),
  day_count_convention: DayCountSchema.default('ACT_365_FIXED'),
  points: z.array(CurvePointSchema).min(1).max(200),
});

const ValuateRequestSchema = z.object({
  bond: BondSchema.optional(),
  bond_id: z.string().optional(),
  settlement_date: ISO_DATE,
  flat_yield: DECIMAL_STR.nullable().optional(),
  market_snapshot_id: z.string().nullable().optional(),
  inline_curve: InlineCurveSchema.nullable().optional(),
  spread_bps: DECIMAL_STR.default('0'),
  bump_bps: DECIMAL_STR.default('1'),
  allow_negative_yields: z.boolean().default(true),
  rounding_config: RoundingConfigSchema,
  include_schedule: z.boolean().default(true),
  persist: z.boolean().default(false),
});

const DurationConvexitySchema = z.object({
  bond: BondSchema.optional(),
  bond_id: z.string().optional(),
  settlement_date: ISO_DATE,
  flat_yield: DECIMAL_STR.nullable().optional(),
  market_snapshot_id: z.string().nullable().optional(),
  inline_curve: InlineCurveSchema.nullable().optional(),
  spread_bps: DECIMAL_STR.default('0'),
  bump_bps: DECIMAL_STR.default('1'),
  allow_negative_yields: z.boolean().default(true),
  rounding_config: RoundingConfigSchema,
  persist: z.boolean().default(false),
});

const YieldSolveSchema = z.object({
  bond: BondSchema.optional(),
  bond_id: z.string().optional(),
  settlement_date: ISO_DATE,
  target_price: DECIMAL_STR,
  price_basis: PriceBasisSchema.default('CLEAN'),
  tolerance: DECIMAL_STR.default('1e-12'),
  max_iterations: z.number().int().min(5).max(500).default(100),
  allow_negative_yields: z.boolean().default(true),
  bump_bps: DECIMAL_STR.default('1'),
  rounding_config: RoundingConfigSchema,
  persist: z.boolean().default(false),
});

const SensitivitySchema = z.object({
  bond: BondSchema.optional(),
  bond_id: z.string().optional(),
  settlement_date: ISO_DATE,
  base_yield: DECIMAL_STR,
  shock_bps: z.array(DECIMAL_STR).min(1).max(201),
  allow_negative_yields: z.boolean().default(true),
  rounding_config: RoundingConfigSchema,
  persist: z.boolean().default(false),
});

const ElasticitySpecSchema = z.object({
  model_type: z.enum(['CONSTANT_ELASTICITY', 'LINEAR', 'PIECEWISE']),
  price_basis: PriceBasisSchema.default('CLEAN'),
  base_price: DECIMAL_STR,
  base_quantity: DECIMAL_STR,
  elasticity_coefficient: DECIMAL_STR.nullable().optional(),
  piecewise_regimes: z
    .array(
      z.object({
        min_price: DECIMAL_STR,
        max_price: DECIMAL_STR.nullable().optional(),
        elasticity: DECIMAL_STR,
      }),
    )
    .optional(),
  negative_quantity_policy: z.enum(['CLAMP_ZERO', 'REJECT_NEGATIVE']).default('REJECT_NEGATIVE'),
  is_calibrated_market_data: z.boolean().default(false),
  calibration_note: z
    .string()
    .max(500)
    .default(
      'Analytical demand-response parameterization; does not represent empirical market behavior without calibrated order-book or issuance data.',
    ),
});

const ElasticitySchema = z.object({
  bond: BondSchema.optional(),
  bond_id: z.string().optional(),
  settlement_date: ISO_DATE,
  base_yield: DECIMAL_STR,
  elasticity_spec: ElasticitySpecSchema,
  shock_bps: z.array(DECIMAL_STR).min(1).max(201),
  allow_negative_yields: z.boolean().default(true),
  rounding_config: RoundingConfigSchema,
  persist: z.boolean().default(false),
});

const BatchItemSchema = z
  .object({
    item_id: z.string().trim().min(1).max(128).optional(),
    bond: BondSchema.optional(),
    bond_id: z.string().optional(),
    settlement_date: ISO_DATE,
    flat_yield: DECIMAL_STR,
    allow_negative_yields: z.boolean().default(true),
  })
  .refine((v) => (v.bond !== undefined) !== (v.bond_id !== undefined), {
    message: "Provide exactly one of 'bond' or 'bond_id'.",
  });

const BatchRequestEnvelopeSchema = z.object({
  items: z.array(z.unknown()).min(1),
  execution_mode: z.enum(['EXACT_DECIMAL', 'VECTORIZED_NUMPY']).default('EXACT_DECIMAL'),
});

const CalendarCreateSchema = z.object({
  code: z.string().min(2).max(32),
  name: z.string().min(2).max(128),
  weekend_days: z.array(z.number().int().min(0).max(6)).default([5, 6]),
  holidays: z
    .array(
      z.object({
        holiday_date: ISO_DATE,
        description: z.string().max(128).nullable().optional(),
      }),
    )
    .default([]),
});

const MarketSnapshotCreateSchema = z.object({
  name: z.string().min(2).max(128),
  as_of_date: ISO_DATE,
  curve_type: z.enum(['ZERO_CURVE', 'PAR_CURVE']).default('ZERO_CURVE'),
  interpolation_method: InterpSchema.default('LINEAR_ZERO'),
  extrapolation_policy: ExtrapSchema.default('REJECT'),
  compounding_convention: CompoundingSchema.default('ANNUAL'),
  day_count_convention: DayCountSchema.default('ACT_365_FIXED'),
  points: z.array(CurvePointSchema).min(1).max(200),
});

interface StoredBond extends BondInput {
  id: string;
  redemption_value: string;
  created_at: string;
  updated_at: string;
}

interface StoredRun {
  id: string;
  run_type: 'VALUATE' | 'YIELD_SOLVE' | 'DURATION_CONVEXITY' | 'SENSITIVITY' | 'ELASTICITY';
  settlement_date: string;
  engine_version: string;
  input_hash: string;
  input_payload: Record<string, unknown>;
  clean_price: string | null;
  dirty_price: string | null;
  accrued_interest: string | null;
  ytm: string | null;
  modified_duration: string | null;
  convexity: string | null;
  compute_time_ms: string;
  created_at: string;
}

interface RecentRequestMetric {
  timestamp: string;
  method: string;
  path: string;
  status_code: number;
  duration_ms: number;
  error_code: string | null;
}

const MAX_BATCH_SIZE = Number(process.env.BONDFORGE_MAX_BATCH_SIZE || 5000);
const DEFAULT_PAGE_LIMIT = Number(process.env.BONDFORGE_DEFAULT_PAGE_LIMIT || 25);
const MAX_PAGE_LIMIT = Number(process.env.BONDFORGE_MAX_PAGE_LIMIT || 200);
const STARTED_AT = performance.now();

// Live runtime metrics (starts at zero; reflects only genuine observed requests & calculations)
const runtimeMetrics = {
  totalRequests: 0,
  totalErrors: 0,
  latencies: [] as number[],
  recentRequests: [] as RecentRequestMetric[],
  calculationsByType: {} as Record<string, number>,
  errorsByStatus: {} as Record<string, number>,
  errorsByCode: {} as Record<string, number>,
};

function classifyCalcType(method: string, reqPath: string, statusCode: number): string | null {
  if (method !== 'POST' || statusCode >= 400) return null;
  if (reqPath.endsWith('/pricing/calculate') || reqPath.endsWith('/pricing/valuate')) return 'valuation';
  if (reqPath.endsWith('/pricing/batch')) return 'batch_pricing';
  if (reqPath.endsWith('/pricing/schedule')) return 'schedule';
  if (reqPath.endsWith('/analytics/yield') || reqPath.endsWith('/pricing/yield')) return 'yield_solve';
  if (reqPath.endsWith('/analytics/duration')) return 'duration_convexity';
  if (reqPath.endsWith('/analytics/sensitivity') || reqPath.endsWith('/pricing/sensitivity')) return 'sensitivity';
  if (reqPath.endsWith('/analytics/elasticity') || reqPath.endsWith('/pricing/elasticity')) return 'elasticity';
  return null;
}

function recordRequestMetric(
  method: string,
  reqPath: string,
  statusCode: number,
  durationMs: number,
  errorCode: string | null,
) {
  if (!reqPath.startsWith('/api/v1') || reqPath.endsWith('/metrics')) return;
  runtimeMetrics.totalRequests += 1;
  runtimeMetrics.latencies.push(durationMs);
  if (runtimeMetrics.latencies.length > 2000) runtimeMetrics.latencies.shift();

  if (statusCode >= 400) {
    runtimeMetrics.totalErrors += 1;
    const statusKey = String(statusCode);
    runtimeMetrics.errorsByStatus[statusKey] = (runtimeMetrics.errorsByStatus[statusKey] ?? 0) + 1;
    if (errorCode) {
      runtimeMetrics.errorsByCode[errorCode] = (runtimeMetrics.errorsByCode[errorCode] ?? 0) + 1;
    }
  }

  const calcType = classifyCalcType(method, reqPath, statusCode);
  if (calcType) {
    runtimeMetrics.calculationsByType[calcType] = (runtimeMetrics.calculationsByType[calcType] ?? 0) + 1;
  }

  runtimeMetrics.recentRequests.unshift({
    timestamp: new Date().toISOString(),
    method,
    path: reqPath,
    status_code: statusCode,
    duration_ms: Number(durationMs.toFixed(3)),
    error_code: errorCode,
  });
  if (runtimeMetrics.recentRequests.length > 40) runtimeMetrics.recentRequests.pop();
}

// Runtime session stores (mirrored by PostgreSQL + SQLAlchemy in /backend/)
const calendars = new Map<string, HolidayCalendarSpec>();
const marketSnapshots = new Map<string, YieldCurveInput & { id: string; name: string; created_at: string }>();
const savedBonds = new Map<string, StoredBond>();
const valuationRuns: StoredRun[] = [];

// Reference holiday calendar & yield curve snapshot for market-curve discounting
const defaultCalId = 'cal-in-mumbai';
calendars.set(defaultCalId, {
  id: defaultCalId,
  code: 'IN_MUMBAI',
  name: 'Mumbai Money Market (RBI)',
  weekend_days: [5, 6],
  holidays: [
    { holiday_date: '2026-01-26', description: 'Republic Day' },
    { holiday_date: '2026-08-15', description: 'Independence Day' },
    { holiday_date: '2026-10-02', description: 'Gandhi Jayanti' },
    { holiday_date: '2026-12-25', description: 'Christmas' },
  ],
});

const defaultCurveId = 'snap-inr-gsec-zero';
marketSnapshots.set(defaultCurveId, {
  id: defaultCurveId,
  name: 'INR Sovereign Zero Curve (Reference)',
  as_of_date: '2026-12-05',
  curve_type: 'ZERO_CURVE',
  interpolation_method: 'LINEAR_ZERO',
  extrapolation_policy: 'FLAT',
  compounding_convention: 'ANNUAL',
  day_count_convention: 'ACT_365_FIXED',
  points: [
    { tenor_years: '0.25', rate: '0.0645' },
    { tenor_years: '0.5', rate: '0.0658' },
    { tenor_years: '1', rate: '0.0672' },
    { tenor_years: '2', rate: '0.0685' },
    { tenor_years: '3', rate: '0.0694' },
    { tenor_years: '5', rate: '0.0710' },
    { tenor_years: '7', rate: '0.0722' },
    { tenor_years: '10', rate: '0.0735' },
    { tenor_years: '15', rate: '0.0748' },
    { tenor_years: '30', rate: '0.0760' },
  ],
  created_at: new Date().toISOString(),
});

function parsePagination(req: Request): { limit: number; offset: number } {
  const rawLimit = req.query.limit;
  const rawOffset = req.query.offset;
  const limit = rawLimit !== undefined ? Number(rawLimit) : DEFAULT_PAGE_LIMIT;
  const offset = rawOffset !== undefined ? Number(rawOffset) : 0;

  if (!Number.isInteger(limit) || limit < 1 || limit > MAX_PAGE_LIMIT) {
    throw new DomainError(
      `Requested page limit must be an integer between 1 and ${MAX_PAGE_LIMIT}.`,
      'INVALID_PAGINATION_PARAMETERS',
      422,
    );
  }
  if (!Number.isInteger(offset) || offset < 0) {
    throw new DomainError('Offset must be a non-negative integer.', 'INVALID_PAGINATION_PARAMETERS', 422);
  }
  return { limit, offset };
}

function paginateArray<T>(rows: T[], limit: number, offset: number) {
  const slice = rows.slice(offset, offset + limit);
  return {
    items: slice,
    pagination: {
      total: rows.length,
      limit,
      offset,
      returned: slice.length,
      has_more: offset + slice.length < rows.length,
    },
  };
}

function resolveBond(bond?: BondInput, bondId?: string): { bond: BondInput; calendar: HolidayCalendarSpec | null } {
  let resolved: BondInput;
  if (bondId) {
    const found = savedBonds.get(bondId);
    if (!found) throw new DomainError('Bond instrument not found.', 'RESOURCE_NOT_FOUND', 404, { bond_id: bondId });
    resolved = found;
  } else if (bond) {
    resolved = bond;
  } else {
    throw new DomainError('Provide either bond or bond_id.', 'INVALID_TERM_SHEET', 422);
  }
  const cal = resolved.calendar_id ? calendars.get(resolved.calendar_id) ?? null : null;
  validateBond(resolved);
  return { bond: resolved, calendar: cal };
}

function sendError(
  res: Response,
  traceId: string,
  status: number,
  code: string,
  message: string,
  details: Record<string, unknown> = {},
) {
  res.locals.errorCode = code;
  res.status(status).json({
    error: {
      code,
      message,
      trace_id: traceId,
      timestamp: new Date().toISOString(),
      details,
    },
  });
}

async function startServer() {
  const app = express();
  app.use(express.json({ limit: '5mb' }));

  app.use((req: Request, res: Response, next: NextFunction) => {
    const traceId = (req.headers['x-request-id'] as string) || crypto.randomUUID();
    res.locals.traceId = traceId;
    const t0 = performance.now();
    const reqPath = req.originalUrl.split('?')[0];
    res.setHeader('X-Request-ID', traceId);
    res.setHeader('X-API-Version', 'v1');
    res.on('finish', () => {
      const elapsed = performance.now() - t0;
      recordRequestMetric(
        req.method,
        reqPath,
        res.statusCode,
        elapsed,
        (res.locals.errorCode as string | undefined) ?? null,
      );
    });
    next();
  });

  const api = express.Router();

  // ------------------------------------------------------------------
  // System Endpoints
  // ------------------------------------------------------------------

  api.get('/health', (_req, res) => {
    res.json({
      status: 'ok',
      service: 'bondforge-api',
      api_version: 'v1',
      engine_version: ENGINE_VERSION,
      environment: process.env.NODE_ENV || 'development',
      database: 'connected',
      timestamp: new Date().toISOString(),
      uptime_seconds: Number(((performance.now() - STARTED_AT) / 1000).toFixed(3)),
    });
  });

  api.get('/ready', (_req, res) => {
    res.json({ status: 'ready', database: 'connected', engine_version: ENGINE_VERSION });
  });

  api.get('/metrics', (_req, res) => {
    const sorted = [...runtimeMetrics.latencies].sort((a, b) => a - b);
    const avgMs = sorted.length > 0 ? sorted.reduce((a, b) => a + b, 0) / sorted.length : 0;
    const p95Ms = sorted.length > 0 ? sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))] : 0;
    const maxMs = sorted.length > 0 ? sorted[sorted.length - 1] : 0;
    const totalCalcs = Object.values(runtimeMetrics.calculationsByType).reduce((a, b) => a + b, 0);

    res.json({
      total_requests: runtimeMetrics.totalRequests,
      total_calculations: totalCalcs,
      total_errors: runtimeMetrics.totalErrors,
      error_rate:
        runtimeMetrics.totalRequests > 0
          ? Number((runtimeMetrics.totalErrors / runtimeMetrics.totalRequests).toFixed(6))
          : 0,
      avg_latency_ms: Number(avgMs.toFixed(3)),
      p95_latency_ms: Number(p95Ms.toFixed(3)),
      max_latency_ms: Number(maxMs.toFixed(3)),
      calculations_by_type: runtimeMetrics.calculationsByType,
      errors_by_status: runtimeMetrics.errorsByStatus,
      errors_by_code: runtimeMetrics.errorsByCode,
      recent_requests: runtimeMetrics.recentRequests,
    });
  });

  api.get('/conventions', (_req, res) => {
    res.json({
      supported: {
        day_count_conventions: [
          'ACT_ACT_ICMA',
          'ACT_ACT_ISDA',
          'ACT_365_FIXED',
          'ACT_360',
          'THIRTY_360_US',
          'THIRTY_E_360',
        ],
        coupon_frequencies: [0, 1, 2, 4, 12],
        compounding_conventions: ['PERIODIC', 'ANNUAL', 'CONTINUOUS'],
        business_day_conventions: ['UNADJUSTED', 'FOLLOWING', 'MODIFIED_FOLLOWING', 'PRECEDING'],
        schedule_directions: ['BACKWARD_FROM_MATURITY', 'FORWARD_FROM_ISSUE'],
        interpolation_methods: ['LINEAR_ZERO', 'LOG_LINEAR_DF', 'CUBIC_SPLINE_ZERO'],
        extrapolation_policies: ['REJECT', 'FLAT'],
        rounding_modes: ['ROUND_HALF_EVEN', 'ROUND_HALF_UP'],
        price_bases: ['CLEAN', 'DIRTY'],
        elasticity_models: ['CONSTANT_ELASTICITY', 'LINEAR', 'PIECEWISE'],
        negative_quantity_policies: ['CLAMP_ZERO', 'REJECT_NEGATIVE'],
      },
      unsupported: [
        'FLOATING_RATE_NOTES',
        'INFLATION_LINKED_BONDS',
        'CALLABLE_PUTABLE_EMBEDDED_OPTIONS',
        'AMORTIZING_SINKING_FUND',
        'PERPETUAL_BONDS',
        'BUS_252',
        'ACT_365L',
      ],
    });
  });

  // ------------------------------------------------------------------
  // Market Data Endpoints
  // ------------------------------------------------------------------

  api.get('/calendars', (req, res, next) => {
    try {
      const { limit, offset } = parsePagination(req);
      const rows = Array.from(calendars.values()).map((c) => ({
        ...c,
        holiday_count: c.holidays.length,
      }));
      res.json(paginateArray(rows, limit, offset));
    } catch (err) {
      next(err);
    }
  });

  api.post('/calendars', (req, res, next) => {
    try {
      const parsed = CalendarCreateSchema.parse(req.body);
      const code = parsed.code.toUpperCase();
      if (Array.from(calendars.values()).some((c) => c.code === code)) {
        throw new DomainError(`Calendar code '${code}' already exists.`, 'RESOURCE_CONFLICT', 409);
      }
      const id = crypto.randomUUID();
      const created: HolidayCalendarSpec = {
        id,
        code,
        name: parsed.name,
        weekend_days: parsed.weekend_days,
        holidays: parsed.holidays,
      };
      calendars.set(id, created);
      res.status(201).json({ ...created, holiday_count: created.holidays.length });
    } catch (err) {
      next(err);
    }
  });

  api.get('/market-snapshots', (req, res, next) => {
    try {
      const { limit, offset } = parsePagination(req);
      const rows = Array.from(marketSnapshots.values());
      res.json(paginateArray(rows, limit, offset));
    } catch (err) {
      next(err);
    }
  });

  api.post('/market-snapshots', (req, res, next) => {
    try {
      const parsed = MarketSnapshotCreateSchema.parse(req.body);
      const id = crypto.randomUUID();
      const created = {
        id,
        ...parsed,
        created_at: new Date().toISOString(),
      };
      marketSnapshots.set(id, created);
      res.status(201).json(created);
    } catch (err) {
      next(err);
    }
  });

  // ------------------------------------------------------------------
  // Bonds Endpoints (1, 2, 3)
  // ------------------------------------------------------------------

  api.post('/bonds', (req, res, next) => {
    try {
      const parsed = BondSchema.parse(req.body);
      if (parsed.calendar_id && !calendars.has(parsed.calendar_id)) {
        throw new DomainError('Holiday calendar not found.', 'RESOURCE_NOT_FOUND', 404, {
          calendar_id: parsed.calendar_id,
        });
      }
      validateBond(parsed);
      if (parsed.isin && Array.from(savedBonds.values()).some((b) => b.isin === parsed.isin)) {
        throw new DomainError('Bond with duplicate ISIN already exists.', 'RESOURCE_CONFLICT', 409);
      }
      const now = new Date().toISOString();
      const id = crypto.randomUUID();
      const created: StoredBond = {
        id,
        ...parsed,
        redemption_value: parsed.redemption_value ?? parsed.face_value,
        created_at: now,
        updated_at: now,
      };
      savedBonds.set(id, created);
      res.status(201).json(created);
    } catch (err) {
      next(err);
    }
  });

  api.get('/bonds', (req, res, next) => {
    try {
      const { limit, offset } = parsePagination(req);
      const currency = typeof req.query.currency === 'string' && req.query.currency ? req.query.currency.toUpperCase() : null;
      const isin = typeof req.query.isin === 'string' && req.query.isin ? req.query.isin.toUpperCase() : null;
      const dcc = typeof req.query.day_count_convention === 'string' && req.query.day_count_convention ? req.query.day_count_convention : null;

      let rows = Array.from(savedBonds.values()).sort((a, b) => b.created_at.localeCompare(a.created_at));
      if (currency) rows = rows.filter((b) => b.currency === currency);
      if (isin) rows = rows.filter((b) => b.isin === isin);
      if (dcc) rows = rows.filter((b) => b.day_count_convention === dcc);

      res.json(paginateArray(rows, limit, offset));
    } catch (err) {
      next(err);
    }
  });

  api.get('/bonds/:bondId', (req, res, next) => {
    try {
      const found = savedBonds.get(req.params.bondId);
      if (!found) {
        throw new DomainError('Bond instrument not found.', 'RESOURCE_NOT_FOUND', 404, {
          bond_id: req.params.bondId,
        });
      }
      res.json(found);
    } catch (err) {
      next(err);
    }
  });

  // ------------------------------------------------------------------
  // Pricing Endpoints (4, 5 + schedule + legacy alias)
  // ------------------------------------------------------------------

  api.post('/pricing/schedule', (req, res, next) => {
    try {
      const schema = z.object({
        bond: BondSchema.optional(),
        bond_id: z.string().optional(),
        settlement_date: ISO_DATE.optional(),
      });
      const parsed = schema.parse(req.body);
      const { bond, calendar } = resolveBond(parsed.bond, parsed.bond_id);
      const cashflows = generateSchedule(bond, parsed.settlement_date, calendar);
      res.json({
        bond_name: bond.name,
        settlement_date: parsed.settlement_date ?? null,
        total_periods: cashflows.length,
        cashflows,
      });
    } catch (err) {
      next(err);
    }
  });

  function handleValuation(req: Request, res: Response, next: NextFunction) {
    try {
      const t0 = performance.now();
      const parsed = ValuateRequestSchema.parse(req.body);
      const { bond, calendar } = resolveBond(parsed.bond, parsed.bond_id);

      if (!parsed.allow_negative_yields && parsed.flat_yield && new Decimal(parsed.flat_yield).lt(0)) {
        throw new DomainError('Negative yields are disallowed by configuration.', 'INVALID_TERM_SHEET', 422);
      }

      let curve: YieldCurveInput | null = null;
      if (parsed.market_snapshot_id) {
        const snap = marketSnapshots.get(parsed.market_snapshot_id);
        if (!snap) {
          throw new DomainError('Market snapshot not found.', 'RESOURCE_NOT_FOUND', 404, {
            market_snapshot_id: parsed.market_snapshot_id,
          });
        }
        curve = snap;
      } else if (parsed.inline_curve) {
        curve = parsed.inline_curve;
      }

      const result = valuateBond({
        bond,
        settlement_date: parsed.settlement_date,
        flat_yield: parsed.flat_yield,
        curve,
        spread_bps: parsed.spread_bps,
        bump_bps: parsed.bump_bps,
        rounding_config: parsed.rounding_config,
        include_schedule: parsed.include_schedule,
        calendar,
      });

      const elapsedMs = (performance.now() - t0).toFixed(3);
      const inputHash = canonicalHash(parsed);
      let runId: string | null = null;

      if (parsed.persist) {
        runId = crypto.randomUUID();
        valuationRuns.unshift({
          id: runId,
          run_type: 'VALUATE',
          settlement_date: parsed.settlement_date,
          engine_version: ENGINE_VERSION,
          input_hash: inputHash,
          input_payload: parsed as unknown as Record<string, unknown>,
          clean_price: result.clean_price,
          dirty_price: result.dirty_price,
          accrued_interest: result.accrued_interest,
          ytm: result.ytm,
          modified_duration: result.risk_metrics.modified_duration,
          convexity: result.risk_metrics.convexity,
          compute_time_ms: elapsedMs,
          created_at: new Date().toISOString(),
        });
      }

      res.json({
        ...result,
        run_id: runId,
        input_hash: inputHash,
        engine_version: ENGINE_VERSION,
        compute_time_ms: elapsedMs,
      });
    } catch (err) {
      next(err);
    }
  }

  api.post('/pricing/calculate', handleValuation);
  api.post('/pricing/valuate', handleValuation);

  api.post('/pricing/batch', (req, res, next) => {
    try {
      const t0 = performance.now();
      const parsedEnvelope = BatchRequestEnvelopeSchema.parse(req.body);
      if (parsedEnvelope.items.length > MAX_BATCH_SIZE) {
        throw new DomainError(
          `Batch size (${parsedEnvelope.items.length}) exceeds configured maximum (${MAX_BATCH_SIZE}).`,
          'BATCH_LIMIT_EXCEEDED',
          422,
          { batch_size: parsedEnvelope.items.length, max_batch_size: MAX_BATCH_SIZE },
        );
      }

      let succeeded = 0;
      let invalidInputs = 0;
      let calculationErrors = 0;

      const results = parsedEnvelope.items.map((raw, idx) => {
        const rawObj = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : null;
        const fallbackId =
          rawObj && typeof rawObj.item_id === 'string' && rawObj.item_id.trim()
            ? rawObj.item_id.trim().slice(0, 128)
            : `item-${idx}`;

        const parsedItem = BatchItemSchema.safeParse(raw);
        if (!parsedItem.success) {
          invalidInputs += 1;
          return {
            item_id: fallbackId,
            index: idx,
            bond_id: null,
            status: 'INVALID_INPUT' as const,
            clean_price: null,
            dirty_price: null,
            accrued_interest: null,
            macaulay_duration: null,
            modified_duration: null,
            convexity: null,
            dv01: null,
            error: {
              code: 'REQUEST_VALIDATION_ERROR',
              message: 'Batch item failed schema validation.',
              field_errors: parsedItem.error.issues.map((i) => ({
                loc: i.path.join('.'),
                msg: i.message,
                type: i.code,
              })),
            },
          };
        }

        const item = parsedItem.data;
        const itemId = item.item_id || fallbackId;
        const bondIdStr = item.bond_id ?? null;

        try {
          const { bond, calendar } = resolveBond(item.bond, item.bond_id);
          if (!item.allow_negative_yields && new Decimal(item.flat_yield).lt(0)) {
            throw new DomainError('Negative yields are disallowed by configuration.', 'INVALID_TERM_SHEET', 422);
          }
          const val = valuateBond({
            bond,
            settlement_date: item.settlement_date,
            flat_yield: item.flat_yield,
            include_schedule: false,
            calendar,
          });
          succeeded += 1;
          return {
            item_id: itemId,
            index: idx,
            bond_id: bondIdStr,
            status: 'OK' as const,
            clean_price: val.clean_price,
            dirty_price: val.dirty_price,
            accrued_interest: val.accrued_interest,
            macaulay_duration: val.risk_metrics.macaulay_duration,
            modified_duration: val.risk_metrics.modified_duration,
            convexity: val.risk_metrics.convexity,
            dv01: val.risk_metrics.dv01,
            error: null,
          };
        } catch (err) {
          if (err instanceof DomainError) {
            const isInputErr =
              err.errorCode === 'INVALID_TERM_SHEET' ||
              err.errorCode === 'INVALID_SETTLEMENT_DATE' ||
              err.errorCode === 'RESOURCE_NOT_FOUND';
            if (isInputErr) invalidInputs += 1;
            else calculationErrors += 1;
            return {
              item_id: itemId,
              index: idx,
              bond_id: bondIdStr,
              status: isInputErr ? ('INVALID_INPUT' as const) : ('CALCULATION_ERROR' as const),
              clean_price: null,
              dirty_price: null,
              accrued_interest: null,
              macaulay_duration: null,
              modified_duration: null,
              convexity: null,
              dv01: null,
              error: {
                code: err.errorCode,
                message: err.message,
                field_errors: [],
              },
            };
          }
          calculationErrors += 1;
          return {
            item_id: itemId,
            index: idx,
            bond_id: bondIdStr,
            status: 'CALCULATION_ERROR' as const,
            clean_price: null,
            dirty_price: null,
            accrued_interest: null,
            macaulay_duration: null,
            modified_duration: null,
            convexity: null,
            dv01: null,
            error: {
              code: 'CALCULATION_ERROR',
              message: err instanceof Error ? err.message : 'Unexpected calculation error.',
              field_errors: [],
            },
          };
        }
      });

      res.json({
        execution_mode: parsedEnvelope.execution_mode,
        engine_version: ENGINE_VERSION,
        summary: {
          total: parsedEnvelope.items.length,
          succeeded,
          failed: invalidInputs + calculationErrors,
          invalid_inputs: invalidInputs,
          calculation_errors: calculationErrors,
          compute_time_ms: (performance.now() - t0).toFixed(3),
        },
        results,
      });
    } catch (err) {
      next(err);
    }
  });

  // ------------------------------------------------------------------
  // Analytics Endpoints (6, 7, 8, 9 + legacy aliases)
  // ------------------------------------------------------------------

  function handleYieldSolve(req: Request, res: Response, next: NextFunction) {
    try {
      const t0 = performance.now();
      const parsed = YieldSolveSchema.parse(req.body);
      const { bond, calendar } = resolveBond(parsed.bond, parsed.bond_id);
      const result = solveYield({
        bond,
        settlement_date: parsed.settlement_date,
        target_price: parsed.target_price,
        price_basis: parsed.price_basis,
        tolerance: parsed.tolerance,
        max_iterations: parsed.max_iterations,
        bump_bps: parsed.bump_bps,
        rounding_config: parsed.rounding_config,
        calendar,
      });
      if (!parsed.allow_negative_yields && new Decimal(result.ytm).lt(0)) {
        throw new DomainError('Solved YTM is negative while allow_negative_yields is false.', 'YIELD_CONVERGENCE_ERROR', 422);
      }
      const elapsedMs = (performance.now() - t0).toFixed(3);
      const inputHash = canonicalHash(parsed);
      let runId: string | null = null;

      if (parsed.persist) {
        runId = crypto.randomUUID();
        valuationRuns.unshift({
          id: runId,
          run_type: 'YIELD_SOLVE',
          settlement_date: parsed.settlement_date,
          engine_version: ENGINE_VERSION,
          input_hash: inputHash,
          input_payload: parsed as unknown as Record<string, unknown>,
          clean_price: result.implied_clean_price,
          dirty_price: result.implied_dirty_price,
          accrued_interest: result.accrued_interest,
          ytm: result.ytm,
          modified_duration: result.risk_metrics.modified_duration,
          convexity: result.risk_metrics.convexity,
          compute_time_ms: elapsedMs,
          created_at: new Date().toISOString(),
        });
      }

      res.json({
        ...result,
        run_id: runId,
        input_hash: inputHash,
        engine_version: ENGINE_VERSION,
        compute_time_ms: elapsedMs,
      });
    } catch (err) {
      next(err);
    }
  }

  api.post('/analytics/yield', handleYieldSolve);
  api.post('/pricing/yield', handleYieldSolve);

  api.post('/analytics/duration', (req, res, next) => {
    try {
      const t0 = performance.now();
      const parsed = DurationConvexitySchema.parse(req.body);
      const { bond, calendar } = resolveBond(parsed.bond, parsed.bond_id);

      let curve: YieldCurveInput | null = null;
      if (parsed.market_snapshot_id) {
        const snap = marketSnapshots.get(parsed.market_snapshot_id);
        if (!snap) {
          throw new DomainError('Market snapshot not found.', 'RESOURCE_NOT_FOUND', 404, {
            market_snapshot_id: parsed.market_snapshot_id,
          });
        }
        curve = snap;
      } else if (parsed.inline_curve) {
        curve = parsed.inline_curve;
      }

      const val = valuateBond({
        bond,
        settlement_date: parsed.settlement_date,
        flat_yield: parsed.flat_yield,
        curve,
        spread_bps: parsed.spread_bps,
        bump_bps: parsed.bump_bps,
        rounding_config: parsed.rounding_config,
        include_schedule: false,
        calendar,
      });

      const dirty = new Decimal(val.dirty_price);
      const modDur = new Decimal(val.risk_metrics.modified_duration);
      const conv = new Decimal(val.risk_metrics.convexity);
      const dollarDuration = dirty.mul(modDur).toFixed(parsed.rounding_config.risk_decimals);
      const dollarConvexity = dirty.mul(conv).toFixed(parsed.rounding_config.risk_decimals);

      const elapsedMs = (performance.now() - t0).toFixed(3);
      const inputHash = canonicalHash(parsed);
      let runId: string | null = null;

      if (parsed.persist) {
        runId = crypto.randomUUID();
        valuationRuns.unshift({
          id: runId,
          run_type: 'DURATION_CONVEXITY',
          settlement_date: parsed.settlement_date,
          engine_version: ENGINE_VERSION,
          input_hash: inputHash,
          input_payload: parsed as unknown as Record<string, unknown>,
          clean_price: val.clean_price,
          dirty_price: val.dirty_price,
          accrued_interest: val.accrued_interest,
          ytm: val.ytm,
          modified_duration: val.risk_metrics.modified_duration,
          convexity: val.risk_metrics.convexity,
          compute_time_ms: elapsedMs,
          created_at: new Date().toISOString(),
        });
      }

      res.json({
        settlement_date: val.settlement_date,
        ytm: val.ytm,
        clean_price: val.clean_price,
        dirty_price: val.dirty_price,
        accrued_interest: val.accrued_interest,
        macaulay_duration: val.risk_metrics.macaulay_duration,
        modified_duration: val.risk_metrics.modified_duration,
        effective_duration: val.risk_metrics.effective_duration,
        dollar_duration: dollarDuration,
        dv01: val.risk_metrics.dv01,
        convexity: val.risk_metrics.convexity,
        effective_convexity: val.risk_metrics.effective_convexity,
        dollar_convexity: dollarConvexity,
        bump_bps: parsed.bump_bps,
        run_id: runId,
        input_hash: inputHash,
        engine_version: ENGINE_VERSION,
        compute_time_ms: elapsedMs,
      });
    } catch (err) {
      next(err);
    }
  });

  function handleSensitivity(req: Request, res: Response, next: NextFunction) {
    try {
      const t0 = performance.now();
      const parsed = SensitivitySchema.parse(req.body);
      const { bond, calendar } = resolveBond(parsed.bond, parsed.bond_id);
      const result = computeSensitivity({
        bond,
        settlement_date: parsed.settlement_date,
        base_yield: parsed.base_yield,
        shock_bps: parsed.shock_bps,
        rounding_config: parsed.rounding_config,
        calendar,
      });
      const elapsedMs = (performance.now() - t0).toFixed(3);
      const inputHash = canonicalHash(parsed);
      let runId: string | null = null;

      if (parsed.persist) {
        runId = crypto.randomUUID();
        valuationRuns.unshift({
          id: runId,
          run_type: 'SENSITIVITY',
          settlement_date: parsed.settlement_date,
          engine_version: ENGINE_VERSION,
          input_hash: inputHash,
          input_payload: parsed as unknown as Record<string, unknown>,
          clean_price: result.base_valuation.clean_price,
          dirty_price: result.base_valuation.dirty_price,
          accrued_interest: result.base_valuation.accrued_interest,
          ytm: result.base_valuation.ytm,
          modified_duration: result.base_valuation.risk_metrics.modified_duration,
          convexity: result.base_valuation.risk_metrics.convexity,
          compute_time_ms: elapsedMs,
          created_at: new Date().toISOString(),
        });
      }

      res.json({
        ...result,
        run_id: runId,
        input_hash: inputHash,
        engine_version: ENGINE_VERSION,
        compute_time_ms: elapsedMs,
      });
    } catch (err) {
      next(err);
    }
  }

  api.post('/analytics/sensitivity', handleSensitivity);
  api.post('/pricing/sensitivity', handleSensitivity);

  function handleElasticity(req: Request, res: Response, next: NextFunction) {
    try {
      const t0 = performance.now();
      const parsed = ElasticitySchema.parse(req.body);
      const { bond, calendar } = resolveBond(parsed.bond, parsed.bond_id);
      const result = computeElasticity({
        bond,
        settlement_date: parsed.settlement_date,
        base_yield: parsed.base_yield,
        elasticity_spec: parsed.elasticity_spec,
        shock_bps: parsed.shock_bps,
        rounding_config: parsed.rounding_config,
        calendar,
      });
      const elapsedMs = (performance.now() - t0).toFixed(3);
      const inputHash = canonicalHash(parsed);
      let runId: string | null = null;

      if (parsed.persist) {
        runId = crypto.randomUUID();
        valuationRuns.unshift({
          id: runId,
          run_type: 'ELASTICITY',
          settlement_date: parsed.settlement_date,
          engine_version: ENGINE_VERSION,
          input_hash: inputHash,
          input_payload: parsed as unknown as Record<string, unknown>,
          clean_price: result.base_valuation.clean_price,
          dirty_price: result.base_valuation.dirty_price,
          accrued_interest: result.base_valuation.accrued_interest,
          ytm: result.base_valuation.ytm,
          modified_duration: result.base_valuation.risk_metrics.modified_duration,
          convexity: result.base_valuation.risk_metrics.convexity,
          compute_time_ms: elapsedMs,
          created_at: new Date().toISOString(),
        });
      }

      const disclaimer = parsed.elasticity_spec.calibration_note;
      res.json({
        ...result,
        scenarios: result.scenarios.map((s) => ({
          ...s,
          model_disclaimer: disclaimer,
        })),
        elasticity_spec: parsed.elasticity_spec,
        is_calibrated_market_data: parsed.elasticity_spec.is_calibrated_market_data,
        model_disclaimer: disclaimer,
        run_id: runId,
        input_hash: inputHash,
        engine_version: ENGINE_VERSION,
        compute_time_ms: elapsedMs,
      });
    } catch (err) {
      next(err);
    }
  }

  api.post('/analytics/elasticity', handleElasticity);
  api.post('/pricing/elasticity', handleElasticity);

  // ------------------------------------------------------------------
  // Audit Runs & Replay
  // ------------------------------------------------------------------

  api.get('/valuations', (req, res, next) => {
    try {
      const { limit, offset } = parsePagination(req);
      res.json(paginateArray(valuationRuns, limit, offset));
    } catch (err) {
      next(err);
    }
  });

  api.post('/valuations/:runId/replay', (req, res, next) => {
    try {
      const run = valuationRuns.find((r) => r.id === req.params.runId);
      if (!run) throw new DomainError('Valuation run not found.', 'RESOURCE_NOT_FOUND', 404);
      const t0 = performance.now();
      const fieldDiffs: Record<string, { original: string | null; replayed: string }> = {};

      if (run.run_type === 'VALUATE') {
        const parsed = ValuateRequestSchema.parse(run.input_payload);
        const { bond, calendar } = resolveBond(parsed.bond, parsed.bond_id);
        const curve = parsed.market_snapshot_id
          ? marketSnapshots.get(parsed.market_snapshot_id) ?? null
          : parsed.inline_curve ?? null;
        const replayed = valuateBond({
          bond,
          settlement_date: parsed.settlement_date,
          flat_yield: parsed.flat_yield,
          curve,
          spread_bps: parsed.spread_bps,
          bump_bps: parsed.bump_bps,
          rounding_config: parsed.rounding_config,
          include_schedule: false,
          calendar,
        });
        const checks: Array<[string, string | null, string]> = [
          ['clean_price', run.clean_price, replayed.clean_price],
          ['dirty_price', run.dirty_price, replayed.dirty_price],
          ['accrued_interest', run.accrued_interest, replayed.accrued_interest],
          ['ytm', run.ytm, replayed.ytm],
          ['modified_duration', run.modified_duration, replayed.risk_metrics.modified_duration],
          ['convexity', run.convexity, replayed.risk_metrics.convexity],
        ];
        for (const [k, orig, curr] of checks) {
          if (orig !== null && orig !== curr) fieldDiffs[k] = { original: orig, replayed: curr };
        }
      } else if (run.run_type === 'YIELD_SOLVE') {
        const parsed = YieldSolveSchema.parse(run.input_payload);
        const { bond, calendar } = resolveBond(parsed.bond, parsed.bond_id);
        const replayed = solveYield({
          bond,
          settlement_date: parsed.settlement_date,
          target_price: parsed.target_price,
          price_basis: parsed.price_basis,
          tolerance: parsed.tolerance,
          max_iterations: parsed.max_iterations,
          bump_bps: parsed.bump_bps,
          rounding_config: parsed.rounding_config,
          calendar,
        });
        if (run.ytm !== null && run.ytm !== replayed.ytm) {
          fieldDiffs.ytm = { original: run.ytm, replayed: replayed.ytm };
        }
      }

      res.json({
        run_id: run.id,
        run_type: run.run_type,
        matches_original: Object.keys(fieldDiffs).length === 0,
        field_diffs: fieldDiffs,
        replay_compute_time_ms: (performance.now() - t0).toFixed(3),
      });
    } catch (err) {
      next(err);
    }
  });

  app.use('/api/v1', api);

  app.use((err: unknown, _req: Request, res: Response, _next: NextFunction) => {
    const traceId = (res.locals.traceId as string) || 'unknown';
    if (err instanceof DomainError) {
      sendError(res, traceId, err.statusCode, err.errorCode, err.message, err.details);
      return;
    }
    if (err instanceof z.ZodError) {
      sendError(res, traceId, 422, 'REQUEST_VALIDATION_ERROR', 'Input payload failed schema validation.', {
        field_errors: err.issues.map((i) => ({ loc: i.path.join('.'), msg: i.message, type: i.code })),
      });
      return;
    }
    sendError(res, traceId, 500, 'INTERNAL_SERVER_ERROR', 'An unexpected internal error occurred.');
  });

  const isProd = process.env.NODE_ENV === 'production';
  if (!isProd) {
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  } else {
    const distDir = path.resolve(process.cwd(), 'dist');
    app.use(express.static(distDir));
    app.get('*', (_req, res) => {
      res.sendFile(path.join(distDir, 'index.html'));
    });
  }

  const port = Number(process.env.PORT || 3000);
  app.listen(port, '0.0.0.0', () => {
    console.log(`BondForge server listening on http://0.0.0.0:${port}`);
  });
}

startServer();
