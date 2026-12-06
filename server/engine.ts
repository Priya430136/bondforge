import crypto from 'node:crypto';
import Decimal from 'decimal.js';

export const ENGINE_VERSION = '1.0.0';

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

export class DomainError extends Error {
  public readonly statusCode: number;
  public readonly errorCode: string;
  public readonly details: Record<string, unknown>;

  constructor(
    message: string,
    errorCode = 'BONDFORGE_ERROR',
    statusCode = 422,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.statusCode = statusCode;
    this.errorCode = errorCode;
    this.details = details;
  }
}

export interface HolidayCalendarSpec {
  id: string;
  code: string;
  name: string;
  weekend_days: number[]; // 0=Mon..6=Sun (ISO weekday)
  holidays: Array<{ holiday_date: string; description?: string | null }>;
}

export interface BondInput {
  name: string;
  isin?: string | null;
  currency: string;
  face_value: string;
  redemption_value?: string | null;
  coupon_rate: string;
  coupon_frequency: 0 | 1 | 2 | 4 | 12;
  issue_date: string;
  dated_date: string;
  maturity_date: string;
  first_coupon_date?: string | null;
  last_coupon_date?: string | null;
  day_count_convention: DayCountConvention;
  compounding_convention: CompoundingConvention;
  business_day_convention: BusinessDayConvention;
  schedule_direction: ScheduleDirection;
  adjusted_accrual: boolean;
  end_of_month: boolean;
  ex_dividend_days: number;
  calendar_id?: string | null;
}

export interface RoundingConfig {
  rounding_mode: RoundingMode;
  price_decimals: number;
  yield_decimals: number;
  risk_decimals: number;
}

export interface CurvePoint {
  tenor_years: string;
  rate: string;
}

export interface YieldCurveInput {
  id?: string;
  name?: string;
  as_of_date: string;
  curve_type?: 'ZERO_CURVE' | 'PAR_CURVE';
  interpolation_method: InterpolationMethod;
  extrapolation_policy: ExtrapolationPolicy;
  compounding_convention: CompoundingConvention;
  day_count_convention: DayCountConvention;
  points: CurvePoint[];
}

export interface CashFlowResult {
  sequence_no: number;
  accrual_start_date: string;
  accrual_end_date: string;
  payment_date: string;
  accrual_days: number;
  day_count_fraction: string;
  coupon_amount: string;
  principal_amount: string;
  total_cashflow: string;
  is_stub: boolean;
  is_ex_dividend_excluded: boolean;
  time_to_payment_years: string | null;
  discount_factor: string | null;
  present_value: string | null;
}

export interface RiskMetricsResult {
  macaulay_duration: string;
  modified_duration: string;
  effective_duration: string;
  convexity: string;
  effective_convexity: string;
  dv01: string;
  bump_bps: string;
}

export interface ValuationOutput {
  settlement_date: string;
  dirty_price: string;
  clean_price: string;
  accrued_interest: string;
  dirty_price_per_100: string;
  clean_price_per_100: string;
  accrued_interest_per_100: string;
  ytm: string;
  risk_metrics: RiskMetricsResult;
  cashflows: CashFlowResult[];
  assumptions: Record<string, string | number | boolean>;
}

export interface YieldSolveOutput {
  ytm: string;
  implied_clean_price: string;
  implied_dirty_price: string;
  accrued_interest: string;
  iterations: number;
  residual: string;
  method_used: string;
  risk_metrics: RiskMetricsResult;
}

export interface SensitivityScenarioOutput {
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

export interface PiecewiseRegimeInput {
  min_price: string;
  max_price?: string | null;
  elasticity: string;
}

export interface ElasticitySpecInput {
  model_type: ElasticityModelType;
  price_basis: PriceBasis;
  base_price: string;
  base_quantity: string;
  elasticity_coefficient?: string | null;
  piecewise_regimes?: PiecewiseRegimeInput[];
  negative_quantity_policy: NegativeQuantityPolicy;
}

export interface ElasticityScenarioOutput {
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
}

const MS_PER_DAY = 86_400_000;

function makeDecClass(roundingMode: RoundingMode = 'ROUND_HALF_EVEN') {
  return Decimal.clone({
    precision: 28,
    rounding: roundingMode === 'ROUND_HALF_UP' ? Decimal.ROUND_HALF_UP : Decimal.ROUND_HALF_EVEN,
  });
}

function parseIsoDate(iso: string): { y: number; m: number; d: number } {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!match) {
    throw new DomainError(`Invalid ISO date '${iso}'. Expected YYYY-MM-DD.`, 'INVALID_TERM_SHEET');
  }
  const y = Number(match[1]);
  const m = Number(match[2]);
  const d = Number(match[3]);
  const dt = new Date(Date.UTC(y, m - 1, d));
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() + 1 !== m || dt.getUTCDate() !== d) {
    throw new DomainError(`Calendar date '${iso}' does not exist.`, 'INVALID_TERM_SHEET');
  }
  return { y, m, d };
}

