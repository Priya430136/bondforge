import { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Download, Plus, RefreshCw, Save, SlidersHorizontal, Trash2 } from 'lucide-react';
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api, BondForgeApiError, buildBondPayload } from '../api/client';
import type {
  ApiErrorInfo,
  BondFormState,
  ElasticityConfig,
  ElasticityModelType,
  ElasticityResponse,
  ElasticitySpecPayload,
  NegativeQuantityPolicy,
  PiecewiseRegime,
  PriceBasis,
  RegisteredBond,
} from '../api/types';
import { ErrorBanner } from '../components/ErrorBanner';
import {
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

const DEFAULT_BOND: BondFormState = {
  name: '10Y Issuance Benchmark',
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

export function ElasticityPage() {
  const [bonds, setBonds] = useState<RegisteredBond[]>([]);
  const [loadingBonds, setLoadingBonds] = useState<boolean>(true);
  const [sourceMode, setSourceMode] = useState<'registered' | 'custom'>('custom');
  const [selectedBondId, setSelectedBondId] = useState<string>('');
  const [customBond, setCustomBond] = useState<BondFormState>(DEFAULT_BOND);
  const [couponPct, setCouponPct] = useState<string>('7.25');

  const [settlementDate, setSettlementDate] = useState<string>('2026-06-15');
  const [baseYieldPct, setBaseYieldPct] = useState<string>('7.25');
  const [shockListText, setShockListText] = useState<string>('-150,-100,-50,-25,0,25,50,100,150');

  // Demand model parameters
  const [modelType, setModelType] = useState<ElasticityModelType>('CONSTANT_ELASTICITY');
  const [priceBasis, setPriceBasis] = useState<PriceBasis>('CLEAN');
  const [basePrice, setBasePrice] = useState<string>('1000');
  const [baseQuantity, setBaseQuantity] = useState<string>('500000');
  const [elasticityCoeff, setElasticityCoeff] = useState<string>('-1.50');
  const [negativePolicy, setNegativePolicy] = useState<NegativeQuantityPolicy>('CLAMP_ZERO');
  const [calibrationNote, setCalibrationNote] = useState<string>(
    'Hypothetical scenario configuration (not calibrated to live auction orderbook).',
  );
  const [regimes, setRegimes] = useState<PiecewiseRegime[]>([
    { min_price: '0', max_price: '980', elasticity: '-1.10' },
    { min_price: '980', max_price: '1020', elasticity: '-1.65' },
    { min_price: '1020', max_price: null, elasticity: '-2.35' },
  ]);
  const [elasticityConfigs, setElasticityConfigs] = useState<ElasticityConfig[]>([]);
  const [loadingConfigs, setLoadingConfigs] = useState(false);
  const [savingConfig, setSavingConfig] = useState(false);
  const [selectedConfigId, setSelectedConfigId] = useState('');
  const [configName, setConfigName] = useState('');

  const [syncingBasePrice, setSyncingBasePrice] = useState<boolean>(false);
  const [running, setRunning] = useState<boolean>(false);
  const [result, setResult] = useState<ElasticityResponse | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<ApiErrorInfo | null>(null);

  const loadBonds = useCallback(async () => {
    setLoadingBonds(true);
    try {
      const res = await api.listBonds({ limit: 100, offset: 0 });
      setBonds(res.items);
      if (res.items.length > 0 && !selectedBondId && sourceMode === 'registered') {
        setSelectedBondId(res.items[0].id);
      }
    } catch (err) {
      if (err instanceof BondForgeApiError) setApiError(err.info);
    } finally {
      setLoadingBonds(false);
    }
  }, [selectedBondId, sourceMode]);

  useEffect(() => {
    void loadBonds();
  }, [loadBonds]);

  const loadConfigs = useCallback(async () => {
    setLoadingConfigs(true);
    try {
      const response = await api.listElasticityConfigs(100, 0);
      setElasticityConfigs(response.items);
    } catch (err) {
      if (err instanceof BondForgeApiError) setApiError(err.info);
      else setApiError({ code: 'CONFIG_LOAD_ERROR', message: 'Failed to load saved elasticity configurations.' });
    } finally {
      setLoadingConfigs(false);
    }
  }, []);

  useEffect(() => {
    void loadConfigs();
  }, [loadConfigs]);

  const currentElasticitySpec = (): ElasticitySpecPayload => ({
    model_type: modelType,
    price_basis: priceBasis,
    base_price: basePrice.trim(),
    base_quantity: baseQuantity.trim(),
    elasticity_coefficient: modelType === 'PIECEWISE' ? null : elasticityCoeff.trim(),
    piecewise_regimes: modelType === 'PIECEWISE' ? regimes : [],
    negative_quantity_policy: negativePolicy,
    is_calibrated_market_data: false,
    calibration_note: calibrationNote.trim(),
  });

  const handleSelectConfig = async (configId: string) => {
    setSelectedConfigId(configId);
    if (!configId) {
      setConfigName('');
      return;
    }
    setApiError(null);
    try {
      const config = await api.getElasticityConfig(configId);
      const spec = config.elasticity_spec;
      setConfigName(config.name);
      setModelType(spec.model_type);
      setPriceBasis(spec.price_basis);
      setBasePrice(spec.base_price);
      setBaseQuantity(spec.base_quantity);
      setElasticityCoeff(spec.elasticity_coefficient ?? '');
      setNegativePolicy(spec.negative_quantity_policy);
      setCalibrationNote(spec.calibration_note ?? '');
      setRegimes(spec.piecewise_regimes ?? []);
    } catch (err) {
      if (err instanceof BondForgeApiError) setApiError(err.info);
      else setApiError({ code: 'CONFIG_LOAD_ERROR', message: 'Failed to retrieve selected configuration.' });
    }
  };

  const handleSaveConfig = async () => {
    setApiError(null);
    if (configName.trim().length < 2) {
      setValidationError('Saved configuration name must contain at least two characters.');
      return;
    }
    setSavingConfig(true);
    try {
      const config = await api.createElasticityConfig({
        name: configName.trim(),
        elasticity_spec: currentElasticitySpec(),
      });
      setSelectedConfigId(config.id);
      setConfigName(config.name);
      await loadConfigs();
    } catch (err) {
      if (err instanceof BondForgeApiError) setApiError(err.info);
      else setApiError({ code: 'CONFIG_SAVE_ERROR', message: 'Failed to save elasticity configuration.' });
    } finally {
      setSavingConfig(false);
    }
  };

  const handleUpdateConfig = async () => {
    if (!selectedConfigId) return;
    setApiError(null);
    setSavingConfig(true);
    try {
      const config = await api.updateElasticityConfig(selectedConfigId, {
        name: configName.trim(),
        elasticity_spec: currentElasticitySpec(),
      });
      setConfigName(config.name);
      await loadConfigs();
    } catch (err) {
      if (err instanceof BondForgeApiError) setApiError(err.info);
      else setApiError({ code: 'CONFIG_UPDATE_ERROR', message: 'Failed to update elasticity configuration.' });
    } finally {
      setSavingConfig(false);
    }
  };

  const handleDeleteConfig = async () => {
    if (!selectedConfigId || !window.confirm(`Delete "${configName}"?`)) return;
    setApiError(null);
    setSavingConfig(true);
    try {
      await api.deleteElasticityConfig(selectedConfigId);
      setSelectedConfigId('');
      setConfigName('');
      await loadConfigs();
    } catch (err) {
      if (err instanceof BondForgeApiError) setApiError(err.info);
      else setApiError({ code: 'CONFIG_DELETE_ERROR', message: 'Failed to delete elasticity configuration.' });
    } finally {
      setSavingConfig(false);
    }
  };

  const getInstrumentPayload = ():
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
      setValidationError('Coupon rate must be a non-negative percentage.');
      return null;
    }
    return {
      bond: buildBondPayload({
        ...customBond,
        coupon_rate: cpn,
      }),
    };
  };

  const handleSyncBasePrice = async () => {
    setValidationError(null);
    setApiError(null);
    const ref = getInstrumentPayload();
    if (!ref) return;
    const baseYieldDec = percentToDecimal(baseYieldPct);
    if (baseYieldDec === null) {
      setValidationError('Enter a valid base yield (%) before syncing base price.');
      return;
    }
    setSyncingBasePrice(true);
    try {
      const val = await api.calculatePrice({
        ...ref,
        settlement_date: settlementDate,
        flat_yield: baseYieldDec,
        include_schedule: false,
        persist: false,
      });
      setBasePrice(priceBasis === 'CLEAN' ? val.clean_price : val.dirty_price);
    } catch (err) {
      if (err instanceof BondForgeApiError) setApiError(err.info);
    } finally {
      setSyncingBasePrice(false);
    }
  };

  const handleSimulate = async (e: React.FormEvent) => {
    e.preventDefault();
    setValidationError(null);
    setApiError(null);

    const ref = getInstrumentPayload();
    if (!ref) return;

    const baseYieldDec = percentToDecimal(baseYieldPct);
    if (baseYieldDec === null) {
      setValidationError('Enter a valid base yield (%).');
      return;
    }

    const shocks = shockListText
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    if (shocks.length === 0 || shocks.some((s) => !Number.isFinite(Number(s)))) {
      setValidationError('Enter comma-separated numeric yield shocks in basis points.');
      return;
    }

    if (!Number.isFinite(Number(basePrice)) || Number(basePrice) <= 0) {
      setValidationError('Base reference price must be strictly positive.');
      return;
    }
    if (!Number.isFinite(Number(baseQuantity)) || Number(baseQuantity) <= 0) {
      setValidationError('Base demand quantity must be strictly positive.');
      return;
    }
    if (modelType !== 'PIECEWISE' && !Number.isFinite(Number(elasticityCoeff))) {
      setValidationError('Elasticity coefficient must be a valid number.');
      return;
    }

    setRunning(true);
    try {
      const res = await api.calculateElasticity({
        ...ref,
        settlement_date: settlementDate,
        base_yield: baseYieldDec,
        shock_bps: shocks,
        elasticity_spec: currentElasticitySpec(),
        persist: true,
      });
      setResult(res);
    } catch (err) {
      if (err instanceof BondForgeApiError) {
        setApiError(err.info);
      } else {
        setApiError({ code: 'ELASTICITY_ERROR', message: 'Demand elasticity simulation failed.' });
      }
    } finally {
      setRunning(false);
    }
  };

  const chartData = useMemo(() => {
    if (!result) return [];
    return [...result.scenarios]
      .sort((a, b) => Number(a.evaluated_price) - Number(b.evaluated_price))
      .map((s) => ({
        price: Number(Number(s.evaluated_price).toFixed(2)),
        shockBps: Number(s.shock_bps),
        quantity: Number(s.projected_quantity),
        issuanceValueM: Number((Number(s.issuance_value) / 1_000_000).toFixed(3)),
      }));
  }, [result]);

  const handleExportCsv = () => {
    if (!result) return;
    const headers = [
      'simulation_flag',
      'shock_bps',
      'shocked_yield',
      'evaluated_price',
      'projected_quantity',
      'quantity_delta',
      'quantity_pct_change',
      'issuance_value',
      'revenue_delta',
      'point_elasticity',
      'yield_elasticity_of_demand',
    ];
    const csvRows = result.scenarios.map((s) =>
      [
        'SIMULATED_ASSUMPTION_MODEL',
        s.shock_bps,
        s.shocked_yield,
        s.evaluated_price,
        s.projected_quantity,
        s.quantity_delta,
        s.quantity_pct_change,
        s.issuance_value,
        s.revenue_delta,
        s.point_elasticity,
        s.yield_elasticity_of_demand,
      ]
        .map(sanitizeCsvCell)
        .join(','),
    );
    const blob = new Blob([[headers.join(','), ...csvRows].join('\n')], {
      type: 'text/csv;charset=utf-8;',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `bondforge-simulated-elasticity-${settlementDate}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      {/* Explicit Simulation Notice */}
      <div className="flex items-start gap-3 rounded-lg border border-amber-500/35 bg-amber-950/25 px-4 py-3 text-xs text-amber-200">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
        <div className="space-y-0.5">
          <p className="font-semibold text-amber-100">
            Simulated Demand-Response Model (Separated from Deterministic Bond Valuation)
          </p>
          <p className="text-amber-200/85">
            Bond prices below are calculated deterministically by the valuation engine. Projected demand quantities,
            issuance values, and yield elasticities are analytical simulations driven solely by your configured
            elasticity parameters and do not represent calibrated empirical market behavior.
          </p>
        </div>
      </div>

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
        {/* Left: Demand & Bond Configuration */}
        <div className="xl:col-span-5">
          <Panel
            title="Demand Elasticity Configuration"
            subtitle="Configure bond valuation basis and explicit demand-response assumptions"
            action={
              <button
                type="button"
                onClick={() => void loadBonds()}
                disabled={loadingBonds}
                className={secondaryBtnClass}
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loadingBonds ? 'animate-spin' : ''}`} />
                Sync
              </button>
            }
          >
            <form onSubmit={handleSimulate} className="space-y-4">
              <div className="space-y-2 rounded-md border border-slate-800 bg-[#0b1220] p-3">
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_auto]">
                  <label htmlFor="saved-elasticity-config" className={labelClass}>
                    Saved Configuration
                    <select
                      id="saved-elasticity-config"
                      value={selectedConfigId}
                      onChange={(event) => void handleSelectConfig(event.target.value)}
                      className={`${selectClass} mt-1`}
                      disabled={loadingConfigs}
                    >
                      <option value="">
                        {loadingConfigs ? 'Loading configurations…' : 'Use current settings'}
                      </option>
                      {elasticityConfigs.map((config) => (
                        <option key={config.id} value={config.id}>{config.name}</option>
                      ))}
                    </select>
                  </label>
                  <button
                    type="button"
                    onClick={() => void loadConfigs()}
                    className={`${secondaryBtnClass} self-end`}
                    disabled={loadingConfigs}
                    aria-label="Refresh saved elasticity configurations"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${loadingConfigs ? 'animate-spin' : ''}`} />
                  </button>
                </div>
                <label htmlFor="elasticity-config-name" className={labelClass}>
                  Configuration Name
                  <input
                    id="elasticity-config-name"
                    value={configName}
                    onChange={(event) => setConfigName(event.target.value)}
                    className={`${inputClass} mt-1`}
                    maxLength={128}
                  />
                </label>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => void handleSaveConfig()}
                    disabled={savingConfig}
                    className={secondaryBtnClass}
                  >
                    <Save className="h-3.5 w-3.5" />
                    Save as New
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleUpdateConfig()}
                    disabled={savingConfig || !selectedConfigId}
                    className={secondaryBtnClass}
                  >
                    Update Selected
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDeleteConfig()}
                    disabled={savingConfig || !selectedConfigId}
                    className="inline-flex items-center gap-2 rounded-md border border-rose-900/70 px-4 py-2 text-sm text-rose-300 hover:bg-rose-950/30 disabled:opacity-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Delete Selected
                  </button>
                </div>
              </div>

              {/* Bond source toggle */}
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
                  Custom Bond
                </button>
              </div>

              {sourceMode === 'registered' ? (
                <div>
                  <label htmlFor="el-bond-select" className={labelClass}>
                    Registered Instrument
                  </label>
                  <select
                    id="el-bond-select"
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
                        {FREQUENCY_LABELS[b.coupon_frequency]}
                      </option>
                    ))}
                  </select>
                </div>
              ) : (
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="el-face" className={labelClass}>
                      Face Value
                    </label>
                    <input
                      id="el-face"
                      type="text"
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
                    <label htmlFor="el-cpn" className={labelClass}>
                      Coupon Rate (%)
                    </label>
                    <input
                      id="el-cpn"
                      type="text"
                      value={couponPct}
                      onChange={(e) => setCouponPct(e.target.value)}
                      className={monoInputClass}
                    />
                  </div>
                  <div>
                    <label htmlFor="el-dated" className={labelClass}>
                      Dated Date
                    </label>
                    <input
                      id="el-dated"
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
                    <label htmlFor="el-mat" className={labelClass}>
                      Maturity Date
                    </label>
                    <input
                      id="el-mat"
                      type="date"
                      value={customBond.maturity_date}
                      onChange={(e) => setCustomBond((p) => ({ ...p, maturity_date: e.target.value }))}
                      className={monoInputClass}
                    />
                  </div>
                </div>
              )}

              <div className="grid grid-cols-2 gap-3 border-t border-slate-800/80 pt-3.5">
                <div>
                  <label htmlFor="el-settlement" className={labelClass}>
                    Settlement Date
                  </label>
                  <input
                    id="el-settlement"
                    type="date"
                    value={settlementDate}
                    onChange={(e) => setSettlementDate(e.target.value)}
                    className={monoInputClass}
                  />
                </div>
                <div>
                  <label htmlFor="el-yield" className={labelClass}>
                    Base Market Yield (%)
                  </label>
                  <input
                    id="el-yield"
                    type="text"
                    value={baseYieldPct}
                    onChange={(e) => setBaseYieldPct(e.target.value)}
                    className={monoInputClass}
                  />
                </div>
              </div>

              <div>
                <label htmlFor="el-shocks" className={labelClass}>
                  Yield Shock Scenarios (bps, comma-separated)
                </label>
                <input
                  id="el-shocks"
                  type="text"
                  value={shockListText}
                  onChange={(e) => setShockListText(e.target.value)}
                  className={monoInputClass}
                />
              </div>

              <div className="space-y-3 border-t border-slate-800/80 pt-3.5">
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="el-model" className={labelClass}>
                      Demand Model
                    </label>
                    <select
                      id="el-model"
                      value={modelType}
                      onChange={(e) => setModelType(e.target.value as ElasticityModelType)}
                      className={selectClass}
                    >
                      <option value="CONSTANT_ELASTICITY">Constant Elasticity (Isoelastic)</option>
                      <option value="LINEAR">Linear Demand</option>
                      <option value="PIECEWISE">Piecewise Price Regimes</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="el-basis" className={labelClass}>
                      Evaluated Price Basis
                    </label>
                    <select
                      id="el-basis"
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
                    <div className="flex items-center justify-between">
                      <label htmlFor="el-base-price" className={labelClass}>
                        Reference Base Price (P₀)
                      </label>
                      <button
                        type="button"
                        onClick={() => void handleSyncBasePrice()}
                        disabled={syncingBasePrice}
                        className="mb-1 text-[11px] font-medium text-blue-400 hover:text-blue-300"
                      >
                        {syncingBasePrice ? 'Syncing...' : 'Sync Valuation'}
                      </button>
                    </div>
                    <input
                      id="el-base-price"
                      type="text"
                      value={basePrice}
                      onChange={(e) => setBasePrice(e.target.value)}
                      className={monoInputClass}
                    />
                  </div>
                  <div>
                    <label htmlFor="el-base-qty" className={labelClass}>
                      Reference Quantity (Q₀)
                    </label>
                    <input
                      id="el-base-qty"
                      type="text"
                      value={baseQuantity}
                      onChange={(e) => setBaseQuantity(e.target.value)}
                      className={monoInputClass}
                    />
                  </div>
                </div>

                {modelType !== 'PIECEWISE' ? (
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label htmlFor="el-coeff" className={labelClass}>
                        Elasticity Coefficient (ε)
                      </label>
                      <input
                        id="el-coeff"
                        type="text"
                        value={elasticityCoeff}
                        onChange={(e) => setElasticityCoeff(e.target.value)}
                        className={monoInputClass}
                        placeholder="-1.50"
                      />
                    </div>
                    <div>
                      <label htmlFor="el-neg-policy" className={labelClass}>
                        Negative Qty Policy
                      </label>
                      <select
                        id="el-neg-policy"
                        value={negativePolicy}
                        onChange={(e) =>
                          setNegativePolicy(e.target.value as NegativeQuantityPolicy)
                        }
                        className={selectClass}
                      >
                        <option value="CLAMP_ZERO">Clamp at Zero</option>
                        <option value="REJECT_NEGATIVE">Reject Negative</option>
                      </select>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-2 rounded-md border border-slate-800 bg-[#0b1220] p-3">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-medium text-slate-300">
                        Piecewise Price Regimes
                      </span>
                      <button
                        type="button"
                        onClick={() =>
                          setRegimes((prev) => [
                            ...prev,
                            { min_price: '1050', max_price: null, elasticity: '-2.50' },
                          ])
                        }
                        className="inline-flex items-center gap-1 text-xs text-blue-400 hover:text-blue-300"
                      >
                        <Plus className="h-3 w-3" />
                        Add Regime
                      </button>
                    </div>
                    {regimes.map((r, i) => (
                      <div key={i} className="grid grid-cols-7 gap-2 items-center">
                        <input
                          type="text"
                          value={r.min_price}
                          onChange={(e) =>
                            setRegimes((prev) =>
                              prev.map((item, idx) =>
                                idx === i ? { ...item, min_price: e.target.value } : item,
                              ),
                            )
                          }
                          placeholder="Min P"
                          className={`${monoInputClass} col-span-2 py-1 text-xs`}
                        />
                        <input
                          type="text"
                          value={r.max_price ?? ''}
                          onChange={(e) =>
                            setRegimes((prev) =>
                              prev.map((item, idx) =>
                                idx === i
                                  ? { ...item, max_price: e.target.value.trim() || null }
                                  : item,
                              ),
                            )
                          }
                          placeholder="Max P (∞)"
                          className={`${monoInputClass} col-span-2 py-1 text-xs`}
                        />
                        <input
                          type="text"
                          value={r.elasticity}
                          onChange={(e) =>
                            setRegimes((prev) =>
                              prev.map((item, idx) =>
                                idx === i ? { ...item, elasticity: e.target.value } : item,
                              ),
                            )
                          }
                          placeholder="ε"
                          className={`${monoInputClass} col-span-2 py-1 text-xs`}
                        />
                        <button
                          type="button"
                          onClick={() => setRegimes((prev) => prev.filter((_, idx) => idx !== i))}
                          disabled={regimes.length <= 1}
                          className="justify-self-end text-slate-500 hover:text-rose-400 disabled:opacity-30"
                          aria-label="Remove regime"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                <div>
                  <label htmlFor="el-note" className={labelClass}>
                    Assumption Note (Recorded in Output)
                  </label>
                  <input
                    id="el-note"
                    type="text"
                    value={calibrationNote}
                    onChange={(e) => setCalibrationNote(e.target.value)}
                    className={inputClass}
                  />
                </div>
              </div>

              <button type="submit" disabled={running} className={`${primaryBtnClass} w-full`}>
                <SlidersHorizontal className="h-4 w-4" />
                {running ? 'Running Elasticity Simulation...' : 'Run Demand Elasticity Simulation'}
              </button>
            </form>
          </Panel>
        </div>

        {/* Right: Elasticity Chart & Scenario Table */}
        <div className="xl:col-span-7 space-y-6">
          <Panel
            title="Simulated Price-Demand Curve"
            subtitle="Simulated demand quantity and gross issuance value across deterministic bond valuation scenarios"
            action={
              result ? (
                <button type="button" onClick={handleExportCsv} className={secondaryBtnClass}>
                  <Download className="h-3.5 w-3.5" />
                  Export CSV
                </button>
              ) : undefined
            }
          >
            {!result || chartData.length === 0 ? (
              <EmptyState
                title="No elasticity scenarios simulated"
                description="Configure bond inputs and demand model assumptions on the left, then execute the simulation to inspect price-demand response."
              />
            ) : (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-800 bg-[#0b1220] px-3.5 py-2 text-xs">
                  <span className="font-medium text-amber-300">
                    SIMULATED OUTPUT · Uncalibrated Assumption Model
                  </span>
                  <span className="font-mono text-slate-400">
                    Base Clean: {formatNumber(result.base_valuation.clean_price, 4)} · Mod. Dur:{' '}
                    {formatNumber(result.base_valuation.risk_metrics.modified_duration, 4)}
                  </span>
                </div>

                <div className="h-76 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <ComposedChart
                      data={chartData}
                      margin={{ top: 10, right: 16, left: 6, bottom: 10 }}
                    >
                      <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" vertical={false} />
                      <XAxis
                        dataKey="price"
                        stroke="#64748b"
                        tick={{ fill: '#94a3b8', fontSize: 11, fontFamily: 'IBM Plex Mono' }}
                        label={{
                          value: `Evaluated Bond ${priceBasis} Price`,
                          position: 'insideBottom',
                          offset: -6,
                          fill: '#94a3b8',
                          fontSize: 11,
                        }}
                      />
                      <YAxis
                        yAxisId="qty"
                        stroke="#64748b"
                        tick={{ fill: '#94a3b8', fontSize: 11, fontFamily: 'IBM Plex Mono' }}
                        tickFormatter={(v: number) => `${(v / 1000).toFixed(0)}k`}
                      />
                      <YAxis
                        yAxisId="rev"
                        orientation="right"
                        stroke="#64748b"
                        tick={{ fill: '#94a3b8', fontSize: 11, fontFamily: 'IBM Plex Mono' }}
                        tickFormatter={(v: number) => `${v.toFixed(0)}M`}
                      />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: '#0f172a',
                          border: '1px solid #334155',
                          borderRadius: '6px',
                          fontSize: '12px',
                          color: '#f1f5f9',
                        }}
                        labelFormatter={(label: unknown) =>
                          `Bond ${priceBasis} Price: ${formatNumber(Number(label), 2)}`
                        }
                        formatter={(val: unknown, name: unknown) => [
                          formatNumber(Number(val), 2),
                          String(name),
                        ]}
                      />
                      <Legend wrapperStyle={{ fontSize: '12px', paddingTop: '8px' }} />
                      <Bar
                        yAxisId="rev"
                        dataKey="issuanceValueM"
                        name="Simulated Issuance Value (M)"
                        fill="#1e3a5f"
                        radius={[3, 3, 0, 0]}
                        maxBarSize={28}
                      />
                      <Line
                        yAxisId="qty"
                        type="monotone"
                        dataKey="quantity"
                        name="Simulated Demand Qty"
                        stroke="#3b82f6"
                        strokeWidth={2.5}
                        dot={{ r: 3.5, fill: '#3b82f6' }}
                      />
                    </ComposedChart>
                  </ResponsiveContainer>
                </div>

                <p className="text-[11px] leading-relaxed text-slate-400">
                  {result.model_disclaimer}
                </p>
              </div>
            )}
          </Panel>

          {result && (
            <Panel
              title="Simulated Price & Demand Scenarios"
              subtitle="Cross-elasticity mapping yield shocks to bond price and assumed investor demand"
            >
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-[11px] font-medium uppercase tracking-wider text-slate-400">
                      <th className="pb-2.5 pr-3">Shock</th>
                      <th className="pb-2.5 pr-3 text-right">Yield</th>
                      <th className="pb-2.5 pr-3 text-right">Eval. Price</th>
                      <th className="pb-2.5 pr-3 text-right">Sim. Quantity</th>
                      <th className="pb-2.5 pr-3 text-right">Qty % Δ</th>
                      <th className="pb-2.5 pr-3 text-right">Issuance Value</th>
                      <th className="pb-2.5 pr-3 text-right">Point ε</th>
                      <th className="pb-2.5 text-right">Yield Elast.</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70 font-mono tabular-nums">
                    {result.scenarios.map((s) => {
                      const pctNum = Number(s.quantity_pct_change);
                      return (
                        <tr
                          key={s.shock_bps}
                          className={
                            Number(s.shock_bps) === 0
                              ? 'bg-blue-950/25 text-slate-100'
                              : 'text-slate-200 hover:bg-slate-800/35'
                          }
                        >
                          <td className="py-2 pr-3 font-medium">
                            {Number(s.shock_bps) > 0 ? `+${s.shock_bps}` : s.shock_bps} bps
                          </td>
                          <td className="py-2 pr-3 text-right">{formatPercent(s.shocked_yield, 2)}</td>
                          <td className="py-2 pr-3 text-right">{formatNumber(s.evaluated_price, 4)}</td>
                          <td className="py-2 pr-3 text-right font-medium text-blue-400">
                            {formatNumber(s.projected_quantity, 2)}
                          </td>
                          <td
                            className={`py-2 pr-3 text-right ${
                              pctNum > 0
                                ? 'text-emerald-400'
                                : pctNum < 0
                                  ? 'text-rose-400'
                                  : 'text-slate-400'
                            }`}
                          >
                            {pctNum > 0 ? '+' : ''}
                            {formatPercent(s.quantity_pct_change, 2)}
                          </td>
                          <td className="py-2 pr-3 text-right">
                            {formatNumber(s.issuance_value, 2)}
                          </td>
                          <td className="py-2 pr-3 text-right text-slate-400">
                            {formatNumber(s.point_elasticity, 3)}
                          </td>
                          <td className="py-2 text-right text-slate-300">
                            {formatNumber(s.yield_elasticity_of_demand, 3)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Panel>
          )}
        </div>
      </div>
    </div>
  );
}
