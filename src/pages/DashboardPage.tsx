import { useCallback, useEffect, useMemo, useState } from 'react';
import { RefreshCw, RotateCcw } from 'lucide-react';
import {
  Area,
  AreaChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api, BondForgeApiError } from '../api/client';
import type {
  ApiErrorInfo,
  HealthResponse,
  MarketSnapshot,
  RegisteredBond,
  ReplayResponse,
  SensitivityScenario,
  SystemMetricsResponse,
  ValuationRunRecord,
} from '../api/types';
import { ErrorBanner } from '../components/ErrorBanner';
import {
  EmptyState,
  formatNumber,
  formatPercent,
  Panel,
  primaryBtnClass,
  secondaryBtnClass,
  selectClass,
  TableSkeleton,
} from '../components/UiPrimitives';

export type NavPage =
  | 'dashboard'
  | 'bonds'
  | 'market-data'
  | 'calculator'
  | 'analytics'
  | 'batch'
  | 'elasticity'
  | 'monitoring';

interface DashboardPageProps {
  onNavigate: (page: NavPage, bondId?: string) => void;
}

const SHOCK_GRID = ['-200', '-150', '-100', '-50', '0', '50', '100', '150', '200'];

export function DashboardPage({ onNavigate }: DashboardPageProps) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiErrorInfo | null>(null);

  const [bonds, setBonds] = useState<RegisteredBond[]>([]);
  const [bondsTotal, setBondsTotal] = useState(0);
  const [runs, setRuns] = useState<ValuationRunRecord[]>([]);
  const [runsTotal, setRunsTotal] = useState(0);
  const [snapshots, setSnapshots] = useState<MarketSnapshot[]>([]);
  const [metrics, setMetrics] = useState<SystemMetricsResponse | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);

  const [selectedSnapshotId, setSelectedSnapshotId] = useState<string>('');
  const [selectedBondId, setSelectedBondId] = useState<string>('');
  const [sensitivityData, setSensitivityData] = useState<SensitivityScenario[]>([]);
  const [sensitivityLoading, setSensitivityLoading] = useState(false);
  const [sensitivityError, setSensitivityError] = useState<ApiErrorInfo | null>(null);

  const [replayingId, setReplayingId] = useState<string | null>(null);
  const [replayResults, setReplayResults] = useState<Record<string, ReplayResponse>>({});

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [bondsRes, runsRes, snapsRes, metricsRes, healthRes] = await Promise.all([
        api.listBonds({ limit: 50, offset: 0 }),
        api.listValuations(10, 0),
        api.listMarketSnapshots(25, 0),
        api.getMetrics(),
        api.getHealth(),
      ]);
      setBonds(bondsRes.items);
      setBondsTotal(bondsRes.pagination.total);
      setRuns(runsRes.items);
      setRunsTotal(runsRes.pagination.total);
      setSnapshots(snapsRes.items);
      setMetrics(metricsRes);
      setHealth(healthRes);

      if (snapsRes.items.length > 0) {
        setSelectedSnapshotId((prev) => prev || snapsRes.items[0].id);
      }
      if (bondsRes.items.length > 0) {
        setSelectedBondId((prev) =>
          bondsRes.items.some((b) => b.id === prev) ? prev : bondsRes.items[0].id,
        );
      } else {
        setSelectedBondId('');
        setSensitivityData([]);
      }
    } catch (err) {
      if (err instanceof BondForgeApiError) setError(err.info);
      else setError({ code: 'LOAD_ERROR', message: 'Failed to load dashboard telemetry from backend.' });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  // Compute live sensitivity ladder for the selected registered bond
  useEffect(() => {
    if (!selectedBondId) {
      setSensitivityData([]);
      return;
    }
    const bond = bonds.find((b) => b.id === selectedBondId);
    if (!bond) return;

    let cancelled = false;
    const runSensitivity = async () => {
      setSensitivityLoading(true);
      setSensitivityError(null);
      try {
        // Choose a valid settlement date strictly inside [issue_date, maturity_date)
        const today = new Date().toISOString().slice(0, 10);
        const settleDate =
          today >= bond.issue_date && today < bond.maturity_date ? today : bond.issue_date;
        const baseYield = Number(bond.coupon_rate) > 0 ? bond.coupon_rate : '0.065';
        const res = await api.calculateSensitivity({
          bond_id: bond.id,
          settlement_date: settleDate,
          base_yield: baseYield,
          shock_bps: SHOCK_GRID,
          persist: false,
        });
        if (!cancelled) {
          setSensitivityData(res.scenarios);
        }
      } catch (err) {
        if (!cancelled) {
          if (err instanceof BondForgeApiError) setSensitivityError(err.info);
          else setSensitivityError({ code: 'SENSITIVITY_ERROR', message: 'Unable to calculate live sensitivity.' });
        }
      } finally {
        if (!cancelled) setSensitivityLoading(false);
      }
    };
    void runSensitivity();
    return () => {
      cancelled = true;
    };
  }, [selectedBondId, bonds]);

  const activeSnapshot = useMemo(
    () => snapshots.find((s) => s.id === selectedSnapshotId) ?? snapshots[0] ?? null,
    [snapshots, selectedSnapshotId],
  );

  const yieldCurveChartData = useMemo(() => {
    if (!activeSnapshot) return [];
    return activeSnapshot.points.map((pt) => ({
      tenor: Number(pt.tenor_years),
      tenorLabel: `${pt.tenor_years}Y`,
      ratePct: Number((Number(pt.rate) * 100).toFixed(4)),
    }));
  }, [activeSnapshot]);

  const sensitivityChartData = useMemo(
    () =>
      sensitivityData.map((s) => ({
        shockBps: Number(s.shock_bps),
        exactPrice: Number(s.exact_dirty_price),
        durationApprox: Number(s.duration_approx_price),
      })),
    [sensitivityData],
  );

  const handleReplay = async (runId: string) => {
    setReplayingId(runId);
    try {
      const res = await api.replayValuation(runId);
      setReplayResults((prev) => ({ ...prev, [runId]: res }));
    } catch (err) {
      if (err instanceof BondForgeApiError) setError(err.info);
    } finally {
      setReplayingId(null);
    }
  };

  const totalCalcs = Math.max(metrics?.total_calculations ?? 0, runsTotal);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-100">Overview</h1>
          <p className="mt-1 text-xs text-slate-400">
            Live instrument inventory, curve term structure, and observed valuation throughput.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button type="button" onClick={() => void loadDashboard()} className={secondaryBtnClass} disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
          <button type="button" onClick={() => onNavigate('calculator')} className={primaryBtnClass}>
            New Valuation
          </button>
        </div>
      </div>

      <ErrorBanner error={error} onDismiss={() => setError(null)} />

      {/* Top KPI Strip — single flat panel with hairline dividers */}
      <div className="grid grid-cols-1 divide-y divide-slate-800/80 rounded-lg border border-slate-800/90 bg-[#111827] sm:grid-cols-2 sm:divide-y-0 lg:grid-cols-4 lg:divide-x">
        <div className="px-5 py-4">
          <p className="text-xs font-medium text-slate-400">Total Bonds Registered</p>
          <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-100">
            {loading ? '—' : bondsTotal.toLocaleString('en-US')}
          </p>
          <p className="mt-1 text-xs text-slate-500">Active PostgreSQL registry</p>
        </div>
        <div className="px-5 py-4">
          <p className="text-xs font-medium text-slate-400">Total Pricing Calculations</p>
          <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-100">
            {loading ? '—' : totalCalcs.toLocaleString('en-US')}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {runsTotal} persisted audit {runsTotal === 1 ? 'run' : 'runs'}
          </p>
        </div>
        <div className="px-5 py-4">
          <p className="text-xs font-medium text-slate-400">Average Processing Time</p>
          <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-100">
            {loading
              ? '—'
              : metrics && metrics.total_requests > 0
                ? `${metrics.avg_latency_ms.toFixed(2)} ms`
                : '—'}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {metrics && metrics.total_requests > 0
              ? `P95 ${metrics.p95_latency_ms.toFixed(2)} ms · ${metrics.total_requests} requests`
              : 'Awaiting live API traffic'}
          </p>
        </div>
        <div className="px-5 py-4">
          <p className="text-xs font-medium text-slate-400">API Engine Status</p>
          <p
            className={`mt-2 font-mono text-2xl font-semibold tabular-nums ${
              health?.status === 'ok' ? 'text-emerald-400' : 'text-amber-400'
            }`}
          >
            {loading ? '—' : health?.status === 'ok' ? 'Operational' : 'Degraded'}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {health ? `v${health.engine_version} · DB ${health.database}` : 'Checking connectivity'}
          </p>
        </div>
      </div>

      {/* Charts Row */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <Panel
          title="Yield Curve Term Structure"
          subtitle={
            activeSnapshot
              ? `${activeSnapshot.name} · As of ${activeSnapshot.as_of_date} · ${activeSnapshot.interpolation_method}`
              : 'No market snapshot available'
          }
          action={
            snapshots.length > 1 ? (
              <select
                aria-label="Select yield curve snapshot"
                value={selectedSnapshotId}
                onChange={(e) => setSelectedSnapshotId(e.target.value)}
                className={`${selectClass} w-52 py-1.5 text-xs`}
              >
                {snapshots.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            ) : undefined
          }
        >
          {loading ? (
            <TableSkeleton rows={5} cols={3} />
          ) : yieldCurveChartData.length === 0 ? (
            <EmptyState
              title="No yield curve snapshots loaded"
              description="Create a zero-coupon curve snapshot via the API to inspect term-structure rates."
            />
          ) : (
            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={yieldCurveChartData} margin={{ top: 10, right: 16, left: 0, bottom: 8 }}>
                  <defs>
                    <linearGradient id="yieldCurveFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.22} />
                      <stop offset="95%" stopColor="#3b82f6" stopOpacity={0.0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" vertical={false} />
                  <XAxis
                    dataKey="tenorLabel"
                    stroke="#64748b"
                    tick={{ fill: '#94a3b8', fontSize: 11, fontFamily: 'IBM Plex Mono' }}
                    axisLine={{ stroke: '#1e293b' }}
                    tickLine={false}
                  />
                  <YAxis
                    stroke="#64748b"
                    domain={['auto', 'auto']}
                    tickFormatter={(v: number) => `${v.toFixed(2)}%`}
                    tick={{ fill: '#94a3b8', fontSize: 11, fontFamily: 'IBM Plex Mono' }}
                    axisLine={false}
                    tickLine={false}
                    width={58}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0b1220',
                      border: '1px solid #1e293b',
                      borderRadius: '6px',
                      fontSize: '12px',
                      fontFamily: 'IBM Plex Mono',
                      color: '#e2e8f0',
                    }}
                    formatter={(val: unknown) => [`${Number(val).toFixed(4)}%`, 'Zero Rate']}
                    labelFormatter={(label) => `Tenor ${label}`}
                  />
                  <Area
                    type="monotone"
                    dataKey="ratePct"
                    stroke="#3b82f6"
                    strokeWidth={2}
                    fill="url(#yieldCurveFill)"
                    dot={{ r: 3, fill: '#3b82f6', strokeWidth: 0 }}
                    activeDot={{ r: 5, fill: '#60a5fa' }}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </Panel>

        <Panel
          title="Price Sensitivity Profile"
          subtitle="Live exact repricing vs. first-order duration approximation across ±200 bps"
          action={
            bonds.length > 0 ? (
              <select
                aria-label="Select bond for sensitivity preview"
                value={selectedBondId}
                onChange={(e) => setSelectedBondId(e.target.value)}
                className={`${selectClass} w-56 py-1.5 text-xs`}
              >
                {bonds.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            ) : undefined
          }
        >
          {sensitivityError && <ErrorBanner error={sensitivityError} onDismiss={() => setSensitivityError(null)} />}
          {loading || sensitivityLoading ? (
            <TableSkeleton rows={5} cols={3} />
          ) : bonds.length === 0 ? (
            <EmptyState
              title="No registered bonds to analyze"
              description="Register a bond instrument to compute live parallel yield-shock sensitivity curves directly from the pricing engine."
              action={
                <button type="button" onClick={() => onNavigate('bonds')} className={primaryBtnClass}>
                  Register First Bond
                </button>
              }
            />
          ) : (
            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={sensitivityChartData} margin={{ top: 10, right: 16, left: 0, bottom: 8 }}>
                  <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" vertical={false} />
                  <XAxis
                    dataKey="shockBps"
                    stroke="#64748b"
                    tickFormatter={(v: number) => `${v > 0 ? '+' : ''}${v}`}
                    tick={{ fill: '#94a3b8', fontSize: 11, fontFamily: 'IBM Plex Mono' }}
                    axisLine={{ stroke: '#1e293b' }}
                    tickLine={false}
                  />
                  <YAxis
                    stroke="#64748b"
                    domain={['auto', 'auto']}
                    tickFormatter={(v: number) => v.toFixed(0)}
                    tick={{ fill: '#94a3b8', fontSize: 11, fontFamily: 'IBM Plex Mono' }}
                    axisLine={false}
                    tickLine={false}
                    width={58}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0b1220',
                      border: '1px solid #1e293b',
                      borderRadius: '6px',
                      fontSize: '12px',
                      fontFamily: 'IBM Plex Mono',
                      color: '#e2e8f0',
                    }}
                    formatter={(val: unknown, name: unknown) => [
                      formatNumber(Number(val), 4),
                      name === 'exactPrice' ? 'Exact Dirty Price' : 'Duration Linear Approx',
                    ]}
                    labelFormatter={(label) => `Yield Shock ${Number(label) > 0 ? '+' : ''}${label} bps`}
                  />
                  <Line
                    type="monotone"
                    dataKey="exactPrice"
                    stroke="#3b82f6"
                    strokeWidth={2}
                    dot={{ r: 3, fill: '#3b82f6', strokeWidth: 0 }}
                    name="exactPrice"
                  />
                  <Line
                    type="monotone"
                    dataKey="durationApprox"
                    stroke="#94a3b8"
                    strokeWidth={1.5}
                    strokeDasharray="4 4"
                    dot={false}
                    name="durationApprox"
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </Panel>
      </div>

      {/* Recent Pricing Activity */}
      <Panel
        title="Recent Pricing Activity"
        subtitle="Persisted deterministic calculation runs recorded in the audit log"
        action={
          <button type="button" onClick={() => onNavigate('calculator')} className={secondaryBtnClass}>
            Open Calculator
          </button>
        }
      >
        {loading ? (
          <TableSkeleton rows={4} cols={7} />
        ) : runs.length === 0 ? (
          <EmptyState
            title="No pricing calculations recorded yet"
            description="Run a bond valuation or analytics calculation with audit persistence enabled to see verifiable historical runs here."
            action={
              <button type="button" onClick={() => onNavigate('calculator')} className={primaryBtnClass}>
                Calculate Bond Price
              </button>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-slate-400">
                  <th className="py-2.5 pr-4 font-medium">Run Type</th>
                  <th className="py-2.5 px-3 font-medium">Settlement</th>
                  <th className="py-2.5 px-3 text-right font-medium">Clean Price</th>
                  <th className="py-2.5 px-3 text-right font-medium">YTM</th>
                  <th className="py-2.5 px-3 text-right font-medium">Mod. Duration</th>
                  <th className="py-2.5 px-3 text-right font-medium">Compute Time</th>
                  <th className="py-2.5 pl-3 text-right font-medium">Replay</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {runs.map((run) => {
                  const replay = replayResults[run.id];
                  return (
                    <tr key={run.id} className="transition-colors hover:bg-slate-800/35">
                      <td className="py-2.5 pr-4">
                        <div className="font-medium text-slate-200">{run.run_type}</div>
                        <div className="font-mono text-[11px] text-slate-500">
                          {run.input_hash.slice(0, 12)} · {run.created_at.slice(11, 19)} UTC
                        </div>
                      </td>
                      <td className="py-2.5 px-3 font-mono tabular-nums text-slate-300">{run.settlement_date}</td>
                      <td className="py-2.5 px-3 text-right font-mono tabular-nums text-slate-100">
                        {formatNumber(run.clean_price, 4)}
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono tabular-nums text-slate-200">
                        {formatPercent(run.ytm, 4)}
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono tabular-nums text-slate-300">
                        {formatNumber(run.modified_duration, 4)}
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono tabular-nums text-slate-400">
                        {run.compute_time_ms} ms
                      </td>
                      <td className="py-2.5 pl-3 text-right">
                        {replay ? (
                          <span
                            className={`font-mono text-xs ${
                              replay.matches_original ? 'text-emerald-400' : 'text-rose-400'
                            }`}
                          >
                            {replay.matches_original ? 'Exact match' : 'Diff detected'}
                          </span>
                        ) : (
                          <button
                            type="button"
                            onClick={() => void handleReplay(run.id)}
                            disabled={replayingId === run.id}
                            className="inline-flex items-center gap-1 rounded border border-slate-700 px-2.5 py-1 text-xs text-slate-300 transition-colors hover:border-blue-500/60 hover:text-white disabled:opacity-50"
                          >
                            <RotateCcw className="h-3 w-3" />
                            Verify
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