function formatIsoDate(y: number, m: number, d: number): string {
  return `${String(y).padStart(4, '0')}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
}

function dateToUtcMs(iso: string): number {
  const { y, m, d } = parseIsoDate(iso);
  return Date.UTC(y, m - 1, d);
}

function utcMsToIso(ms: number): string {
  const dt = new Date(ms);
  return formatIsoDate(dt.getUTCFullYear(), dt.getUTCMonth() + 1, dt.getUTCDate());
}

function daysBetween(startIso: string, endIso: string): number {
  return Math.round((dateToUtcMs(endIso) - dateToUtcMs(startIso)) / MS_PER_DAY);
}

function addDays(iso: string, delta: number): string {
  return utcMsToIso(dateToUtcMs(iso) + delta * MS_PER_DAY);
}

function isLeapYear(year: number): boolean {
  return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
}

function daysInMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

function isMonthEnd(iso: string): boolean {
  const { y, m, d } = parseIsoDate(iso);
  return d === daysInMonth(y, m);
}

function isLastDayOfFeb(iso: string): boolean {
  const { y, m, d } = parseIsoDate(iso);
  return m === 2 && d === daysInMonth(y, 2);
}

function addMonths(iso: string, months: number, endOfMonth = false): string {
  const { y, m, d } = parseIsoDate(iso);
  const total = y * 12 + (m - 1) + months;
  const targetYear = Math.floor(total / 12);
  const targetMonth = ((total % 12) + 12) % 12 + 1;
  const lastDay = daysInMonth(targetYear, targetMonth);
  const targetDay = endOfMonth && isMonthEnd(iso) ? lastDay : Math.min(d, lastDay);
  return formatIsoDate(targetYear, targetMonth, targetDay);
}

function isoWeekday(iso: string): number {
  // JS getUTCDay: 0=Sun..6=Sat -> ISO: 0=Mon..6=Sun
  const jsDay = new Date(dateToUtcMs(iso)).getUTCDay();
  return (jsDay + 6) % 7;
}

function isBusinessDay(iso: string, cal?: HolidayCalendarSpec | null): boolean {
  const weekends = new Set(cal?.weekend_days ?? [5, 6]);
  if (weekends.has(isoWeekday(iso))) return false;
  if (cal) {
    return !cal.holidays.some((h) => h.holiday_date === iso);
  }
  return true;
}

function adjustBusinessDay(
  iso: string,
  convention: BusinessDayConvention,
  cal?: HolidayCalendarSpec | null,
): string {
  if (convention === 'UNADJUSTED' || isBusinessDay(iso, cal)) return iso;
  if (convention === 'FOLLOWING') {
    let cur = iso;
    while (!isBusinessDay(cur, cal)) cur = addDays(cur, 1);
    return cur;
  }
  if (convention === 'PRECEDING') {
    let cur = iso;
    while (!isBusinessDay(cur, cal)) cur = addDays(cur, -1);
    return cur;
  }
  if (convention === 'MODIFIED_FOLLOWING') {
    const origMonth = parseIsoDate(iso).m;
    let cur = iso;
    while (!isBusinessDay(cur, cal)) cur = addDays(cur, 1);
    if (parseIsoDate(cur).m !== origMonth) {
      cur = iso;
      while (!isBusinessDay(cur, cal)) cur = addDays(cur, -1);
    }
    return cur;
  }
  throw new DomainError(`Unsupported business-day convention '${convention}'.`, 'UNSUPPORTED_CONVENTION');
}

function shiftBusinessDays(iso: string, offset: number, cal?: HolidayCalendarSpec | null): string {
  if (offset === 0) return iso;
  const step = offset > 0 ? 1 : -1;
  let rem = Math.abs(offset);
  let cur = iso;
  while (rem > 0) {
    cur = addDays(cur, step);
    if (isBusinessDay(cur, cal)) rem -= 1;
  }
  return cur;
}

function yearFraction(
  Dec: typeof Decimal,
  startIso: string,
  endIso: string,
  convention: DayCountConvention,
  frequency: number,
  refStart?: string,
  refEnd?: string,
): { days: number; dcf: Decimal } {
  const actualDays = daysBetween(startIso, endIso);
  if (actualDays < 0) {
    throw new DomainError('End date cannot precede start date in day-count calculation.', 'INVALID_TERM_SHEET', 422, {
      start_date: startIso,
      end_date: endIso,
    });
  }
  if (actualDays === 0) return { days: 0, dcf: new Dec(0) };

  if (convention === 'ACT_365_FIXED') {
    return { days: actualDays, dcf: new Dec(actualDays).div(365) };
  }
  if (convention === 'ACT_360') {
    return { days: actualDays, dcf: new Dec(actualDays).div(360) };
  }
  if (convention === 'ACT_ACT_ISDA') {
    const s = parseIsoDate(startIso);
    const e = parseIsoDate(endIso);
    if (s.y === e.y) {
      return { days: actualDays, dcf: new Dec(actualDays).div(isLeapYear(s.y) ? 366 : 365) };
    }
    let total = new Dec(0);
    const firstYearEnd = formatIsoDate(s.y + 1, 1, 1);
    total = total.plus(new Dec(daysBetween(startIso, firstYearEnd)).div(isLeapYear(s.y) ? 366 : 365));
    for (let yr = s.y + 1; yr < e.y; yr += 1) {
      total = total.plus(1);
    }
    const lastYearStart = formatIsoDate(e.y, 1, 1);
    total = total.plus(new Dec(daysBetween(lastYearStart, endIso)).div(isLeapYear(e.y) ? 366 : 365));
    return { days: actualDays, dcf: total };
  }
  if (convention === 'ACT_ACT_ICMA') {
    const freq = frequency > 0 ? frequency : 1;
    const rStart = refStart ?? startIso;
    const rEnd = refEnd ?? endIso;
    const refDays = daysBetween(rStart, rEnd);
    if (refDays <= 0) {
      throw new DomainError('ACT/ACT (ICMA) requires a positive reference coupon period.', 'INVALID_TERM_SHEET');
    }
    return { days: actualDays, dcf: new Dec(actualDays).div(new Dec(freq).mul(refDays)) };
  }
  if (convention === 'THIRTY_360_US') {
    const s = parseIsoDate(startIso);
    const e = parseIsoDate(endIso);
    let d1 = s.d;
    let d2 = e.d;
    if (isLastDayOfFeb(startIso) && isLastDayOfFeb(endIso)) d2 = 30;
    if (isLastDayOfFeb(startIso)) d1 = 30;
    if (d2 === 31 && d1 >= 30) d2 = 30;
    if (d1 === 31) d1 = 30;
    const days30 = 360 * (e.y - s.y) + 30 * (e.m - s.m) + (d2 - d1);
    return { days: days30, dcf: new Dec(days30).div(360) };
  }
  if (convention === 'THIRTY_E_360') {
    const s = parseIsoDate(startIso);
    const e = parseIsoDate(endIso);
    const d1 = Math.min(s.d, 30);
    const d2 = Math.min(e.d, 30);
    const days30 = 360 * (e.y - s.y) + 30 * (e.m - s.m) + (d2 - d1);
    return { days: days30, dcf: new Dec(days30).div(360) };
  }
  throw new DomainError(`Day-count convention '${convention}' is not supported.`, 'UNSUPPORTED_CONVENTION');
}

function effectiveFrequency(freq: number, compounding: CompoundingConvention): number {
  if (compounding === 'ANNUAL') return 1;
  if (compounding === 'PERIODIC') return freq > 0 ? freq : 1;
  return 0;
}

function discountFactorAndDerivatives(
  Dec: typeof Decimal,
  y: Decimal,
  t: Decimal,
  compounding: CompoundingConvention,
  frequency: number,
): { df: Decimal; d1: Decimal; d2: Decimal } {
  if (t.lt(0)) throw new DomainError('Time to cash flow cannot be negative.', 'INVALID_TERM_SHEET');
  if (t.eq(0)) return { df: new Dec(1), d1: new Dec(0), d2: new Dec(0) };

  if (compounding === 'CONTINUOUS') {
    const df = y.neg().mul(t).exp();
    return { df, d1: t.neg().mul(df), d2: t.mul(t).mul(df) };
  }
  const m = new Dec(effectiveFrequency(frequency, compounding));
  const base = new Dec(1).plus(y.div(m));
  if (base.lte(0)) {
    throw new DomainError('Yield rate produces a non-positive compounding base (1 + y/m <= 0).', 'INVALID_TERM_SHEET', 422, {
      yield_rate: y.toFixed(),
    });
  }
  const expVal = m.mul(t);
  const df = expVal.neg().mul(base.ln()).exp();
  const invBase = new Dec(1).div(base);
  const d1 = t.neg().mul(df).mul(invBase);
  const d2 = t.mul(t.plus(new Dec(1).div(m))).mul(df).mul(invBase).mul(invBase);
  return { df, d1, d2 };
}

export function validateBond(bond: BondInput, settlementDate?: string): void {
  const Dec = makeDecClass();
  const face = new Dec(bond.face_value);
  const redemp = new Dec(bond.redemption_value ?? bond.face_value);
  const coupon = new Dec(bond.coupon_rate);

  if (!face.isFinite() || face.lte(0)) {
    throw new DomainError('Face value must be strictly positive.', 'INVALID_TERM_SHEET');
  }
  if (!redemp.isFinite() || redemp.lte(0)) {
    throw new DomainError('Redemption value must be strictly positive.', 'INVALID_TERM_SHEET');
  }
  if (!coupon.isFinite() || coupon.lt(0)) {
    throw new DomainError('Coupon rate cannot be negative.', 'INVALID_TERM_SHEET');
  }
  if (bond.coupon_frequency === 0 && !coupon.eq(0)) {
    throw new DomainError('Zero-coupon bond must have coupon_rate equal to 0.', 'INVALID_TERM_SHEET');
  }
  if (daysBetween(bond.dated_date, bond.maturity_date) <= 0) {
    throw new DomainError('Maturity date must be strictly after dated date.', 'INVALID_TERM_SHEET');
  }
  if (daysBetween(bond.issue_date, bond.dated_date) < 0) {
    throw new DomainError('Dated date cannot precede issue date.', 'INVALID_TERM_SHEET');
  }
  if (bond.first_coupon_date) {
    if (
      daysBetween(bond.dated_date, bond.first_coupon_date) <= 0 ||
      daysBetween(bond.first_coupon_date, bond.maturity_date) < 0
    ) {
      throw new DomainError('First coupon date must fall between dated_date and maturity_date.', 'INVALID_TERM_SHEET');
    }
  }
  if (bond.last_coupon_date) {
    if (
      daysBetween(bond.dated_date, bond.last_coupon_date) <= 0 ||
      daysBetween(bond.last_coupon_date, bond.maturity_date) <= 0
    ) {
      throw new DomainError(
        'Last coupon date must fall strictly between dated_date and maturity_date.',
        'INVALID_TERM_SHEET',
      );
    }
  }
  if (bond.first_coupon_date && bond.last_coupon_date && daysBetween(bond.first_coupon_date, bond.last_coupon_date) < 0) {
    throw new DomainError('First coupon date cannot be after last coupon date.', 'INVALID_TERM_SHEET');
  }
  if (bond.ex_dividend_days < 0) {
    throw new DomainError('Ex-dividend days cannot be negative.', 'INVALID_TERM_SHEET');
  }
  if (settlementDate) {
    if (daysBetween(bond.issue_date, settlementDate) < 0) {
      throw new DomainError('Settlement date cannot precede bond issue date.', 'INVALID_SETTLEMENT_DATE', 422, {
        settlement_date: settlementDate,
        issue_date: bond.issue_date,
      });
    }
    if (daysBetween(settlementDate, bond.maturity_date) <= 0) {
      throw new DomainError('Settlement date must be strictly before bond maturity date.', 'INVALID_SETTLEMENT_DATE', 422, {
        settlement_date: settlementDate,
        maturity_date: bond.maturity_date,
      });
    }
  }
}

interface RawCashFlow {
  sequence_no: number;
  accrual_start_date: string;
  accrual_end_date: string;
  payment_date: string;
  accrual_days: number;
  day_count_fraction: Decimal;
  coupon_amount: Decimal;
  principal_amount: Decimal;
  total_cashflow: Decimal;
  is_stub: boolean;
  is_ex_dividend_excluded: boolean;
  time_to_payment_years?: Decimal;
  discount_factor?: Decimal;
  present_value?: Decimal;
}

function generateRawSchedule(
  Dec: typeof Decimal,
  bond: BondInput,
  settlementDate?: string,
  cal?: HolidayCalendarSpec | null,
): RawCashFlow[] {
  validateBond(bond, settlementDate);
  const face = new Dec(bond.face_value);
  const redemp = new Dec(bond.redemption_value ?? bond.face_value);
  const couponRate = new Dec(bond.coupon_rate);

  const rawPeriods: Array<{ start: string; end: string; isStub: boolean }> = [];
  if (bond.coupon_frequency === 0) {
    rawPeriods.push({ start: bond.dated_date, end: bond.maturity_date, isStub: false });
  } else {
    const monthsStep = 12 / bond.coupon_frequency;
    const fullDates: string[] = [bond.dated_date];

    if (bond.schedule_direction === 'BACKWARD_FROM_MATURITY') {
      const anchorEnd = bond.last_coupon_date || bond.maturity_date;
      const anchorStart = bond.first_coupon_date || bond.dated_date;
      const boundary: string[] = [anchorEnd];
      let stepIdx = 1;
      while (true) {
        const cand = addMonths(anchorEnd, -monthsStep * stepIdx, bond.end_of_month);
        if (daysBetween(anchorStart, cand) <= 0) break;
        boundary.push(cand);
        stepIdx += 1;
      }
      boundary.reverse();
      if (bond.first_coupon_date && bond.first_coupon_date !== bond.dated_date) {
        fullDates.push(bond.first_coupon_date);
      }
      for (const dt of boundary) {
        if (daysBetween(fullDates[fullDates.length - 1], dt) > 0) fullDates.push(dt);
      }
      if (daysBetween(fullDates[fullDates.length - 1], bond.maturity_date) > 0) {
        fullDates.push(bond.maturity_date);
      }
    } else {
      const anchorStart = bond.first_coupon_date || bond.dated_date;
      const anchorEnd = bond.last_coupon_date || bond.maturity_date;
      if (bond.first_coupon_date && bond.first_coupon_date !== bond.dated_date) {
        fullDates.push(bond.first_coupon_date);
      }
      let stepIdx = 1;
      while (true) {
        const cand = addMonths(anchorStart, monthsStep * stepIdx, bond.end_of_month);
        if (daysBetween(cand, anchorEnd) <= 0) break;
        if (daysBetween(fullDates[fullDates.length - 1], cand) > 0) fullDates.push(cand);
        stepIdx += 1;
      }
      if (daysBetween(fullDates[fullDates.length - 1], anchorEnd) > 0) fullDates.push(anchorEnd);
      if (daysBetween(fullDates[fullDates.length - 1], bond.maturity_date) > 0) fullDates.push(bond.maturity_date);
    }

    for (let i = 0; i < fullDates.length - 1; i += 1) {
      const pStart = fullDates[i];
      const pEnd = fullDates[i + 1];
      const expectedEnd = addMonths(pStart, monthsStep, bond.end_of_month);
      const isStub = Math.abs(daysBetween(expectedEnd, pEnd)) > 3;
      rawPeriods.push({ start: pStart, end: pEnd, isStub });
    }
  }

  return rawPeriods.map((p, idx) => {
    const paymentDate = adjustBusinessDay(p.end, bond.business_day_convention, cal);
    const accrualStart = bond.adjusted_accrual
      ? adjustBusinessDay(p.start, bond.business_day_convention, cal)
      : p.start;
    const accrualEnd = bond.adjusted_accrual ? paymentDate : p.end;

    let accrualDays = 0;
    let dcf = new Dec(0);
    let couponAmt = new Dec(0);

    if (bond.coupon_frequency === 0) {
      const res = yearFraction(Dec, accrualStart, accrualEnd, bond.day_count_convention, 1);
      accrualDays = res.days;
      dcf = res.dcf;
    } else {
      let refStart = accrualStart;
      let refEnd = accrualEnd;
      if (p.isStub && bond.day_count_convention === 'ACT_ACT_ICMA') {
        const monthsStep = 12 / bond.coupon_frequency;
        if (idx === 0) {
          refStart = addMonths(accrualEnd, -monthsStep, bond.end_of_month);
        } else {
          refEnd = addMonths(accrualStart, monthsStep, bond.end_of_month);
        }
      }
      const res = yearFraction(
        Dec,
        accrualStart,
        accrualEnd,
        bond.day_count_convention,
        bond.coupon_frequency,
        refStart,
        refEnd,
      );
      accrualDays = res.days;
      dcf = res.dcf;
      couponAmt = face.mul(couponRate).mul(dcf);
    }

    const principalAmt = idx === rawPeriods.length - 1 ? redemp : new Dec(0);
    let isExDiv = false;
    if (settlementDate && bond.ex_dividend_days > 0 && daysBetween(settlementDate, paymentDate) > 0) {
      const exDivDate = shiftBusinessDays(paymentDate, -bond.ex_dividend_days, cal);
      if (daysBetween(exDivDate, settlementDate) >= 0) {
        isExDiv = true;
      }
    }

    return {
      sequence_no: idx + 1,
      accrual_start_date: accrualStart,
      accrual_end_date: accrualEnd,
      payment_date: paymentDate,
      accrual_days: accrualDays,
      day_count_fraction: dcf,
      coupon_amount: couponAmt,
      principal_amount: principalAmt,
      total_cashflow: couponAmt.plus(principalAmt),
      is_stub: p.isStub,
      is_ex_dividend_excluded: isExDiv,
    };
  });
}

function computeAccruedInterestRaw(
  Dec: typeof Decimal,
  bond: BondInput,
  settlementDate: string,
  schedule: RawCashFlow[],
): Decimal {
  const face = new Dec(bond.face_value);
  const couponRate = new Dec(bond.coupon_rate);
  if (bond.coupon_frequency === 0 || couponRate.eq(0)) return new Dec(0);
  if (daysBetween(bond.dated_date, settlementDate) <= 0) return new Dec(0);

  const active = schedule.find(
    (cf) => daysBetween(cf.accrual_start_date, settlementDate) >= 0 && daysBetween(settlementDate, cf.accrual_end_date) > 0,
  );
  if (!active || settlementDate === active.accrual_start_date) return new Dec(0);

  if (active.is_ex_dividend_excluded) {
    const { dcf } = yearFraction(
      Dec,
      settlementDate,
      active.accrual_end_date,
      bond.day_count_convention,
      bond.coupon_frequency,
      active.accrual_start_date,
      active.accrual_end_date,
    );
    return face.mul(couponRate).mul(dcf).neg();
  }

  const { dcf } = yearFraction(
    Dec,
    active.accrual_start_date,
    settlementDate,
    bond.day_count_convention,
    bond.coupon_frequency,
    active.accrual_start_date,
    active.accrual_end_date,
  );
  return face.mul(couponRate).mul(dcf);
}

function computeCashFlowTimes(
  Dec: typeof Decimal,
  bond: BondInput,
  settlementDate: string,
  schedule: RawCashFlow[],
): Array<{ cf: RawCashFlow; tYears: Decimal }> {
  const remaining: Array<{ cf: RawCashFlow; tYears: Decimal }> = [];
  if (bond.day_count_convention === 'ACT_ACT_ICMA' && bond.coupon_frequency !== 0) {
    let cum = new Dec(0);
    let started = false;
    for (const cf of schedule) {
      if (daysBetween(settlementDate, cf.payment_date) <= 0) continue;
      if (!started) {
        started = true;
        if (daysBetween(cf.accrual_start_date, settlementDate) >= 0 && daysBetween(settlementDate, cf.accrual_end_date) > 0) {
          cum = yearFraction(
            Dec,
            settlementDate,
            cf.accrual_end_date,
            'ACT_ACT_ICMA',
            bond.coupon_frequency,
            cf.accrual_start_date,
            cf.accrual_end_date,
          ).dcf;
        } else {
          cum = yearFraction(Dec, settlementDate, cf.payment_date, 'ACT_ACT_ISDA', 1).dcf;
        }
      } else {
        cum = cum.plus(cf.day_count_fraction);
      }
      if (!cf.is_ex_dividend_excluded) {
        remaining.push({ cf, tYears: cum });
      }
    }
    return remaining;
  }

  for (const cf of schedule) {
    if (daysBetween(settlementDate, cf.payment_date) <= 0 || cf.is_ex_dividend_excluded) continue;
    const { dcf } = yearFraction(
      Dec,
      settlementDate,
      cf.payment_date,
      bond.day_count_convention,
      bond.coupon_frequency === 0 ? 1 : bond.coupon_frequency,
    );
    remaining.push({ cf, tYears: dcf });
  }
  return remaining;
}

function naturalCubicSplineEval(Dec: typeof Decimal, xs: Decimal[], ys: Decimal[], x: Decimal): Decimal {
  const n = xs.length;
  if (n < 3) {
    for (let i = 0; i < n - 1; i += 1) {
      if (x.gte(xs[i]) && x.lte(xs[i + 1])) {
        const w = x.minus(xs[i]).div(xs[i + 1].minus(xs[i]));
        return ys[i].plus(w.mul(ys[i + 1].minus(ys[i])));
      }
    }
    return ys[n - 1];
  }
  const h: Decimal[] = [];
  for (let i = 0; i < n - 1; i += 1) h.push(xs[i + 1].minus(xs[i]));
  const alpha: Decimal[] = Array.from({ length: n }, () => new Dec(0));
  for (let i = 1; i < n - 1; i += 1) {
    alpha[i] = new Dec(3).div(h[i]).mul(ys[i + 1].minus(ys[i])).minus(new Dec(3).div(h[i - 1]).mul(ys[i].minus(ys[i - 1])));
  }
  const l: Decimal[] = Array.from({ length: n }, () => new Dec(1));
  const mu: Decimal[] = Array.from({ length: n }, () => new Dec(0));
  const z: Decimal[] = Array.from({ length: n }, () => new Dec(0));
  for (let i = 1; i < n - 1; i += 1) {
    l[i] = new Dec(2).mul(xs[i + 1].minus(xs[i - 1])).minus(h[i - 1].mul(mu[i - 1]));
    mu[i] = h[i].div(l[i]);
    z[i] = alpha[i].minus(h[i - 1].mul(z[i - 1])).div(l[i]);
  }
  const c: Decimal[] = Array.from({ length: n }, () => new Dec(0));
  const b: Decimal[] = Array.from({ length: n - 1 }, () => new Dec(0));
  const d: Decimal[] = Array.from({ length: n - 1 }, () => new Dec(0));
  for (let j = n - 2; j >= 0; j -= 1) {
    c[j] = z[j].minus(mu[j].mul(c[j + 1]));
    b[j] = ys[j + 1].minus(ys[j]).div(h[j]).minus(h[j].mul(c[j + 1].plus(c[j].mul(2))).div(3));
    d[j] = c[j + 1].minus(c[j]).div(h[j].mul(3));
  }
  let seg = 0;
  for (let i = 0; i < n - 1; i += 1) {
    if (x.gte(xs[i]) && x.lte(xs[i + 1])) {
      seg = i;
      break;
    }
  }
  const dx = x.minus(xs[seg]);
  return ys[seg].plus(b[seg].mul(dx)).plus(c[seg].mul(dx).mul(dx)).plus(d[seg].mul(dx).mul(dx).mul(dx));
}

function interpolateZeroRate(Dec: typeof Decimal, curve: YieldCurveInput, tenor: Decimal): Decimal {
  const pts = [...curve.points]
    .map((p) => ({ t: new Dec(p.tenor_years), r: new Dec(p.rate) }))
    .sort((a, b) => a.t.comparedTo(b.t));

  if (pts.length === 0) throw new DomainError('Yield curve must have at least one tenor point.', 'INVALID_TERM_SHEET');
  for (let i = 0; i < pts.length; i += 1) {
    if (pts[i].t.lte(0)) throw new DomainError('Curve tenor_years must be strictly positive.', 'INVALID_TERM_SHEET');
    if (i > 0 && pts[i].t.eq(pts[i - 1].t)) {
      throw new DomainError('Yield curve contains duplicate tenors.', 'INVALID_TERM_SHEET');
    }
  }
  if (tenor.lte(0)) return pts[0].r;

  const minT = pts[0].t;
  const maxT = pts[pts.length - 1].t;
  if (tenor.lt(minT)) {
    if (curve.extrapolation_policy === 'FLAT') return pts[0].r;
    throw new DomainError(
      `Cash-flow tenor (${tenor.toFixed(4)}y) is shorter than minimum curve knot (${minT.toFixed(4)}y) and extrapolation is REJECT.`,
      'CURVE_EXTRAPOLATION_ERROR',
      422,
      { tenor_years: tenor.toFixed(6), min_curve_tenor: minT.toFixed(6) },
    );
  }
  if (tenor.gt(maxT)) {
    if (curve.extrapolation_policy === 'FLAT') return pts[pts.length - 1].r;
    throw new DomainError(
      `Cash-flow tenor (${tenor.toFixed(4)}y) exceeds maximum curve knot (${maxT.toFixed(4)}y) and extrapolation is REJECT.`,
      'CURVE_EXTRAPOLATION_ERROR',
      422,
      { tenor_years: tenor.toFixed(6), max_curve_tenor: maxT.toFixed(6) },
    );
  }

  for (const pt of pts) {
    if (pt.t.eq(tenor)) return pt.r;
  }

  if (curve.interpolation_method === 'LINEAR_ZERO') {
    for (let i = 0; i < pts.length - 1; i += 1) {
      if (tenor.gte(pts[i].t) && tenor.lte(pts[i + 1].t)) {
        const w = tenor.minus(pts[i].t).div(pts[i + 1].t.minus(pts[i].t));
        return pts[i].r.plus(w.mul(pts[i + 1].r.minus(pts[i].r)));
      }
    }
  }
  if (curve.interpolation_method === 'LOG_LINEAR_DF') {
    for (let i = 0; i < pts.length - 1; i += 1) {
      if (tenor.gte(pts[i].t) && tenor.lte(pts[i + 1].t)) {
        const df1 = discountFactorAndDerivatives(Dec, pts[i].r, pts[i].t, curve.compounding_convention, 1).df;
        const df2 = discountFactorAndDerivatives(Dec, pts[i + 1].r, pts[i + 1].t, curve.compounding_convention, 1).df;
        const w = tenor.minus(pts[i].t).div(pts[i + 1].t.minus(pts[i].t));
        const lnDf = df1.ln().plus(w.mul(df2.ln().minus(df1.ln())));
        if (curve.compounding_convention === 'CONTINUOUS') return lnDf.neg().div(tenor);
        return lnDf.neg().div(tenor).exp().minus(1);
      }
    }
  }
  if (curve.interpolation_method === 'CUBIC_SPLINE_ZERO') {
    return naturalCubicSplineEval(
      Dec,
      pts.map((p) => p.t),
      pts.map((p) => p.r),
      tenor,
    );
  }
  throw new DomainError(`Unsupported interpolation method '${curve.interpolation_method}'.`, 'UNSUPPORTED_CONVENTION');
}

function priceFromFlatYieldRaw(
  Dec: typeof Decimal,
  bond: BondInput,
  settlementDate: string,
  y: Decimal,
  schedule: RawCashFlow[],
) {
  const cfTimes = computeCashFlowTimes(Dec, bond, settlementDate, schedule);
  if (cfTimes.length === 0) throw new DomainError('No future cash flows remain after settlement date.', 'INVALID_TERM_SHEET');

  let dirty = new Dec(0);
  let d1Total = new Dec(0);
  let d2Total = new Dec(0);
  const valued: RawCashFlow[] = [];

  for (const { cf, tYears } of cfTimes) {
    const { df, d1, d2 } = discountFactorAndDerivatives(Dec, y, tYears, bond.compounding_convention, bond.coupon_frequency);
    const pv = cf.total_cashflow.mul(df);
    dirty = dirty.plus(pv);
    d1Total = d1Total.plus(cf.total_cashflow.mul(d1));
    d2Total = d2Total.plus(cf.total_cashflow.mul(d2));
    valued.push({ ...cf, time_to_payment_years: tYears, discount_factor: df, present_value: pv });
  }
  return { dirty, d1Total, d2Total, valued };
}

function priceFromCurveRaw(
  Dec: typeof Decimal,
  bond: BondInput,
  settlementDate: string,
  curve: YieldCurveInput,
  spreadBps: Decimal,
  schedule: RawCashFlow[],
) {
  const cfTimes = computeCashFlowTimes(Dec, bond, settlementDate, schedule);
  if (cfTimes.length === 0) throw new DomainError('No future cash flows remain after settlement date.', 'INVALID_TERM_SHEET');

  const spread = spreadBps.div(10000);
  let dirty = new Dec(0);
  const valued: RawCashFlow[] = [];

  for (const { cf, tYears } of cfTimes) {
    const zeroRate = interpolateZeroRate(Dec, curve, tYears).plus(spread);
    const { df } = discountFactorAndDerivatives(Dec, zeroRate, tYears, curve.compounding_convention, 1);
    const pv = cf.total_cashflow.mul(df);
    dirty = dirty.plus(pv);
    valued.push({ ...cf, time_to_payment_years: tYears, discount_factor: df, present_value: pv });
  }
  return { dirty, valued };
}

function solveYtmRaw(
  Dec: typeof Decimal,
  bond: BondInput,
  settlementDate: string,
  targetDirty: Decimal,
  schedule: RawCashFlow[],
  tolerance: Decimal,
  maxIterations: number,
): { ytm: Decimal; iterations: number; residual: Decimal; method: string } {
  if (targetDirty.lte(0)) {
    throw new DomainError('Target dirty price must be strictly positive.', 'INVALID_TERM_SHEET');
  }
  const lowLimit =
    bond.compounding_convention === 'CONTINUOUS'
      ? new Dec('-0.99')
      : new Dec(-effectiveFrequency(bond.coupon_frequency, bond.compounding_convention)).plus('0.0001');

  const evalFn = (y: Decimal) => {
    const { dirty, d1Total } = priceFromFlatYieldRaw(Dec, bond, settlementDate, y, schedule);
    return { fy: dirty.minus(targetDirty), dfy: d1Total };
  };

  let low = Decimal.max(lowLimit, new Dec('-0.50'));
  let high = new Dec('0.50');
  let fLow = evalFn(low).fy;
  let fHigh = evalFn(high).fy;

  let expand = 0;
  while (fLow.lt(0) && low.gt(lowLimit) && expand < 20) {
    low = Decimal.max(lowLimit, low.lt(0) ? low.plus(lowLimit).div(2) : low.minus('0.25'));
    fLow = evalFn(low).fy;
    expand += 1;
  }
  expand = 0;
  while (fHigh.gt(0) && high.lt(50) && expand < 30) {
    high = high.mul(2);
    fHigh = evalFn(high).fy;
    expand += 1;
  }

  if (fLow.eq(0)) return { ytm: low, iterations: 0, residual: new Dec(0), method: 'BRACKET_EXACT' };
  if (fHigh.eq(0)) return { ytm: high, iterations: 0, residual: new Dec(0), method: 'BRACKET_EXACT' };

  if (fLow.mul(fHigh).gt(0)) {
    throw new DomainError(
      'Unable to bracket a valid Yield to Maturity for the supplied target price.',
      'YIELD_CONVERGENCE_ERROR',
      422,
      { target_dirty_price: targetDirty.toFixed(6), bracket_low: low.toFixed(4), bracket_high: high.toFixed(4) },
    );
  }

  const couponRate = new Dec(bond.coupon_rate);
  let y = couponRate.gt(low) && couponRate.lt(high) ? couponRate : low.plus(high).div(2);
  let method = 'SAFEGUARDED_NEWTON';

  for (let iter = 1; iter <= maxIterations; iter += 1) {
    const { fy, dfy } = evalFn(y);
    if (fy.abs().lte(tolerance)) {
      return { ytm: y, iterations: iter, residual: fy.abs(), method };
    }
    if (fy.gt(0)) {
      low = y;
      fLow = fy;
    } else {
      high = y;
      fHigh = fy;
    }
    if (high.minus(low).abs().lte(tolerance)) {
      const mid = low.plus(high).div(2);
      return { ytm: mid, iterations: iter, residual: evalFn(mid).fy.abs(), method };
    }

    let nextY: Decimal | null = null;
    if (!dfy.eq(0)) {
      const cand = y.minus(fy.div(dfy));
      if (cand.gt(low) && cand.lt(high)) nextY = cand;
    }
    if (nextY) {
      y = nextY;
    } else {
      method = 'BRACKETED_HYBRID';
      y = low.plus(high).div(2);
    }
  }

  throw new DomainError(`YTM solver did not converge within ${maxIterations} iterations.`, 'YIELD_CONVERGENCE_ERROR', 422, {
    last_yield: y.toFixed(8),
  });
}

function computeRiskRaw(
  Dec: typeof Decimal,
  bond: BondInput,
  settlementDate: string,
  ytm: Decimal,
  schedule: RawCashFlow[],
  bumpBps: Decimal,
  rc: RoundingConfig,
  curve?: YieldCurveInput | null,
  spreadBps: Decimal = new Dec(0),
): RiskMetricsResult {
  const { dirty, d1Total, d2Total, valued } = priceFromFlatYieldRaw(Dec, bond, settlementDate, ytm, schedule);
  const weightedTime = valued.reduce(
    (acc, cf) => acc.plus((cf.time_to_payment_years ?? new Dec(0)).mul(cf.present_value ?? new Dec(0))),
    new Dec(0),
  );
  const macDur = weightedTime.div(dirty);
  const modDur = d1Total.neg().div(dirty);
  const conv = d2Total.div(dirty);
  const dv01 = d1Total.neg().mul('0.0001');

  const dy = bumpBps.div(10000);
  let p0 = dirty;
  let pUp: Decimal;
  let pDn: Decimal;
  if (curve) {
    p0 = priceFromCurveRaw(Dec, bond, settlementDate, curve, spreadBps, schedule).dirty;
    pUp = priceFromCurveRaw(Dec, bond, settlementDate, curve, spreadBps.plus(bumpBps), schedule).dirty;
    pDn = priceFromCurveRaw(Dec, bond, settlementDate, curve, spreadBps.minus(bumpBps), schedule).dirty;
  } else {
    pUp = priceFromFlatYieldRaw(Dec, bond, settlementDate, ytm.plus(dy), schedule).dirty;
    pDn = priceFromFlatYieldRaw(Dec, bond, settlementDate, ytm.minus(dy), schedule).dirty;
  }

  const effDur = pDn.minus(pUp).div(p0.mul(2).mul(dy));
  const effConv = pDn.plus(pUp).minus(p0.mul(2)).div(p0.mul(dy).mul(dy));

  return {
    macaulay_duration: macDur.toFixed(rc.risk_decimals),
    modified_duration: modDur.toFixed(rc.risk_decimals),
    effective_duration: effDur.toFixed(rc.risk_decimals),
    convexity: conv.toFixed(rc.risk_decimals),
    effective_convexity: effConv.toFixed(rc.risk_decimals),
    dv01: dv01.toFixed(rc.price_decimals),
    bump_bps: bumpBps.toFixed(),
  };
}

function serializeCashFlow(cf: RawCashFlow, rc: RoundingConfig): CashFlowResult {
  return {
    sequence_no: cf.sequence_no,
    accrual_start_date: cf.accrual_start_date,
    accrual_end_date: cf.accrual_end_date,
    payment_date: cf.payment_date,
    accrual_days: cf.accrual_days,
    day_count_fraction: cf.day_count_fraction.toFixed(10),
    coupon_amount: cf.coupon_amount.toFixed(rc.price_decimals),
    principal_amount: cf.principal_amount.toFixed(rc.price_decimals),
    total_cashflow: cf.total_cashflow.toFixed(rc.price_decimals),
    is_stub: cf.is_stub,
    is_ex_dividend_excluded: cf.is_ex_dividend_excluded,
    time_to_payment_years: cf.time_to_payment_years ? cf.time_to_payment_years.toFixed(10) : null,
    discount_factor: cf.discount_factor ? cf.discount_factor.toFixed(12) : null,
    present_value: cf.present_value ? cf.present_value.toFixed(rc.price_decimals) : null,
  };
}

export const DEFAULT_ROUNDING: RoundingConfig = {
  rounding_mode: 'ROUND_HALF_EVEN',
  price_decimals: 8,
  yield_decimals: 10,
  risk_decimals: 8,
};

export function generateSchedule(
  bond: BondInput,
  settlementDate?: string,
  cal?: HolidayCalendarSpec | null,
  rc: RoundingConfig = DEFAULT_ROUNDING,
): CashFlowResult[] {
  const Dec = makeDecClass(rc.rounding_mode);
  const raw = generateRawSchedule(Dec, bond, settlementDate, cal);
  return raw.map((cf) => serializeCashFlow(cf, rc));
}

export function valuateBond(params: {
  bond: BondInput;
  settlement_date: string;
  flat_yield?: string | null;
  curve?: YieldCurveInput | null;
  spread_bps?: string;
  bump_bps?: string;
  rounding_config?: RoundingConfig;
  include_schedule?: boolean;
  calendar?: HolidayCalendarSpec | null;
}): ValuationOutput {
  const rc = params.rounding_config ?? DEFAULT_ROUNDING;
  const Dec = makeDecClass(rc.rounding_mode);
  const schedule = generateRawSchedule(Dec, params.bond, params.settlement_date, params.calendar);
  const accruedRaw = computeAccruedInterestRaw(Dec, params.bond, params.settlement_date, schedule);
  const spreadBps = new Dec(params.spread_bps ?? '0');
  const bumpBps = new Dec(params.bump_bps ?? '1');

  let dirtyRaw: Decimal;
  let ytmRaw: Decimal;
  let valuedCfs: RawCashFlow[];

  if (params.flat_yield != null) {
    ytmRaw = new Dec(params.flat_yield);
    const priced = priceFromFlatYieldRaw(Dec, params.bond, params.settlement_date, ytmRaw, schedule);
    dirtyRaw = priced.dirty;
    valuedCfs = priced.valued;
  } else if (params.curve) {
    const priced = priceFromCurveRaw(Dec, params.bond, params.settlement_date, params.curve, spreadBps, schedule);
    dirtyRaw = priced.dirty;
    valuedCfs = priced.valued;
    ytmRaw = solveYtmRaw(Dec, params.bond, params.settlement_date, dirtyRaw, schedule, new Dec('1e-12'), 100).ytm;
  } else {
    throw new DomainError('Provide either flat_yield or a yield curve.', 'INVALID_TERM_SHEET');
  }

  const cleanRaw = dirtyRaw.minus(accruedRaw);
  const scale100 = new Dec(100).div(new Dec(params.bond.face_value));
  const risk = computeRiskRaw(
    Dec,
    params.bond,
    params.settlement_date,
    ytmRaw,
    schedule,
    bumpBps,
    rc,
    params.curve,
    spreadBps,
  );

  return {
    settlement_date: params.settlement_date,
    dirty_price: dirtyRaw.toFixed(rc.price_decimals),
    clean_price: cleanRaw.toFixed(rc.price_decimals),
    accrued_interest: accruedRaw.toFixed(rc.price_decimals),
    dirty_price_per_100: dirtyRaw.mul(scale100).toFixed(rc.price_decimals),
    clean_price_per_100: cleanRaw.mul(scale100).toFixed(rc.price_decimals),
    accrued_interest_per_100: accruedRaw.mul(scale100).toFixed(rc.price_decimals),
    ytm: ytmRaw.toFixed(rc.yield_decimals),
    risk_metrics: risk,
    cashflows: params.include_schedule === false ? [] : valuedCfs.map((cf) => serializeCashFlow(cf, rc)),
    assumptions: {
      day_count_convention: params.bond.day_count_convention,
      compounding_convention: params.bond.compounding_convention,
      business_day_convention: params.bond.business_day_convention,
      schedule_direction: params.bond.schedule_direction,
      adjusted_accrual: params.bond.adjusted_accrual,
      end_of_month: params.bond.end_of_month,
      ex_dividend_days: params.bond.ex_dividend_days,
      rounding_mode: rc.rounding_mode,
      valuation_source: params.flat_yield != null ? 'FLAT_YIELD' : 'ZERO_CURVE',
      bump_bps: bumpBps.toFixed(),
    },
  };
}

export function solveYield(params: {
  bond: BondInput;
  settlement_date: string;
  target_price: string;
  price_basis: PriceBasis;
  tolerance?: string;
  max_iterations?: number;
  bump_bps?: string;
  rounding_config?: RoundingConfig;
  calendar?: HolidayCalendarSpec | null;
}): YieldSolveOutput {
  const rc = params.rounding_config ?? DEFAULT_ROUNDING;
  const Dec = makeDecClass(rc.rounding_mode);
  const schedule = generateRawSchedule(Dec, params.bond, params.settlement_date, params.calendar);
  const accruedRaw = computeAccruedInterestRaw(Dec, params.bond, params.settlement_date, schedule);
  const targetP = new Dec(params.target_price);
  const targetDirty = params.price_basis === 'CLEAN' ? targetP.plus(accruedRaw) : targetP;

  const solved = solveYtmRaw(
    Dec,
    params.bond,
    params.settlement_date,
    targetDirty,
    schedule,
    new Dec(params.tolerance ?? '1e-12'),
    params.max_iterations ?? 100,
  );
  const impliedDirty = priceFromFlatYieldRaw(Dec, params.bond, params.settlement_date, solved.ytm, schedule).dirty;
  const impliedClean = impliedDirty.minus(accruedRaw);
  const risk = computeRiskRaw(
    Dec,
    params.bond,
    params.settlement_date,
    solved.ytm,
    schedule,
    new Dec(params.bump_bps ?? '1'),
    rc,
  );

  return {
    ytm: solved.ytm.toFixed(rc.yield_decimals),
    implied_clean_price: impliedClean.toFixed(rc.price_decimals),
    implied_dirty_price: impliedDirty.toFixed(rc.price_decimals),
    accrued_interest: accruedRaw.toFixed(rc.price_decimals),
    iterations: solved.iterations,
    residual: solved.residual.toFixed(14),
    method_used: solved.method,
    risk_metrics: risk,
  };
}

export function computeSensitivity(params: {
  bond: BondInput;
  settlement_date: string;
  base_yield: string;
  shock_bps: string[];
  rounding_config?: RoundingConfig;
  calendar?: HolidayCalendarSpec | null;
}): { base_valuation: ValuationOutput; scenarios: SensitivityScenarioOutput[] } {
  const rc = params.rounding_config ?? DEFAULT_ROUNDING;
  const Dec = makeDecClass(rc.rounding_mode);
  const baseVal = valuateBond({
    bond: params.bond,
    settlement_date: params.settlement_date,
    flat_yield: params.base_yield,
    rounding_config: rc,
    include_schedule: false,
    calendar: params.calendar,
  });

  const schedule = generateRawSchedule(Dec, params.bond, params.settlement_date, params.calendar);
  const accruedRaw = computeAccruedInterestRaw(Dec, params.bond, params.settlement_date, schedule);
  const baseY = new Dec(params.base_yield);
  const { dirty: p0Dirty, d1Total, d2Total } = priceFromFlatYieldRaw(Dec, params.bond, params.settlement_date, baseY, schedule);
  const modDur = d1Total.neg().div(p0Dirty);
  const conv = d2Total.div(p0Dirty);

  const scenarios: SensitivityScenarioOutput[] = params.shock_bps.map((shockStr) => {
    const shock = new Dec(shockStr);
    const dy = shock.div(10000);
    const shockedY = baseY.plus(dy);
    const shockedDirty = priceFromFlatYieldRaw(Dec, params.bond, params.settlement_date, shockedY, schedule).dirty;
    const shockedClean = shockedDirty.minus(accruedRaw);
    const priceChange = shockedDirty.minus(p0Dirty);
    const pctChange = priceChange.div(p0Dirty).mul(100);

    const approxD1Clean = p0Dirty.mul(new Dec(1).minus(modDur.mul(dy))).minus(accruedRaw);
    const approxD2Clean = p0Dirty
      .mul(new Dec(1).minus(modDur.mul(dy)).plus(new Dec('0.5').mul(conv).mul(dy).mul(dy)))
      .minus(accruedRaw);

    return {
      shock_bps: shock.toFixed(),
      shocked_yield: shockedY.toFixed(rc.yield_decimals),
      exact_clean_price: shockedClean.toFixed(rc.price_decimals),
      exact_dirty_price: shockedDirty.toFixed(rc.price_decimals),
      price_change: priceChange.toFixed(rc.price_decimals),
      pct_change: pctChange.toFixed(8),
      duration_approx_price: approxD1Clean.toFixed(rc.price_decimals),
      duration_convexity_approx_price: approxD2Clean.toFixed(rc.price_decimals),
      duration_approx_error: shockedClean.minus(approxD1Clean).toFixed(rc.price_decimals),
      duration_convexity_approx_error: shockedClean.minus(approxD2Clean).toFixed(rc.price_decimals),
    };
  });

  return { base_valuation: baseVal, scenarios };
}

function evaluateDemand(Dec: typeof Decimal, spec: ElasticitySpecInput, price: Decimal): { qty: Decimal; pointE: Decimal } {
  const p0 = new Dec(spec.base_price);
  const q0 = new Dec(spec.base_quantity);
  if (p0.lte(0)) throw new DomainError('Elasticity base_price must be strictly positive.', 'ELASTICITY_DOMAIN_ERROR');
  if (q0.lt(0)) throw new DomainError('Elasticity base_quantity cannot be negative.', 'ELASTICITY_DOMAIN_ERROR');
  if (price.lte(0)) {
    throw new DomainError('Evaluated bond price must be strictly positive.', 'ELASTICITY_DOMAIN_ERROR', 422, {
      price: price.toFixed(6),
    });
  }

  if (spec.model_type === 'CONSTANT_ELASTICITY') {
    if (spec.elasticity_coefficient == null || spec.elasticity_coefficient === '') {
      throw new DomainError('CONSTANT_ELASTICITY requires an explicit elasticity_coefficient.', 'ELASTICITY_DOMAIN_ERROR');
    }
    const e = new Dec(spec.elasticity_coefficient);
    const q = q0.mul(e.mul(price.div(p0).ln()).exp());
    return { qty: q, pointE: e };
  }

  if (spec.model_type === 'LINEAR') {
    if (spec.elasticity_coefficient == null || spec.elasticity_coefficient === '') {
      throw new DomainError('LINEAR demand model requires an explicit elasticity_coefficient.', 'ELASTICITY_DOMAIN_ERROR');
    }
    const e0 = new Dec(spec.elasticity_coefficient);
    const q = q0.mul(new Dec(1).plus(e0.mul(price.minus(p0).div(p0))));
    if (q.lt(0)) {
      if (spec.negative_quantity_policy === 'CLAMP_ZERO') return { qty: new Dec(0), pointE: new Dec(0) };
      throw new DomainError(
        'Linear demand function produced a negative quantity under REJECT_NEGATIVE policy.',
        'ELASTICITY_DOMAIN_ERROR',
        422,
        { price: price.toFixed(6), implied_quantity: q.toFixed(4) },
      );
    }
    if (q.eq(0)) return { qty: new Dec(0), pointE: new Dec(0) };
    const slope = e0.mul(q0.div(p0));
    return { qty: q, pointE: slope.mul(price.div(q)) };
  }

  if (spec.model_type === 'PIECEWISE') {
    const regimes = [...(spec.piecewise_regimes ?? [])]
      .map((r) => ({
        min: new Dec(r.min_price),
        max: r.max_price != null && r.max_price !== '' ? new Dec(r.max_price) : null,
        e: new Dec(r.elasticity),
      }))
      .sort((a, b) => a.min.comparedTo(b.min));

    if (regimes.length === 0) {
      throw new DomainError('PIECEWISE model requires at least one regime.', 'ELASTICITY_DOMAIN_ERROR');
    }
    for (let i = 0; i < regimes.length; i += 1) {
      const reg = regimes[i];
      if (reg.min.lte(0)) throw new DomainError('Piecewise min_price must be > 0.', 'ELASTICITY_DOMAIN_ERROR');
      if (reg.max && reg.max.lte(reg.min)) {
        throw new DomainError('Piecewise max_price must exceed min_price.', 'ELASTICITY_DOMAIN_ERROR');
      }
      if (i > 0) {
        const prev = regimes[i - 1];
        if (!prev.max || reg.min.lt(prev.max)) {
          throw new DomainError('Piecewise regimes must not overlap.', 'ELASTICITY_DOMAIN_ERROR');
        }
      }
    }

    const matched = regimes.find((r) => price.gte(r.min) && (!r.max || price.lte(r.max)));
    if (!matched) {
      throw new DomainError(
        `Evaluated price ${price.toFixed(4)} falls outside all configured piecewise regimes.`,
        'ELASTICITY_DOMAIN_ERROR',
      );
    }
    const q = q0.mul(matched.e.mul(price.div(p0).ln()).exp());
    return { qty: q, pointE: matched.e };
  }

  throw new DomainError(`Unsupported elasticity model '${spec.model_type}'.`, 'UNSUPPORTED_CONVENTION');
}

export function computeElasticity(params: {
  bond: BondInput;
  settlement_date: string;
  base_yield: string;
  elasticity_spec: ElasticitySpecInput;
  shock_bps: string[];
  rounding_config?: RoundingConfig;
  calendar?: HolidayCalendarSpec | null;
}): {
  base_valuation: ValuationOutput;
  elasticity_spec: ElasticitySpecInput;
  scenarios: ElasticityScenarioOutput[];
} {
  const rc = params.rounding_config ?? DEFAULT_ROUNDING;
  const Dec = makeDecClass(rc.rounding_mode);
  const baseVal = valuateBond({
    bond: params.bond,
    settlement_date: params.settlement_date,
    flat_yield: params.base_yield,
    rounding_config: rc,
    include_schedule: false,
    calendar: params.calendar,
  });

  const schedule = generateRawSchedule(Dec, params.bond, params.settlement_date, params.calendar);
  const accruedRaw = computeAccruedInterestRaw(Dec, params.bond, params.settlement_date, schedule);
  const baseY = new Dec(params.base_yield);
  const baseP = new Dec(params.elasticity_spec.base_price);
  const baseQ = new Dec(params.elasticity_spec.base_quantity);
  const baseRev = baseP.mul(baseQ);

  const scenarios: ElasticityScenarioOutput[] = params.shock_bps.map((shockStr) => {
    const shock = new Dec(shockStr);
    const dy = shock.div(10000);
    const shockedY = baseY.plus(dy);
    const { dirty, d1Total } = priceFromFlatYieldRaw(Dec, params.bond, params.settlement_date, shockedY, schedule);
    const clean = dirty.minus(accruedRaw);
    const evalP = params.elasticity_spec.price_basis === 'CLEAN' ? clean : dirty;

    const { qty, pointE } = evaluateDemand(Dec, params.elasticity_spec, evalP);
    const qDelta = qty.minus(baseQ);
    const qPct = baseQ.gt(0) ? qDelta.div(baseQ).mul(100) : new Dec(0);
    const issuanceVal = evalP.mul(qty);
    const revDelta = issuanceVal.minus(baseRev);
    const yieldElasticity = pointE.mul(d1Total.div(evalP));

    return {
      shock_bps: shock.toFixed(),
      shocked_yield: shockedY.toFixed(rc.yield_decimals),
      clean_price: clean.toFixed(rc.price_decimals),
      dirty_price: dirty.toFixed(rc.price_decimals),
      evaluated_price: evalP.toFixed(rc.price_decimals),
      projected_quantity: qty.toFixed(6),
      quantity_delta: qDelta.toFixed(6),
      quantity_pct_change: qPct.toFixed(8),
      issuance_value: issuanceVal.toFixed(rc.price_decimals),
      revenue_delta: revDelta.toFixed(rc.price_decimals),
      point_elasticity: pointE.toFixed(8),
      yield_elasticity_of_demand: yieldElasticity.toFixed(8),
    };
  });

  return { base_valuation: baseVal, elasticity_spec: params.elasticity_spec, scenarios };
}

export function priceBatch(
  items: Array<{ bond: BondInput; settlement_date: string; flat_yield: string }>,
  executionMode: 'EXACT_DECIMAL' | 'VECTORIZED_NUMPY',
) {
  const t0 = performance.now();
  let succeeded = 0;
  let failed = 0;

  const results = items.map((item, idx) => {
    try {
      if (executionMode === 'VECTORIZED_NUMPY') {
        // Fast Float64 vectorized inner kernel (mirrors backend/app/domain/engine/vectorized.py)
        const Dec = makeDecClass();
        const sched = generateRawSchedule(Dec, item.bond, item.settlement_date);
        const accrued = computeAccruedInterestRaw(Dec, item.bond, item.settlement_date, sched).toNumber();
        const cfTimes = computeCashFlowTimes(Dec, item.bond, item.settlement_date, sched);
        const n = cfTimes.length;
        const cfs = new Float64Array(n);
        const ts = new Float64Array(n);
        for (let i = 0; i < n; i += 1) {
          cfs[i] = cfTimes[i].cf.total_cashflow.toNumber();
          ts[i] = cfTimes[i].tYears.toNumber();
        }
        const y = Number(item.flat_yield);
        const isCont = item.bond.compounding_convention === 'CONTINUOUS';
        const m = effectiveFrequency(item.bond.coupon_frequency, item.bond.compounding_convention) || 1;
        const base = 1 + y / m;
        if (!isCont && base <= 0) {
          throw new DomainError('Non-positive compounding base in batch item.', 'INVALID_TERM_SHEET');
        }

        let dirty = 0;
        let dp = 0;
        let d2p = 0;
        let wTime = 0;
        for (let i = 0; i < n; i += 1) {
          const t = ts[i];
          const cf = cfs[i];
          let df: number;
          let d1: number;
          let d2: number;
          if (isCont) {
            df = Math.exp(-y * t);
            d1 = -t * df;
            d2 = t * t * df;
          } else {
            df = Math.pow(base, -m * t);
            const invB = 1 / base;
            d1 = -t * df * invB;
            d2 = t * (t + 1 / m) * df * invB * invB;
          }
          const pv = cf * df;
          dirty += pv;
          dp += cf * d1;
          d2p += cf * d2;
          wTime += t * pv;
        }
        succeeded += 1;
        return {
          index: idx,
          name: item.bond.name,
          status: 'OK' as const,
          clean_price: (dirty - accrued).toFixed(8),
          dirty_price: dirty.toFixed(8),
          accrued_interest: accrued.toFixed(8),
          macaulay_duration: (wTime / dirty).toFixed(8),
          modified_duration: (-dp / dirty).toFixed(8),
          convexity: (d2p / dirty).toFixed(8),
          dv01: (-dp * 1e-4).toFixed(8),
          error: null,
        };
      }

      const val = valuateBond({
        bond: item.bond,
        settlement_date: item.settlement_date,
        flat_yield: item.flat_yield,
        include_schedule: false,
      });
      succeeded += 1;
      return {
        index: idx,
        name: item.bond.name,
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
      failed += 1;
      return {
        index: idx,
        name: item.bond.name,
        status: 'ERROR' as const,
        clean_price: null,
        dirty_price: null,
        accrued_interest: null,
        macaulay_duration: null,
        modified_duration: null,
        convexity: null,
        dv01: null,
        error: err instanceof Error ? err.message : 'Valuation failed',
      };
    }
  });

  return {
    execution_mode: executionMode,
    summary: {
      total: items.length,
      succeeded,
      failed,
      compute_time_ms: (performance.now() - t0).toFixed(3),
    },
    results,
  };
}

export function canonicalHash(payload: unknown): string {
  const sortKeys = (value: unknown): unknown => {
    if (Array.isArray(value)) return value.map(sortKeys);
    if (value && typeof value === 'object') {
      const sorted: Record<string, unknown> = {};
      for (const key of Object.keys(value as Record<string, unknown>).sort()) {
        sorted[key] = sortKeys((value as Record<string, unknown>)[key]);
      }
      return sorted;
    }
    return value;
  };
  return crypto.createHash('sha256').update(JSON.stringify(sortKeys(payload))).digest('hex');
}
