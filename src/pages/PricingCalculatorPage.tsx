import { useCallback, useEffect, useMemo, useState } from 'react';
import { Calculator, Copy, Download, RefreshCw } from 'lucide-react';
import { api, BondForgeApiError, bondToFormState, buildBondPayload } from '../api/client';
import type {
  ApiErrorInfo,
  BondFormState,
  BusinessDayConvention,
  CompoundingConvention,
  DayCountConvention,
  HolidayCalendar,
  MarketSnapshot,
  RegisteredBond,
  ScheduleDirection,
  ValuationResponse,
} from '../api/types';
import { ErrorBanner } from '../components/ErrorBanner';
import {
  DAY_COUNT_LABELS,
  EmptyState,
  formatNumber,
  formatPercent,
  FREQUENCY_LABELS,
  inputClass,
  labelClass,
  monoInputClass,
  Panel,
  primaryBtnClass,
  sanitizeCsvCell,
  secondaryBtnClass,
  selectClass,
} from '../components/UiPrimitives';
import type { NavPage } from './DashboardPage';

interface PricingCalculatorPageProps {
  initialBondId?: string;
  onNavigate: (page: NavPage, bondId?: string) => void;
}

const DEFAULT_CUSTOM_BOND: BondFormState = {
  name: '10Y Sovereign Benchmark',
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
  const trimmed = pctStr.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) return null;
  return (parsed / 100).toFixed(10).replace(/\.?0+$/, '') || '0';
}

