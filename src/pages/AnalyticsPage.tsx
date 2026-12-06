import { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, Download, RefreshCw, Target } from 'lucide-react';
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api, BondForgeApiError, buildBondPayload } from '../api/client';
import type {
  ApiErrorInfo,
  BondFormState,
  DayCountConvention,
  DurationConvexityResponse,
  PriceBasis,
  RegisteredBond,
  SensitivityResponse,
  YieldSolveResponse,
} from '../api/types';
import { ErrorBanner } from '../components/ErrorBanner';
import {
  DAY_COUNT_LABELS,
  EmptyState,
  formatNumber,
  formatPercent,
  FREQUENCY_LABELS,
  labelClass,
  monoInputClass,
  Panel,
  primaryBtnClass,
  sanitizeCsvCell,
  secondaryBtnClass,
  selectClass,
} from '../components/UiPrimitives';
import type { NavPage } from './DashboardPage';

interface AnalyticsPageProps {
  initialBondId?: string;
  onNavigate: (page: NavPage, bondId?: string) => void;
}

const DEFAULT_BOND: BondFormState = {
  name: '10Y Fixed Benchmark',
  isin: '',
  currency: 'INR',
  face_value: '1000',
  redemption_value: '1000',
  coupon_rate: '0.0725',
  coupon_frequency: 2,
  issue_date: '2025-01-15',
  dated_date: '2025-01-15',
  maturity_date: '2035-01-15',
  first_coupon_date: '',
  last_coupon_date: '',
  day_count_convention: 'ACT_ACT_ICMA',
  compounding_convention: 'PERIODIC',
  business_day_convention: 'MODIFIED_FOLLOWING',
  schedule_direction: 'BACKWARD_FROM_MATURITY',
  adjusted_accrual: false,
  end_of_month: false,
  ex_dividend_days: 0,
  calendar_id: '',
};

function percentToDecimal(pctStr: string): string | null {
  const parsed = Number(pctStr.trim());
  if (!Number.isFinite(parsed)) return null;
  return (parsed / 100).toFixed(10).replace(/\.?0+$/, '') || '0';
}

function buildShockGrid(minBps: number, maxBps: number, stepBps: number): string[] {
  const shocks: string[] = [];
  for (let s = minBps; s <= maxBps; s += stepBps) {
    shocks.push(String(s));
  }
  if (!shocks.includes('0') && minBps < 0 && maxBps > 0) {
    shocks.push('0');
    shocks.sort((a, b) => Number(a) - Number(b));
  }
  return shocks;
}

export function AnalyticsPage({ initialBondId, onNavigate }: AnalyticsPageProps) {
  const [bonds, setBonds] = useState<RegisteredBond[]>([]);
  const [loadingBonds, setLoadingBonds] = useState(true);

  const [sourceMode, setSourceMode] = useState<'registered' | 'custom'>(
    initialBondId ? 'registered' : 'custom',
  );
  const [selectedBondId, setSelectedBondId] = useState<string>(initialBondId ?? '');
  const [customBond, setCustomBond] = useState<BondFormState>(DEFAULT_BOND);
  const [couponPct, setCouponPct] = useState<string>('7.25');

  const [settlementDate, setSettlementDate] = useState<string>('2026-06-15');
  const [allowNegativeYields, setAllowNegativeYields] = useState<boolean>(false);

  // Duration & Sensitivity state
  const [baseYieldPct, setBaseYieldPct] = useState<string>('7.15');
  const [bumpBps, setBumpBps] = useState<string>('1');
  const [minShockBps, setMinShockBps] = useState<string>('-300');
  const [maxShockBps, setMaxShockBps] = useState<string>('300');
  const [stepShockBps, setStepShockBps] = useState<string>('50');
  const [runningRisk, setRunningRisk] = useState<boolean>(false);
  const [durationResult, setDurationResult] = useState<DurationConvexityResponse | null>(null);
  const [sensitivityResult, setSensitivityResult] = useState<SensitivityResponse | null>(null);

  // YTM Solver state
  const [targetPrice, setTargetPrice] = useState<string>('1005.00');
  const [priceBasis, setPriceBasis] = useState<PriceBasis>('CLEAN');
  const [tolerance, setTolerance] = useState<string>('1e-12');
  const [maxIterations, setMaxIterations] = useState<string>('100');
  const [solvingYtm, setSolvingYtm] = useState<boolean>(false);
  const [ytmResult, setYtmResult] = useState<YieldSolveResponse | null>(null);

  const [validationError, setValidationError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<ApiErrorInfo | null>(null);

  const loadBonds = useCallback(async () => {
    setLoadingBonds(true);
    try {
      const res = await api.listBonds({ limit: 100, offset: 0 });
      setBonds(res.items);
      if (initialBondId && res.items.some((b) => b.id === initialBondId)) {
        setSelectedBondId(initialBondId);
        setSourceMode('registered');
      } else if (res.items.length > 0 && !selectedBondId && sourceMode === 'registered') {
        setSelectedBondId(res.items[0].id);
      }
    } catch (err) {
      if (err instanceof BondForgeApiError) setApiError(err.info);
    } finally {
      setLoadingBonds(false);
    }
  }, [initialBondId, selectedBondId, sourceMode]);

  useEffect(() => {
    void loadBonds();
  }, [loadBonds]);

  useEffect(() => {
    if (initialBondId) {
      setSelectedBondId(initialBondId);
      setSourceMode('registered');
    }
  }, [initialBondId]);

  const buildInstrumentRef = ():
    | { bond_id: string }
    | { bond: ReturnType<typeof buildBondPayload> }
    | null => {
    if (sourceMode === 'registered') {
      if (!selectedBondId) {
        setValidationError('Select a registered bond or switch to Custom Bond.');
        return null;
      }
      return { bond_id: selectedBondId };
    }
    const cpn = percentToDecimal(couponPct);
    if (cpn === null || Number(cpn) < 0) {
      setValidationError('Enter a valid non-negative coupon rate (%).');
      return null;
    }
    if (Number(customBond.face_value) <= 0 || !Number.isFinite(Number(customBond.face_value))) {
      setValidationError('Face value must be positive.');
      return null;
    }
    if (!settlementDate || settlementDate >= customBond.maturity_date) {
      setValidationError('Settlement date must precede maturity date.');
      return null;
    }
    return {
      bond: buildBondPayload({
        ...customBond,
        coupon_rate: cpn,
      }),
    };
  };

  const handleRunRiskAnalytics = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    setValidationError(null);
    setApiError(null);

    const ref = buildInstrumentRef();
    if (!ref) return;

    const baseYieldDec = percentToDecimal(baseYieldPct);
    if (baseYieldDec === null) {
      setValidationError('Enter a valid base market yield (%).');
      return;
    }

    const minS = Number(minShockBps);
    const maxS = Number(maxShockBps);
    const stepS = Number(stepShockBps);
    if (
      !Number.isFinite(minS) ||
      !Number.isFinite(maxS) ||
      !Number.isFinite(stepS) ||
      stepS <= 0 ||
      minS >= maxS
    ) {
      setValidationError('Shock range requires min < max and a positive step size (bps).');
      return;
    }

    const shocks = buildShockGrid(minS, maxS, stepS);
    if (shocks.length > 61) {
      setValidationError('Shock grid exceeds 61 points. Increase the step size.');
      return;
    }

    setRunningRisk(true);
    try {
      const [durRes, sensRes] = await Promise.all([
        api.calculateDuration({
          ...ref,
          settlement_date: settlementDate,
          flat_yield: baseYieldDec,
          bump_bps: bumpBps.trim() || '1',
          allow_negative_yields: allowNegativeYields,
          persist: true,
        }),
        api.calculateSensitivity({
          ...ref,
          settlement_date: settlementDate,
          base_yield: baseYieldDec,
          shock_bps: shocks,
          allow_negative_yields: allowNegativeYields,
          persist: true,
        }),
      ]);
      setDurationResult(durRes);
      setSensitivityResult(sensRes);
    } catch (err) {
      if (err instanceof BondForgeApiError) {
        setApiError(err.info);
      } else {
        setApiError({ code: 'ANALYTICS_ERROR', message: 'Duration and sensitivity analysis failed.' });
      }
    } finally {
      setRunningRisk(false);
    }
  };

  const handleSolveYtm = async (e: React.FormEvent) => {
    e.preventDefault();
    setValidationError(null);
    setApiError(null);

    const ref = buildInstrumentRef();
    if (!ref) return;

    const priceNum = Number(targetPrice);
    if (!Number.isFinite(priceNum) || priceNum <= 0) {
      setValidationError('Target market price must be strictly positive.');
      return;
    }

    setSolvingYtm(true);
    try {
      const res = await api.solveYield({
        ...ref,
        settlement_date: settlementDate,
        target_price: targetPrice.trim(),
        price_basis: priceBasis,
        tolerance: tolerance.trim() || '1e-12',
        max_iterations: Math.max(10, Math.min(500, Number(maxIterations) || 100)),
        allow_negative_yields: allowNegativeYields,
        bump_bps: bumpBps.trim() || '1',
        persist: true,
      });
      setYtmResult(res);
    } catch (err) {
      if (err instanceof BondForgeApiError) {
        setApiError(err.info);
      } else {
        setApiError({ code: 'YTM_SOLVER_ERROR', message: 'Yield to maturity solver failed.' });
      }
    } finally {
      setSolvingYtm(false);
    }
  };

  const priceVsYieldData = useMemo(() => {
    if (!sensitivityResult) return [];
    return [...sensitivityResult.scenarios]
      .sort((a, b) => Number(a.shocked_yield) - Number(b.shocked_yield))
      .map((s) => ({
        yieldPct: Number((Number(s.shocked_yield) * 100).toFixed(3)),
        shockBps: Number(s.shock_bps),
        exactPrice: Number(s.exact_dirty_price),
        durationApprox: Number(s.duration_approx_price),
        convexityApprox: Number(s.duration_convexity_approx_price),
      }));
  }, [sensitivityResult]);

  const handleExportSensitivityCsv = () => {
    if (!sensitivityResult) return;
    const headers = [
      'shock_bps',
      'shocked_yield',
      'exact_clean_price',
      'exact_dirty_price',
      'price_change',
      'pct_change',
      'duration_approx_price',
      'duration_convexity_approx_price',
      'duration_approx_error',
      'duration_convexity_approx_error',
    ];
    const rows = sensitivityResult.scenarios.map((s) =>
      [
        s.shock_bps,
        s.shocked_yield,
        s.exact_clean_price,
        s.exact_dirty_price,
        s.price_change,
        s.pct_change,
        s.duration_approx_price,
        s.duration_convexity_approx_price,
        s.duration_approx_error,
        s.duration_convexity_approx_error,
      ]
        .map(sanitizeCsvCell)
        .join(','),
    );
    const blob = new Blob([[headers.join(','), ...rows].join('\n')], {
      type: 'text/csv;charset=utf-8;',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `bondforge-sensitivity-${settlementDate}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      <ErrorBanner error={apiError} onDismiss={() => setApiError(null)} />

      {validationError && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-lg border border-amber-500/40 bg-amber-950/35 px-4 py-3 text-sm text-amber-200"
        >
          <span>{validationError}</span>
          <button
            type="button"
            onClick={() => setValidationError(null)}
            className="text-xs font-medium text-amber-300 hover:text-amber-100"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Instrument Selector Bar */}
      <Panel
        title="Instrument & Settlement Context"
        subtitle="Select a registered bond or define an ad-hoc term sheet for duration, convexity, sensitivity, and YTM solving"
        action={
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void loadBonds()}
              disabled={loadingBonds}
              className={secondaryBtnClass}
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loadingBonds ? 'animate-spin' : ''}`} />
              Sync Bonds
            </button>
            {bonds.length === 0 && (
              <button type="button" onClick={() => onNavigate('bonds')} className={primaryBtnClass}>
                Register Bond
              </button>
            )}
          </div>
        }
      >
        <div className="space-y-4">
          <div className="flex flex-wrap items-end gap-4">
            <div className="w-56">
              <span className={labelClass}>Bond Source</span>
              <div className="grid grid-cols-2 gap-1 rounded-md border border-slate-800 bg-[#0b1220] p-1">
                <button
                  type="button"
                  onClick={() => setSourceMode('registered')}
                  className={`rounded px-2.5 py-1 text-xs font-medium transition-colors ${
                    sourceMode === 'registered'
                      ? 'bg-blue-600 text-white'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  Registered
                </button>
                <button
                  type="button"
                  onClick={() => setSourceMode('custom')}
                  className={`rounded px-2.5 py-1 text-xs font-medium transition-colors ${
                    sourceMode === 'custom'
                      ? 'bg-blue-600 text-white'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  Custom
                </button>
              </div>
            </div>

            {sourceMode === 'registered' && (
              <div className="min-w-[260px] flex-1">
                <label htmlFor="analytics-bond-select" className={labelClass}>
                  Registered Bond
                </label>
                <select
                  id="analytics-bond-select"
                  value={selectedBondId}
                  onChange={(e) => setSelectedBondId(e.target.value)}
                  className={selectClass}
                >
                  <option value="">
                    {bonds.length === 0 ? 'No registered bonds available' : 'Select bond...'}
                  </option>
                  {bonds.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name} — {formatPercent(b.coupon_rate, 2)} ·{' '}
                      {FREQUENCY_LABELS[b.coupon_frequency]} · Mat {b.maturity_date}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div className="w-44">
              <label htmlFor="analytics-settlement" className={labelClass}>
                Settlement Date
              </label>
              <input
                id="analytics-settlement"
                type="date"
                value={settlementDate}
                onChange={(e) => setSettlementDate(e.target.value)}
                className={monoInputClass}
              />
            </div>

            <label className="inline-flex items-center gap-2 pb-2 text-xs text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={allowNegativeYields}
                onChange={(e) => setAllowNegativeYields(e.target.checked)}
                className="rounded border-slate-700 bg-slate-900 text-blue-600 focus:ring-blue-500"
              />
              Allow Negative Yields
            </label>
          </div>

          {sourceMode === 'custom' && (
            <div className="grid grid-cols-2 gap-3 border-t border-slate-800/80 pt-4 sm:grid-cols-3 lg:grid-cols-6">
              <div>
                <label htmlFor="an-face" className={labelClass}>
                  Face Value
                </label>
                <input
                  id="an-face"
                  type="text"
                  inputMode="decimal"
                  value={customBond.face_value}
                  onChange={(e) =>
                    setCustomBond((p) => ({
                      ...p,
                      face_value: e.target.value,
                      redemption_value: e.target.value,
                    }))
                  }
                  className={monoInputClass}
                />
              </div>
              <div>
                <label htmlFor="an-coupon" className={labelClass}>
                  Coupon Rate (%)
                </label>
                <input
                  id="an-coupon"
                  type="text"
                  inputMode="decimal"
                  value={couponPct}
                  onChange={(e) => setCouponPct(e.target.value)}
                  className={monoInputClass}
                />
              </div>
              <div>
                <label htmlFor="an-freq" className={labelClass}>
                  Frequency
                </label>
                <select
                  id="an-freq"
                  value={customBond.coupon_frequency}
                  onChange={(e) => {
                    const f = Number(e.target.value) as 0 | 1 | 2 | 4 | 12;
                    setCustomBond((p) => ({ ...p, coupon_frequency: f }));
                    if (f === 0) setCouponPct('0');
                  }}
                  className={selectClass}
                >
                  <option value={2}>Semiannual</option>
                  <option value={1}>Annual</option>
                  <option value={4}>Quarterly</option>
                  <option value={12}>Monthly</option>
                  <option value={0}>Zero-Coupon</option>
                </select>
              </div>
              <div>
                <label htmlFor="an-dcc" className={labelClass}>
                  Day Count
                </label>
                <select
                  id="an-dcc"
                  value={customBond.day_count_convention}
                  onChange={(e) =>
                    setCustomBond((p) => ({
                      ...p,
                      day_count_convention: e.target.value as DayCountConvention,
                    }))
                  }
                  className={selectClass}
                >
                  {(Object.keys(DAY_COUNT_LABELS) as DayCountConvention[]).map((k) => (
                    <option key={k} value={k}>
                      {DAY_COUNT_LABELS[k]}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="an-dated" className={labelClass}>
                  Dated Date
                </label>
                <input
                  id="an-dated"
                  type="date"
                  value={customBond.dated_date}
                  onChange={(e) =>
                    setCustomBond((p) => ({
                      ...p,
                      issue_date: e.target.value,
                      dated_date: e.target.value,
                    }))
                  }
                  className={monoInputClass}
                />
              </div>
              <div>
                <label htmlFor="an-maturity" className={labelClass}>
                  Maturity Date
                </label>
                <input
                  id="an-maturity"
                  type="date"
                  value={customBond.maturity_date}
                  onChange={(e) => setCustomBond((p) => ({ ...p, maturity_date: e.target.value }))}
                  className={monoInputClass}
                />
              </div>
            </div>
          )}
        </div>
      </Panel>

      {/* Two-Column Controls: Duration/Sensitivity vs YTM Solver */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Duration, Convexity & Sensitivity Form */}
        <div className="lg:col-span-7">
          <Panel
            title="Duration, Convexity & Rate Sensitivity"
            subtitle="Analytical & effective risk metrics plus full parallel yield-shock curve"
          >
            <form onSubmit={handleRunRiskAnalytics} className="space-y-4">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                <div>
                  <label htmlFor="an-base-yield" className={labelClass}>
                    Base Yield (%)
                  </label>
                  <input
                    id="an-base-yield"
                    type="text"
                    inputMode="decimal"
                    value={baseYieldPct}
                    onChange={(e) => setBaseYieldPct(e.target.value)}
                    className={monoInputClass}
                  />
                </div>
                <div>
                  <label htmlFor="an-bump" className={labelClass}>
                    Bump (bps)
                  </label>
                  <input
                    id="an-bump"
                    type="text"
                    inputMode="decimal"
                    value={bumpBps}
                    onChange={(e) => setBumpBps(e.target.value)}
                    className={monoInputClass}
                  />
                </div>
                <div>
                  <label htmlFor="an-min-shock" className={labelClass}>
                    Min Shock (bps)
                  </label>
                  <input
                    id="an-min-shock"
                    type="number"
                    value={minShockBps}
                    onChange={(e) => setMinShockBps(e.target.value)}
                    className={monoInputClass}
                  />
                </div>
                <div>
                  <label htmlFor="an-max-shock" className={labelClass}>
                    Max Shock (bps)
                  </label>
                  <input
                    id="an-max-shock"
                    type="number"
                    value={maxShockBps}
                    onChange={(e) => setMaxShockBps(e.target.value)}
                    className={monoInputClass}
                  />
                </div>
                <div>
                  <label htmlFor="an-step-shock" className={labelClass}>
                    Step (bps)
                  </label>
                  <input
                    id="an-step-shock"
                    type="number"
                    min={5}
                    value={stepShockBps}
                    onChange={(e) => setStepShockBps(e.target.value)}
                    className={monoInputClass}
                  />
                </div>
              </div>

              <button type="submit" disabled={runningRisk} className={primaryBtnClass}>
                <Activity className="h-4 w-4" />
                {runningRisk ? 'Computing Risk & Sensitivity...' : 'Run Duration & Sensitivity'}
              </button>
            </form>

            {durationResult && (
              <div className="mt-5 border-t border-slate-800/80 pt-5">
                <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                  <div className="rounded-md border border-slate-800/80 bg-[#0b1220] p-3">
                    <p className="text-[11px] text-slate-400">Macaulay Duration</p>
                    <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-slate-100">
                      {formatNumber(durationResult.macaulay_duration, 4)}
                    </p>
                    <p className="text-[11px] text-slate-500">years</p>
                  </div>
                  <div className="rounded-md border border-slate-800/80 bg-[#0b1220] p-3">
                    <p className="text-[11px] text-slate-400">Modified Duration</p>
                    <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-blue-400">
                      {formatNumber(durationResult.modified_duration, 4)}
                    </p>
                    <p className="font-mono text-[11px] tabular-nums text-slate-500">
                      Eff: {formatNumber(durationResult.effective_duration, 4)}
                    </p>
                  </div>
                  <div className="rounded-md border border-slate-800/80 bg-[#0b1220] p-3">
                    <p className="text-[11px] text-slate-400">Convexity</p>
                    <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-slate-100">
                      {formatNumber(durationResult.convexity, 4)}
                    </p>
                    <p className="font-mono text-[11px] tabular-nums text-slate-500">
                      Eff: {formatNumber(durationResult.effective_convexity, 4)}
                    </p>
                  </div>
                  <div className="rounded-md border border-slate-800/80 bg-[#0b1220] p-3">
                    <p className="text-[11px] text-slate-400">DV01</p>
                    <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-slate-100">
                      {formatNumber(durationResult.dv01, 6)}
                    </p>
                    <p className="font-mono text-[11px] tabular-nums text-slate-500">
                      $Dur: {formatNumber(durationResult.dollar_duration, 2)}
                    </p>
                  </div>
                </div>
              </div>
            )}
          </Panel>
        </div>

        {/* Yield to Maturity Solver */}
        <div className="lg:col-span-5">
          <Panel
            title="Yield to Maturity (YTM) Solver"
            subtitle="Safeguarded Newton-Raphson / Brent numerical root solver"
          >
            <form onSubmit={handleSolveYtm} className="space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="ytm-target-price" className={labelClass}>
                    Target Price
                  </label>
                  <input
                    id="ytm-target-price"
                    type="text"
                    inputMode="decimal"
                    value={targetPrice}
                    onChange={(e) => setTargetPrice(e.target.value)}
                    className={monoInputClass}
                  />
                </div>
                <div>
                  <label htmlFor="ytm-basis" className={labelClass}>
                    Price Basis
                  </label>
                  <select
                    id="ytm-basis"
                    value={priceBasis}
                    onChange={(e) => setPriceBasis(e.target.value as PriceBasis)}
                    className={selectClass}
                  >
                    <option value="CLEAN">Clean Price</option>
                    <option value="DIRTY">Dirty Price</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="ytm-tol" className={labelClass}>
                    Tolerance
                  </label>
                  <input
                    id="ytm-tol"
                    type="text"
                    value={tolerance}
                    onChange={(e) => setTolerance(e.target.value)}
                    className={monoInputClass}
                  />
                </div>
                <div>
                  <label htmlFor="ytm-iter" className={labelClass}>
                    Max Iterations
                  </label>
                  <input
                    id="ytm-iter"
                    type="number"
                    min={10}
                    max={500}
                    value={maxIterations}
                    onChange={(e) => setMaxIterations(e.target.value)}
                    className={monoInputClass}
                  />
                </div>
              </div>

              <button type="submit" disabled={solvingYtm} className={primaryBtnClass}>
                <Target className="h-4 w-4" />
                {solvingYtm ? 'Solving YTM...' : 'Solve Yield to Maturity'}
              </button>
            </form>

            {ytmResult && (
              <div className="mt-5 space-y-3 border-t border-slate-800/80 pt-4">
                <div className="flex items-baseline justify-between">
                  <div>
                    <p className="text-xs text-slate-400">Solved Yield to Maturity</p>
                    <p className="mt-1 font-mono text-2xl font-semibold tabular-nums text-blue-400">
                      {formatPercent(ytmResult.ytm, 6)}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      const pct = (Number(ytmResult.ytm) * 100).toFixed(4);
                      setBaseYieldPct(pct);
                    }}
                    className={secondaryBtnClass}
                  >
                    Apply to Sensitivity
                  </button>
                </div>

                <dl className="grid grid-cols-2 gap-x-4 gap-y-2 rounded-md border border-slate-800/80 bg-[#0b1220] p-3 text-xs">
                  <div>
                    <dt className="text-slate-500">Solver Method</dt>
                    <dd className="font-mono text-slate-200">{ytmResult.method_used}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Iterations / Residual</dt>
                    <dd className="font-mono tabular-nums text-slate-200">
                      {ytmResult.iterations} / {Number(ytmResult.residual).toExponential(2)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Implied Clean / Dirty</dt>
                    <dd className="font-mono tabular-nums text-slate-200">
                      {formatNumber(ytmResult.implied_clean_price, 4)} /{' '}
                      {formatNumber(ytmResult.implied_dirty_price, 4)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Modified Dur. / Conv.</dt>
                    <dd className="font-mono tabular-nums text-slate-200">
                      {formatNumber(ytmResult.risk_metrics.modified_duration, 4)} /{' '}
                      {formatNumber(ytmResult.risk_metrics.convexity, 2)}
                    </dd>
                  </div>
                </dl>
              </div>
            )}
          </Panel>
        </div>
      </div>

      {/* Price vs Yield Chart */}
      <Panel
        title="Price vs. Yield Convexity Profile"
        subtitle="Comparison of exact discounted bond price against 1st-order duration and 2nd-order duration + convexity Taylor approximations"
        action={
          sensitivityResult ? (
            <button type="button" onClick={handleExportSensitivityCsv} className={secondaryBtnClass}>
              <Download className="h-3.5 w-3.5" />
              Export Scenarios CSV
            </button>
          ) : undefined
        }
      >
        {!sensitivityResult || priceVsYieldData.length === 0 ? (
          <EmptyState
            title="No sensitivity profile computed"
            description="Run Duration & Sensitivity above to plot the exact price-yield relationship and Taylor approximation residuals."
          />
        ) : (
          <div className="space-y-6">
            <div className="h-80 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart
                  data={priceVsYieldData}
                  margin={{ top: 10, right: 20, left: 10, bottom: 12 }}
                >
                  <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" vertical={false} />
                  <XAxis
                    dataKey="yieldPct"
                    stroke="#64748b"
                    tick={{ fill: '#94a3b8', fontSize: 11, fontFamily: 'IBM Plex Mono' }}
                    tickFormatter={(v: number) => `${v.toFixed(2)}%`}
                    label={{
                      value: 'Market Yield (%)',
                      position: 'insideBottom',
                      offset: -6,
                      fill: '#94a3b8',
                      fontSize: 11,
                    }}
                  />
                  <YAxis
                    stroke="#64748b"
                    domain={['auto', 'auto']}
                    tick={{ fill: '#94a3b8', fontSize: 11, fontFamily: 'IBM Plex Mono' }}
                    tickFormatter={(v: number) => v.toFixed(0)}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0f172a',
                      border: '1px solid #334155',
                      borderRadius: '6px',
                      fontSize: '12px',
                      color: '#f1f5f9',
                    }}
                    labelFormatter={(label: unknown) => `Yield: ${Number(label).toFixed(3)}%`}
                    formatter={(val: unknown, name: unknown) => [
                      formatNumber(Number(val), 4),
                      String(name),
                    ]}
                  />
                  <Legend wrapperStyle={{ fontSize: '12px', paddingTop: '8px' }} />
                  <Line
                    type="monotone"
                    dataKey="exactPrice"
                    name="Exact Dirty Price"
                    stroke="#3b82f6"
                    strokeWidth={2.5}
                    dot={{ r: 3, fill: '#3b82f6' }}
                  />
                  <Line
                    type="monotone"
                    dataKey="durationApprox"
                    name="1st-Order Duration Approx"
                    stroke="#94a3b8"
                    strokeWidth={1.5}
                    strokeDasharray="5 4"
                    dot={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="convexityApprox"
                    name="2nd-Order Duration + Convexity"
                    stroke="#10b981"
                    strokeWidth={1.75}
                    strokeDasharray="2 3"
                    dot={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>

            {/* Sensitivity Scenario Table */}
            <div className="overflow-x-auto border-t border-slate-800/80 pt-4">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-800 text-[11px] font-medium uppercase tracking-wider text-slate-400">
                    <th className="pb-2.5 pr-3">Shock (bps)</th>
                    <th className="pb-2.5 pr-3 text-right">Shocked Yield</th>
                    <th className="pb-2.5 pr-3 text-right">Exact Clean</th>
                    <th className="pb-2.5 pr-3 text-right">Exact Dirty</th>
                    <th className="pb-2.5 pr-3 text-right">Price Delta</th>
                    <th className="pb-2.5 pr-3 text-right">% Change</th>
                    <th className="pb-2.5 pr-3 text-right">Dur. Error</th>
                    <th className="pb-2.5 text-right">Dur.+Conv. Error</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70 font-mono tabular-nums">
                  {sensitivityResult.scenarios.map((s) => {
                    const isBase = Number(s.shock_bps) === 0;
                    const deltaNum = Number(s.price_change);
                    return (
                      <tr
                        key={s.shock_bps}
                        className={
                          isBase
                            ? 'bg-blue-950/25 text-slate-100'
                            : 'text-slate-200 hover:bg-slate-800/35'
                        }
                      >
                        <td className="py-2 pr-3 font-medium">
                          {Number(s.shock_bps) > 0 ? `+${s.shock_bps}` : s.shock_bps}
                        </td>
                        <td className="py-2 pr-3 text-right">{formatPercent(s.shocked_yield, 3)}</td>
                        <td className="py-2 pr-3 text-right">
                          {formatNumber(s.exact_clean_price, 4)}
                        </td>
                        <td className="py-2 pr-3 text-right font-medium">
                          {formatNumber(s.exact_dirty_price, 4)}
                        </td>
                        <td
                          className={`py-2 pr-3 text-right ${
                            deltaNum > 0
                              ? 'text-emerald-400'
                              : deltaNum < 0
                                ? 'text-rose-400'
                                : 'text-slate-400'
                          }`}
                        >
                          {deltaNum > 0 ? '+' : ''}
                          {formatNumber(s.price_change, 4)}
                        </td>
                        <td
                          className={`py-2 pr-3 text-right ${
                            deltaNum > 0
                              ? 'text-emerald-400'
                              : deltaNum < 0
                                ? 'text-rose-400'
                                : 'text-slate-400'
                          }`}
                        >
                          {deltaNum > 0 ? '+' : ''}
                          {formatPercent(s.pct_change, 3)}
                        </td>
                        <td className="py-2 pr-3 text-right text-slate-400">
                          {formatNumber(s.duration_approx_error, 4)}
                        </td>
                        <td className="py-2 text-right text-slate-400">
                          {formatNumber(s.duration_convexity_approx_error, 4)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </Panel>
    </div>
  );
}