export function PricingCalculatorPage({ initialBondId, onNavigate }: PricingCalculatorPageProps) {
  const [bonds, setBonds] = useState<RegisteredBond[]>([]);
  const [snapshots, setSnapshots] = useState<MarketSnapshot[]>([]);
  const [calendars, setCalendars] = useState<HolidayCalendar[]>([]);
  const [loadingMeta, setLoadingMeta] = useState(true);

  const [sourceMode, setSourceMode] = useState<'registered' | 'custom'>(
    initialBondId ? 'registered' : 'custom',
  );
  const [selectedBondId, setSelectedBondId] = useState<string>(initialBondId ?? '');
  const [customBond, setCustomBond] = useState<BondFormState>(DEFAULT_CUSTOM_BOND);
  const [couponRatePct, setCouponRatePct] = useState<string>('7.25');

  const [settlementDate, setSettlementDate] = useState<string>('2026-06-15');
  const [discountMode, setDiscountMode] = useState<'yield' | 'curve'>('yield');
  const [marketYieldPct, setMarketYieldPct] = useState<string>('7.15');
  const [selectedSnapshotId, setSelectedSnapshotId] = useState<string>('');
  const [spreadBps, setSpreadBps] = useState<string>('0');
  const [bumpBps, setBumpBps] = useState<string>('1');
  const [allowNegativeYields, setAllowNegativeYields] = useState<boolean>(false);
  const [persistAudit, setPersistAudit] = useState<boolean>(true);
  const [showAdvancedConventions, setShowAdvancedConventions] = useState<boolean>(false);

  const [calculating, setCalculating] = useState<boolean>(false);
  const [result, setResult] = useState<ValuationResponse | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<ApiErrorInfo | null>(null);

  const loadReferenceData = useCallback(async () => {
    setLoadingMeta(true);
    try {
      const [bondsRes, snapRes, calRes] = await Promise.all([
        api.listBonds({ limit: 100, offset: 0 }),
        api.listMarketSnapshots(50, 0),
        api.listCalendars(50, 0),
      ]);
      setBonds(bondsRes.items);
      setSnapshots(snapRes.items);
      setCalendars(calRes.items);

      if (snapRes.items.length > 0 && !selectedSnapshotId) {
        setSelectedSnapshotId(snapRes.items[0].id);
      }

      if (initialBondId && bondsRes.items.some((b) => b.id === initialBondId)) {
        setSelectedBondId(initialBondId);
        setSourceMode('registered');
      } else if (bondsRes.items.length > 0 && !selectedBondId && sourceMode === 'registered') {
        setSelectedBondId(bondsRes.items[0].id);
      }
    } catch (err) {
      if (err instanceof BondForgeApiError) {
        setApiError(err.info);
      } else {
        setApiError({ code: 'LOAD_ERROR', message: 'Failed to load reference instruments and market curves.' });
      }
    } finally {
      setLoadingMeta(false);
    }
  }, [initialBondId, selectedBondId, selectedSnapshotId, sourceMode]);

  useEffect(() => {
    void loadReferenceData();
  }, [loadReferenceData]);

  useEffect(() => {
    if (initialBondId) {
      setSelectedBondId(initialBondId);
      setSourceMode('registered');
    }
  }, [initialBondId]);

  const activeRegisteredBond = useMemo(
    () => bonds.find((b) => b.id === selectedBondId) ?? null,
    [bonds, selectedBondId],
  );

  const handleCloneRegisteredToCustom = () => {
    if (!activeRegisteredBond) return;
    const cloned = bondToFormState(activeRegisteredBond);
    setCustomBond(cloned);
    const pct = Number(cloned.coupon_rate) * 100;
    setCouponRatePct(Number.isFinite(pct) ? Number(pct.toFixed(6)).toString() : '0');
    setSourceMode('custom');
  };

  const handleCalculate = async (e: React.FormEvent) => {
    e.preventDefault();
    setValidationError(null);
    setApiError(null);

    if (!settlementDate) {
      setValidationError('Settlement date is required.');
      return;
    }

    if (sourceMode === 'registered') {
      if (!selectedBondId) {
        setValidationError('Select a registered bond or switch to Custom Bond Input.');
        return;
      }
    } else {
      const face = Number(customBond.face_value);
      const redemp = Number(customBond.redemption_value || customBond.face_value);
      const cpnDec = percentToDecimal(couponRatePct);
      if (!Number.isFinite(face) || face <= 0) {
        setValidationError('Face value must be a positive number.');
        return;
      }
      if (!Number.isFinite(redemp) || redemp <= 0) {
        setValidationError('Redemption value must be a positive number.');
        return;
      }
      if (cpnDec === null || Number(cpnDec) < 0) {
        setValidationError('Coupon rate must be a non-negative percentage.');
        return;
      }
      if (customBond.coupon_frequency === 0 && Number(cpnDec) > 0) {
        setValidationError('Zero-coupon frequency requires a 0% coupon rate.');
        return;
      }
      if (!customBond.issue_date || !customBond.dated_date || !customBond.maturity_date) {
        setValidationError('Issue date, dated date, and maturity date are required.');
        return;
      }
      if (customBond.maturity_date <= customBond.dated_date) {
        setValidationError('Maturity date must be strictly after dated date.');
        return;
      }
      if (settlementDate >= customBond.maturity_date) {
        setValidationError('Settlement date must be strictly before maturity date.');
        return;
      }
    }

    let flatYieldDecimal: string | null = null;
    if (discountMode === 'yield') {
      flatYieldDecimal = percentToDecimal(marketYieldPct);
      if (flatYieldDecimal === null) {
        setValidationError('Enter a valid numeric market yield (%).');
        return;
      }
      if (!allowNegativeYields && Number(flatYieldDecimal) < 0) {
        setValidationError('Negative market yield requires enabling "Allow Negative Yields".');
        return;
      }
    } else if (!selectedSnapshotId) {
      setValidationError('Select a yield curve snapshot or switch to Market Yield mode.');
      return;
    }

    setCalculating(true);
    try {
      const payload =
        sourceMode === 'registered'
          ? {
              bond_id: selectedBondId,
              settlement_date: settlementDate,
              flat_yield: discountMode === 'yield' ? flatYieldDecimal : null,
              market_snapshot_id: discountMode === 'curve' ? selectedSnapshotId : null,
              spread_bps: discountMode === 'curve' ? spreadBps.trim() || '0' : '0',
              bump_bps: bumpBps.trim() || '1',
              allow_negative_yields: allowNegativeYields,
              include_schedule: true,
              persist: persistAudit,
            }
          : {
              bond: buildBondPayload({
                ...customBond,
                coupon_rate: percentToDecimal(couponRatePct) ?? '0',
              }),
              settlement_date: settlementDate,
              flat_yield: discountMode === 'yield' ? flatYieldDecimal : null,
              market_snapshot_id: discountMode === 'curve' ? selectedSnapshotId : null,
              spread_bps: discountMode === 'curve' ? spreadBps.trim() || '0' : '0',
              bump_bps: bumpBps.trim() || '1',
              allow_negative_yields: allowNegativeYields,
              include_schedule: true,
              persist: persistAudit,
            };

      const res = await api.calculatePrice(payload);
      setResult(res);
    } catch (err) {
      if (err instanceof BondForgeApiError) {
        setApiError(err.info);
      } else {
        setApiError({ code: 'CALCULATION_ERROR', message: 'Bond valuation request failed.' });
      }
    } finally {
      setCalculating(false);
    }
  };

  const handleExportScheduleCsv = () => {
    if (!result || result.cashflows.length === 0) return;
    const headers = [
      'sequence_no',
      'accrual_start_date',
      'accrual_end_date',
      'payment_date',
      'accrual_days',
      'day_count_fraction',
      'coupon_amount',
      'principal_amount',
      'total_cashflow',
      'time_to_payment_years',
      'discount_factor',
      'present_value',
      'is_stub',
      'is_ex_dividend_excluded',
    ];
    const rows = result.cashflows.map((cf) =>
      [
        cf.sequence_no,
        cf.accrual_start_date,
        cf.accrual_end_date,
        cf.payment_date,
        cf.accrual_days,
        cf.day_count_fraction,
        cf.coupon_amount,
        cf.principal_amount,
        cf.total_cashflow,
        cf.time_to_payment_years ?? '',
        cf.discount_factor ?? '',
        cf.present_value ?? '',
        cf.is_stub,
        cf.is_ex_dividend_excluded,
      ]
        .map(sanitizeCsvCell)
        .join(','),
    );
    const csv = [headers.join(','), ...rows].join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `bondforge-cashflows-${result.settlement_date}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const totalPv = useMemo(() => {
    if (!result) return null;
    return result.cashflows.reduce((sum, cf) => sum + Number(cf.present_value ?? 0), 0);
  }, [result]);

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

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        {/* Left: Input Form */}
        <div className="xl:col-span-5">
          <Panel
            title="Valuation Inputs"
            subtitle="Deterministic Decimal bond pricing and accrued interest engine"
            action={
              <button
                type="button"
                onClick={() => void loadReferenceData()}
                disabled={loadingMeta}
                className={secondaryBtnClass}
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loadingMeta ? 'animate-spin' : ''}`} />
                Sync
              </button>
            }
          >
            <form onSubmit={handleCalculate} className="space-y-5">
              {/* Source Mode Toggle */}
              <div className="grid grid-cols-2 gap-1 rounded-md border border-slate-800 bg-[#0b1220] p-1">
                <button
                  type="button"
                  onClick={() => setSourceMode('registered')}
                  className={`rounded px-3 py-1.5 text-xs font-medium transition-colors ${
                    sourceMode === 'registered'
                      ? 'bg-blue-600 text-white'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  Registered Bond ({bonds.length})
                </button>
                <button
                  type="button"
                  onClick={() => setSourceMode('custom')}
                  className={`rounded px-3 py-1.5 text-xs font-medium transition-colors ${
                    sourceMode === 'custom'
                      ? 'bg-blue-600 text-white'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  Custom Term Sheet
                </button>
              </div>

              {sourceMode === 'registered' ? (
                <div className="space-y-3">
                  {bonds.length === 0 ? (
                    <div className="rounded-md border border-slate-800 bg-[#0b1220] p-4 text-xs text-slate-400">
                      <p>No registered bonds found in the database.</p>
                      <div className="mt-3 flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => onNavigate('bonds')}
                          className={primaryBtnClass}
                        >
                          Register a Bond
                        </button>
                        <button
                          type="button"
                          onClick={() => setSourceMode('custom')}
                          className={secondaryBtnClass}
                        >
                          Use Custom Input
                        </button>
                      </div>
                    </div>
                  ) : (
                    <>
                      <div>
                        <label htmlFor="calc-bond-select" className={labelClass}>
                          Registered Instrument
                        </label>
                        <select
                          id="calc-bond-select"
                          value={selectedBondId}
                          onChange={(e) => setSelectedBondId(e.target.value)}
                          className={selectClass}
                        >
                          <option value="">Select a bond...</option>
                          {bonds.map((b) => (
                            <option key={b.id} value={b.id}>
                              {b.name} {b.isin ? `(${b.isin})` : ''} — {formatPercent(b.coupon_rate, 2)} · Mat{' '}
                              {b.maturity_date}
                            </option>
                          ))}
                        </select>
                      </div>

                      {activeRegisteredBond && (
                        <div className="rounded-md border border-slate-800/90 bg-[#0b1220] p-3.5 text-xs">
                          <div className="flex items-center justify-between gap-2 pb-2 border-b border-slate-800/80">
                            <span className="font-semibold text-slate-200 truncate">
                              {activeRegisteredBond.name}
                            </span>
                            <button
                              type="button"
                              onClick={handleCloneRegisteredToCustom}
                              className="inline-flex items-center gap-1 text-blue-400 hover:text-blue-300 shrink-0"
                            >
                              <Copy className="h-3 w-3" />
                              Edit Copy
                            </button>
                          </div>
                          <dl className="mt-2.5 grid grid-cols-2 gap-x-4 gap-y-2">
                            <div>
                              <dt className="text-slate-500">Face / Redemption</dt>
                              <dd className="font-mono tabular-nums text-slate-200">
                                {formatNumber(activeRegisteredBond.face_value, 2)} /{' '}
                                {formatNumber(activeRegisteredBond.redemption_value, 2)}{' '}
                                {activeRegisteredBond.currency}
                              </dd>
                            </div>
                            <div>
                              <dt className="text-slate-500">Coupon & Frequency</dt>
                              <dd className="font-mono tabular-nums text-slate-200">
                                {formatPercent(activeRegisteredBond.coupon_rate, 3)} ·{' '}
                                {FREQUENCY_LABELS[activeRegisteredBond.coupon_frequency]}
                              </dd>
                            </div>
                            <div>
                              <dt className="text-slate-500">Day Count</dt>
                              <dd className="text-slate-200">
                                {DAY_COUNT_LABELS[activeRegisteredBond.day_count_convention]}
                              </dd>
                            </div>
                            <div>
                              <dt className="text-slate-500">Dated → Maturity</dt>
                              <dd className="font-mono tabular-nums text-slate-200">
                                {activeRegisteredBond.dated_date} → {activeRegisteredBond.maturity_date}
                              </dd>
                            </div>
                          </dl>
                        </div>
                      )}
                    </>
                  )}
                </div>
              ) : (
                <div className="space-y-3.5">
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <div className="sm:col-span-2">
                      <label htmlFor="custom-name" className={labelClass}>
                        Instrument Name
                      </label>
                      <input
                        id="custom-name"
                        type="text"
                        value={customBond.name}
                        onChange={(e) => setCustomBond((prev) => ({ ...prev, name: e.target.value }))}
                        className={inputClass}
                        placeholder="e.g. 7.25% GOI 2035"
                      />
                    </div>
                    <div>
                      <label htmlFor="custom-currency" className={labelClass}>
                        Currency
                      </label>
                      <input
                        id="custom-currency"
                        type="text"
                        maxLength={3}
                        value={customBond.currency}
                        onChange={(e) =>
                          setCustomBond((prev) => ({ ...prev, currency: e.target.value.toUpperCase() }))
                        }
                        className={monoInputClass}
                      />
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label htmlFor="custom-face" className={labelClass}>
                        Face Value
                      </label>
                      <input
                        id="custom-face"
                        type="text"
                        inputMode="decimal"
                        value={customBond.face_value}
                        onChange={(e) =>
                          setCustomBond((prev) => ({
                            ...prev,
                            face_value: e.target.value,
                            redemption_value:
                              prev.redemption_value === prev.face_value
                                ? e.target.value
                                : prev.redemption_value,
                          }))
                        }
                        className={monoInputClass}
                      />
                    </div>
                    <div>
                      <label htmlFor="custom-redemption" className={labelClass}>
                        Redemption Value
                      </label>
                      <input
                        id="custom-redemption"
                        type="text"
                        inputMode="decimal"
                        value={customBond.redemption_value}
                        onChange={(e) =>
                          setCustomBond((prev) => ({ ...prev, redemption_value: e.target.value }))
                        }
                        className={monoInputClass}
                      />
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label htmlFor="custom-coupon" className={labelClass}>
                        Coupon Rate (%)
                      </label>
                      <input
                        id="custom-coupon"
                        type="text"
                        inputMode="decimal"
                        value={couponRatePct}
                        onChange={(e) => setCouponRatePct(e.target.value)}
                        className={monoInputClass}
                        placeholder="7.25"
                      />
                    </div>
                    <div>
                      <label htmlFor="custom-freq" className={labelClass}>
                        Coupon Frequency
                      </label>
                      <select
                        id="custom-freq"
                        value={customBond.coupon_frequency}
                        onChange={(e) => {
                          const freq = Number(e.target.value) as 0 | 1 | 2 | 4 | 12;
                          setCustomBond((prev) => ({ ...prev, coupon_frequency: freq }));
                          if (freq === 0) setCouponRatePct('0');
                        }}
                        className={selectClass}
                      >
                        <option value={2}>Semiannual (2×)</option>
                        <option value={1}>Annual (1×)</option>
                        <option value={4}>Quarterly (4×)</option>
                        <option value={12}>Monthly (12×)</option>
                        <option value={0}>Zero-Coupon (0×)</option>
                      </select>
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label htmlFor="custom-dcc" className={labelClass}>
                        Day-Count Convention
                      </label>
                      <select
                        id="custom-dcc"
                        value={customBond.day_count_convention}
                        onChange={(e) =>
                          setCustomBond((prev) => ({
                            ...prev,
                            day_count_convention: e.target.value as DayCountConvention,
                          }))
                        }
                        className={selectClass}
                      >
                        {(Object.keys(DAY_COUNT_LABELS) as DayCountConvention[]).map((key) => (
                          <option key={key} value={key}>
                            {DAY_COUNT_LABELS[key]}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label htmlFor="custom-comp" className={labelClass}>
                        Compounding
                      </label>
                      <select
                        id="custom-comp"
                        value={customBond.compounding_convention}
                        onChange={(e) =>
                          setCustomBond((prev) => ({
                            ...prev,
                            compounding_convention: e.target.value as CompoundingConvention,
                          }))
                        }
                        className={selectClass}
                      >
                        <option value="PERIODIC">Periodic</option>
                        <option value="ANNUAL">Annual</option>
                        <option value="CONTINUOUS">Continuous</option>
                      </select>
                    </div>
                  </div>

                  <div className="grid grid-cols-3 gap-2.5">
                    <div>
                      <label htmlFor="custom-issue" className={labelClass}>
                        Issue Date
                      </label>
                      <input
                        id="custom-issue"
                        type="date"
                        value={customBond.issue_date}
                        onChange={(e) =>
                          setCustomBond((prev) => ({
                            ...prev,
                            issue_date: e.target.value,
                            dated_date:
                              prev.dated_date === prev.issue_date ? e.target.value : prev.dated_date,
                          }))
                        }
                        className={monoInputClass}
                      />
                    </div>
                    <div>
                      <label htmlFor="custom-dated" className={labelClass}>
                        Dated Date
                      </label>
                      <input
                        id="custom-dated"
                        type="date"
                        value={customBond.dated_date}
                        onChange={(e) =>
                          setCustomBond((prev) => ({ ...prev, dated_date: e.target.value }))
                        }
                        className={monoInputClass}
                      />
                    </div>
                    <div>
                      <label htmlFor="custom-maturity" className={labelClass}>
                        Maturity Date
                      </label>
                      <input
                        id="custom-maturity"
                        type="date"
                        value={customBond.maturity_date}
                        onChange={(e) =>
                          setCustomBond((prev) => ({ ...prev, maturity_date: e.target.value }))
                        }
                        className={monoInputClass}
                      />
                    </div>
                  </div>

                  <button
                    type="button"
                    onClick={() => setShowAdvancedConventions((v) => !v)}
                    className="text-xs font-medium text-blue-400 hover:text-blue-300"
                  >
                    {showAdvancedConventions
                      ? 'Hide Stub & Calendar Conventions'
                      : 'Configure Stub Dates, BDC & Holiday Calendar'}
                  </button>

                  {showAdvancedConventions && (
                    <div className="space-y-3 rounded-md border border-slate-800/80 bg-[#0b1220] p-3.5">
                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <label htmlFor="custom-bdc" className={labelClass}>
                            Business-Day Convention
                          </label>
                          <select
                            id="custom-bdc"
                            value={customBond.business_day_convention}
                            onChange={(e) =>
                              setCustomBond((prev) => ({
                                ...prev,
                                business_day_convention: e.target.value as BusinessDayConvention,
                              }))
                            }
                            className={selectClass}
                          >
                            <option value="UNADJUSTED">Unadjusted</option>
                            <option value="FOLLOWING">Following</option>
                            <option value="MODIFIED_FOLLOWING">Modified Following</option>
                            <option value="PRECEDING">Preceding</option>
                          </select>
                        </div>
                        <div>
                          <label htmlFor="custom-dir" className={labelClass}>
                            Schedule Direction
                          </label>
                          <select
                            id="custom-dir"
                            value={customBond.schedule_direction}
                            onChange={(e) =>
                              setCustomBond((prev) => ({
                                ...prev,
                                schedule_direction: e.target.value as ScheduleDirection,
                              }))
                            }
                            className={selectClass}
                          >
                            <option value="BACKWARD_FROM_MATURITY">Backward from Maturity</option>
                            <option value="FORWARD_FROM_ISSUE">Forward from Issue</option>
                          </select>
                        </div>
                      </div>

                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <label htmlFor="custom-first-cpn" className={labelClass}>
                            First Coupon Date (Optional)
                          </label>
                          <input
                            id="custom-first-cpn"
                            type="date"
                            value={customBond.first_coupon_date}
                            onChange={(e) =>
                              setCustomBond((prev) => ({
                                ...prev,
                                first_coupon_date: e.target.value,
                              }))
                            }
                            className={monoInputClass}
                          />
                        </div>
                        <div>
                          <label htmlFor="custom-last-cpn" className={labelClass}>
                            Last Coupon Date (Optional)
                          </label>
                          <input
                            id="custom-last-cpn"
                            type="date"
                            value={customBond.last_coupon_date}
                            onChange={(e) =>
                              setCustomBond((prev) => ({ ...prev, last_coupon_date: e.target.value }))
                            }
                            className={monoInputClass}
                          />
                        </div>
                      </div>

                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <label htmlFor="custom-cal" className={labelClass}>
                            Holiday Calendar
                          </label>
                          <select
                            id="custom-cal"
                            value={customBond.calendar_id}
                            onChange={(e) =>
                              setCustomBond((prev) => ({ ...prev, calendar_id: e.target.value }))
                            }
                            className={selectClass}
                          >
                            <option value="">Weekends Only (No Calendar)</option>
                            {calendars.map((c) => (
                              <option key={c.id} value={c.id}>
                                {c.code} — {c.name}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div>
                          <label htmlFor="custom-exdiv" className={labelClass}>
                            Ex-Dividend Days
                          </label>
                          <input
                            id="custom-exdiv"
                            type="number"
                            min={0}
                            max={30}
                            value={customBond.ex_dividend_days}
                            onChange={(e) =>
                              setCustomBond((prev) => ({
                                ...prev,
                                ex_dividend_days: Math.max(0, Number(e.target.value) || 0),
                              }))
                            }
                            className={monoInputClass}
                          />
                        </div>
                      </div>

                      <div className="flex flex-wrap gap-5 pt-1 text-xs text-slate-300">
                        <label className="inline-flex items-center gap-2 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={customBond.adjusted_accrual}
                            onChange={(e) =>
                              setCustomBond((prev) => ({
                                ...prev,
                                adjusted_accrual: e.target.checked,
                              }))
                            }
                            className="rounded border-slate-700 bg-slate-900 text-blue-600 focus:ring-blue-500"
                          />
                          Adjusted Accrual
                        </label>
                        <label className="inline-flex items-center gap-2 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={customBond.end_of_month}
                            onChange={(e) =>
                              setCustomBond((prev) => ({ ...prev, end_of_month: e.target.checked }))
                            }
                            className="rounded border-slate-700 bg-slate-900 text-blue-600 focus:ring-blue-500"
                          />
                          End-of-Month Rule
                        </label>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* Market & Settlement Inputs */}
              <div className="space-y-3.5 border-t border-slate-800/80 pt-4">
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="calc-settlement" className={labelClass}>
                      Settlement Date
                    </label>
                    <input
                      id="calc-settlement"
                      type="date"
                      value={settlementDate}
                      onChange={(e) => setSettlementDate(e.target.value)}
                      className={monoInputClass}
                      required
                    />
                  </div>
                  <div>
                    <label htmlFor="calc-bump" className={labelClass}>
                      Risk Bump (bps)
                    </label>
                    <input
                      id="calc-bump"
                      type="text"
                      inputMode="decimal"
                      value={bumpBps}
                      onChange={(e) => setBumpBps(e.target.value)}
                      className={monoInputClass}
                    />
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-1 rounded-md border border-slate-800 bg-[#0b1220] p-1">
                  <button
                    type="button"
                    onClick={() => setDiscountMode('yield')}
                    className={`rounded px-3 py-1.5 text-xs font-medium transition-colors ${
                      discountMode === 'yield'
                        ? 'bg-slate-800 text-slate-100'
                        : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    Flat Market Yield
                  </button>
                  <button
                    type="button"
                    onClick={() => setDiscountMode('curve')}
                    className={`rounded px-3 py-1.5 text-xs font-medium transition-colors ${
                      discountMode === 'curve'
                        ? 'bg-slate-800 text-slate-100'
                        : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    Zero Curve + Spread
                  </button>
                </div>

                {discountMode === 'yield' ? (
                  <div>
                    <div className="flex items-center justify-between">
                      <label htmlFor="calc-yield" className={labelClass}>
                        Market Yield (%)
                      </label>
                      <span className="font-mono text-[11px] tabular-nums text-slate-500">
                        Decimal: {percentToDecimal(marketYieldPct) ?? '—'}
                      </span>
                    </div>
                    <input
                      id="calc-yield"
                      type="text"
                      inputMode="decimal"
                      value={marketYieldPct}
                      onChange={(e) => setMarketYieldPct(e.target.value)}
                      className={monoInputClass}
                      placeholder="7.15"
                    />
                  </div>
                ) : (
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <div className="sm:col-span-2">
                      <label htmlFor="calc-curve" className={labelClass}>
                        Market Curve Snapshot
                      </label>
                      <select
                        id="calc-curve"
                        value={selectedSnapshotId}
                        onChange={(e) => setSelectedSnapshotId(e.target.value)}
                        className={selectClass}
                      >
                        {snapshots.length === 0 && <option value="">No curves available</option>}
                        {snapshots.map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.name} ({s.as_of_date})
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label htmlFor="calc-spread" className={labelClass}>
                        Spread (bps)
                      </label>
                      <input
                        id="calc-spread"
                        type="text"
                        inputMode="decimal"
                        value={spreadBps}
                        onChange={(e) => setSpreadBps(e.target.value)}
                        className={monoInputClass}
                      />
                    </div>
                  </div>
                )}

                <div className="flex flex-wrap gap-5 pt-1 text-xs text-slate-300">
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={allowNegativeYields}
                      onChange={(e) => setAllowNegativeYields(e.target.checked)}
                      className="rounded border-slate-700 bg-slate-900 text-blue-600 focus:ring-blue-500"
                    />
                    Allow Negative Yields
                  </label>
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={persistAudit}
                      onChange={(e) => setPersistAudit(e.target.checked)}
                      className="rounded border-slate-700 bg-slate-900 text-blue-600 focus:ring-blue-500"
                    />
                    Log to Audit History
                  </label>
                </div>
              </div>

              <button type="submit" disabled={calculating} className={`${primaryBtnClass} w-full`}>
                <Calculator className="h-4 w-4" />
                {calculating ? 'Calculating Valuation...' : 'Calculate Bond Price'}
              </button>
            </form>
          </Panel>
        </div>

        {/* Right: Pricing Output & Cash-Flow PV Schedule */}
        <div className="xl:col-span-7 space-y-6">
          {!result ? (
            <Panel title="Valuation Output" subtitle="Clean price, dirty price, accrued interest, and discounted cash flows">
              <EmptyState
                title="Ready to price instrument"
                description="Configure a registered bond or custom term sheet, specify settlement date and market yield, then run Calculate Bond Price."
              />
            </Panel>
          ) : (
            <>
              {/* Primary Valuation Strip */}
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <div className="rounded-lg border border-slate-800/90 bg-[#111827] p-4">
                  <p className="text-xs font-medium text-slate-400">Clean Price</p>
                  <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-100">
                    {formatNumber(result.clean_price, 6)}
                  </p>
                  <p className="mt-1 font-mono text-xs tabular-nums text-slate-400">
                    {formatNumber(result.clean_price_per_100, 4)} per 100 par
                  </p>
                </div>

                <div className="rounded-lg border border-slate-800/90 bg-[#111827] p-4">
                  <p className="text-xs font-medium text-slate-400">Dirty Price (Full)</p>
                  <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-blue-400">
                    {formatNumber(result.dirty_price, 6)}
                  </p>
                  <p className="mt-1 font-mono text-xs tabular-nums text-slate-400">
                    {formatNumber(result.dirty_price_per_100, 4)} per 100 par
                  </p>
                </div>

                <div className="rounded-lg border border-slate-800/90 bg-[#111827] p-4">
                  <p className="text-xs font-medium text-slate-400">Accrued Interest</p>
                  <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-100">
                    {formatNumber(result.accrued_interest, 6)}
                  </p>
                  <p className="mt-1 font-mono text-xs tabular-nums text-slate-400">
                    {formatNumber(result.accrued_interest_per_100, 4)} per 100 par
                  </p>
                </div>
              </div>

              {/* Risk & Provenance Panel */}
              <Panel
                title="Risk Summary & Audit Metadata"
                subtitle={`Settlement ${result.settlement_date} · Engine v${result.engine_version}`}
                action={
                  sourceMode === 'registered' && selectedBondId ? (
                    <button
                      type="button"
                      onClick={() => onNavigate('analytics', selectedBondId)}
                      className={secondaryBtnClass}
                    >
                      Open in Analytics
                    </button>
                  ) : undefined
                }
              >
                <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
                  <div>
                    <p className="text-xs text-slate-400">Implied YTM</p>
                    <p className="mt-1 font-mono text-base font-semibold tabular-nums text-slate-100">
                      {formatPercent(result.ytm, 4)}
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-slate-400">Macaulay Dur.</p>
                    <p className="mt-1 font-mono text-base font-semibold tabular-nums text-slate-100">
                      {formatNumber(result.risk_metrics.macaulay_duration, 4)}
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-slate-400">Modified Dur.</p>
                    <p className="mt-1 font-mono text-base font-semibold tabular-nums text-slate-100">
                      {formatNumber(result.risk_metrics.modified_duration, 4)}
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-slate-400">Convexity</p>
                    <p className="mt-1 font-mono text-base font-semibold tabular-nums text-slate-100">
                      {formatNumber(result.risk_metrics.convexity, 4)}
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-slate-400">DV01</p>
                    <p className="mt-1 font-mono text-base font-semibold tabular-nums text-slate-100">
                      {formatNumber(result.risk_metrics.dv01, 6)}
                    </p>
                  </div>
                </div>

                <div className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-slate-800/80 pt-3.5 text-xs text-slate-400">
                  <span>
                    Compute Time:{' '}
                    <strong className="font-mono font-medium tabular-nums text-slate-200">
                      {formatNumber(result.compute_time_ms, 2)} ms
                    </strong>
                  </span>
                  <span>
                    Input Hash:{' '}
                    <strong className="font-mono font-medium text-slate-200">
                      {result.input_hash.slice(0, 14)}
                    </strong>
                  </span>
                  {result.run_id && (
                    <span>
                      Audit Run:{' '}
                      <strong className="font-mono font-medium text-slate-200">
                        {result.run_id.slice(0, 8)}
                      </strong>
                    </span>
                  )}
                </div>
              </Panel>

              {/* Discounted Cash-Flow Schedule */}
              <Panel
                title={`Discounted Cash-Flow Schedule (${result.cashflows.length} periods)`}
                subtitle="Per-period accrual fractions, coupon & principal amounts, discount factors, and present values"
                action={
                  <button
                    type="button"
                    onClick={handleExportScheduleCsv}
                    className={secondaryBtnClass}
                  >
                    <Download className="h-3.5 w-3.5" />
                    Export CSV
                  </button>
                }
              >
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-slate-800 text-[11px] font-medium uppercase tracking-wider text-slate-400">
                        <th className="pb-2.5 pr-3">#</th>
                        <th className="pb-2.5 pr-3">Payment Date</th>
                        <th className="pb-2.5 pr-3 text-right">Days</th>
                        <th className="pb-2.5 pr-3 text-right">DCF</th>
                        <th className="pb-2.5 pr-3 text-right">Coupon</th>
                        <th className="pb-2.5 pr-3 text-right">Principal</th>
                        <th className="pb-2.5 pr-3 text-right">Total CF</th>
                        <th className="pb-2.5 pr-3 text-right">DF</th>
                        <th className="pb-2.5 text-right">Present Value</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/70 font-mono tabular-nums">
                      {result.cashflows.map((cf) => (
                        <tr
                          key={cf.sequence_no}
                          className={
                            cf.is_ex_dividend_excluded
                              ? 'text-slate-500'
                              : 'text-slate-200 hover:bg-slate-800/35'
                          }
                        >
                          <td className="py-2 pr-3 text-slate-400">
                            {cf.sequence_no}
                            {cf.is_stub && (
                              <span className="ml-1 font-sans text-[10px] font-medium text-amber-400">
                                STUB
                              </span>
                            )}
                          </td>
                          <td className="py-2 pr-3">{cf.payment_date}</td>
                          <td className="py-2 pr-3 text-right text-slate-400">{cf.accrual_days}</td>
                          <td className="py-2 pr-3 text-right text-slate-400">
                            {formatNumber(cf.day_count_fraction, 6)}
                          </td>
                          <td className="py-2 pr-3 text-right">{formatNumber(cf.coupon_amount, 4)}</td>
                          <td className="py-2 pr-3 text-right">
                            {formatNumber(cf.principal_amount, 2)}
                          </td>
                          <td className="py-2 pr-3 text-right font-medium text-slate-100">
                            {formatNumber(cf.total_cashflow, 4)}
                          </td>
                          <td className="py-2 pr-3 text-right text-slate-400">
                            {cf.discount_factor ? formatNumber(cf.discount_factor, 6) : '—'}
                          </td>
                          <td className="py-2 text-right font-medium text-blue-400">
                            {cf.present_value ? formatNumber(cf.present_value, 6) : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                    {totalPv !== null && (
                      <tfoot>
                        <tr className="border-t border-slate-700/80 font-mono text-xs font-semibold tabular-nums text-slate-100">
                          <td colSpan={8} className="pt-3 pr-3 text-right font-sans text-slate-400">
                            Sum of Present Values (Dirty Price)
                          </td>
                          <td className="pt-3 text-right text-blue-400">
                            {formatNumber(totalPv, 6)}
                          </td>
                        </tr>
                      </tfoot>
                    )}
                  </table>
                </div>
              </Panel>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
