import { useCallback, useEffect, useMemo, useState } from 'react';
import { CheckCircle2, RefreshCw, ShieldCheck } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api, BondForgeApiError } from '../api/client';
import type {
  ApiErrorInfo,
  HealthResponse,
  ReadyResponse,
  SystemMetricsResponse,
} from '../api/types';
import { ErrorBanner } from '../components/ErrorBanner';
import {
  EmptyState,
  formatNumber,
  Panel,
  secondaryBtnClass,
  TableSkeleton,
} from '../components/UiPrimitives';

function formatUptime(seconds: number): string {
  const hrs = Math.floor(seconds / 3600);
  const mins = Math.floor((seconds % 3600) / 60);
  const secs = Math.floor(seconds % 60);
  if (hrs > 0) return `${hrs}h ${mins}m ${secs}s`;
  if (mins > 0) return `${mins}m ${secs}s`;
  return `${secs}s`;
}

export function MonitoringPage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [ready, setReady] = useState<ReadyResponse | null>(null);
  const [metrics, setMetrics] = useState<SystemMetricsResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [checkingReady, setCheckingReady] = useState<boolean>(false);
  const [autoRefresh, setAutoRefresh] = useState<boolean>(false);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);
  const [apiError, setApiError] = useState<ApiErrorInfo | null>(null);

  const fetchTelemetry = useCallback(async () => {
    setLoading(true);
    setApiError(null);
    try {
      const [h, m] = await Promise.all([api.getHealth(), api.getMetrics()]);
      setHealth(h);
      setMetrics(m);
      setLastUpdated(new Date().toLocaleTimeString());
    } catch (err) {
      if (err instanceof BondForgeApiError) {
        setApiError(err.info);
      } else {
        setApiError({ code: 'MONITORING_ERROR', message: 'Unable to reach BondForge backend API.' });
      }
    } finally {
      setLoading(false);
    }
  }, []);

  const handleCheckReadiness = async () => {
    setCheckingReady(true);
    setApiError(null);
    try {
      const r = await api.getReady();
      setReady(r);
    } catch (err) {
      setReady(null);
      if (err instanceof BondForgeApiError) {
        setApiError(err.info);
      } else {
        setApiError({ code: 'READINESS_FAILED', message: 'Readiness probe failed.' });
      }
    } finally {
      setCheckingReady(false);
    }
  };

  useEffect(() => {
    void fetchTelemetry();
  }, [fetchTelemetry]);

  useEffect(() => {
    if (!autoRefresh) return undefined;
    const timer = window.setInterval(() => {
      void fetchTelemetry();
    }, 10000);
    return () => window.clearInterval(timer);
  }, [autoRefresh, fetchTelemetry]);

  const latencyChartData = useMemo(() => {
    if (!metrics) return [];
    return [...metrics.recent_requests]
      .reverse()
      .slice(-24)
      .map((req, idx) => ({
        idx: `#${idx + 1}`,
        path: req.path.replace('/api/v1', ''),
        durationMs: Number(req.duration_ms.toFixed(2)),
        statusCode: req.status_code,
      }));
  }, [metrics]);

  const calcBreakdown = useMemo(() => {
    if (!metrics) return [];
    return Object.entries(metrics.calculations_by_type).sort((a, b) => b[1] - a[1]);
  }, [metrics]);

  const errorCodeEntries = useMemo(() => {
    if (!metrics) return [];
    return Object.entries(metrics.errors_by_code).sort((a, b) => b[1] - a[1]);
  }, [metrics]);

  const errorStatusEntries = useMemo(() => {
    if (!metrics) return [];
    return Object.entries(metrics.errors_by_status).sort((a, b) => b[1] - a[1]);
  }, [metrics]);

  return (
    <div className="space-y-6">
      <ErrorBanner error={apiError} onDismiss={() => setApiError(null)} />

      {/* Control Strip */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-800/90 bg-[#111827] px-5 py-3.5">
        <div className="text-xs text-slate-400">
          {lastUpdated ? `Last polled at ${lastUpdated}` : 'Polling live API telemetry...'}
          {ready && (
            <span className="ml-4 inline-flex items-center gap-1.5 text-emerald-400">
              <CheckCircle2 className="h-3.5 w-3.5" />
              Readiness probe passed ({ready.database})
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer mr-1">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={(e) => setAutoRefresh(e.target.checked)}
              className="rounded border-slate-700 bg-slate-900 text-blue-600 focus:ring-blue-500"
            />
            Auto-Refresh (10s)
          </label>
          <button
            type="button"
            onClick={() => void handleCheckReadiness()}
            disabled={checkingReady}
            className={secondaryBtnClass}
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            {checkingReady ? 'Probing...' : 'Probe Readiness'}
          </button>
          <button
            type="button"
            onClick={() => void fetchTelemetry()}
            disabled={loading}
            className={secondaryBtnClass}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* API Status & Core KPIs */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-slate-800/90 bg-[#111827] p-4">
          <p className="text-xs font-medium text-slate-400">API Service Status</p>
          <p
            className={`mt-2 text-xl font-semibold ${
              health?.status === 'ok'
                ? 'text-emerald-400'
                : health
                  ? 'text-amber-400'
                  : 'text-slate-400'
            }`}
          >
            {health ? (health.status === 'ok' ? 'Operational' : 'Degraded') : '—'}
          </p>
          <p className="mt-1 font-mono text-xs text-slate-400">
            DB: {health?.database ?? '—'} · v{health?.engine_version ?? '—'}
          </p>
        </div>

        <div className="rounded-lg border border-slate-800/90 bg-[#111827] p-4">
          <p className="text-xs font-medium text-slate-400">Total Calculations</p>
          <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-100">
            {metrics ? metrics.total_calculations.toLocaleString() : '—'}
          </p>
          <p className="mt-1 font-mono text-xs tabular-nums text-slate-400">
            Across {metrics ? metrics.total_requests.toLocaleString() : '0'} API requests
          </p>
        </div>

        <div className="rounded-lg border border-slate-800/90 bg-[#111827] p-4">
          <p className="text-xs font-medium text-slate-400">Request Latency (Mean / P95)</p>
          <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-blue-400">
            {metrics ? `${formatNumber(metrics.avg_latency_ms, 2)} ms` : '—'}
          </p>
          <p className="mt-1 font-mono text-xs tabular-nums text-slate-400">
            P95: {metrics ? `${formatNumber(metrics.p95_latency_ms, 2)} ms` : '—'} · Max:{' '}
            {metrics ? `${formatNumber(metrics.max_latency_ms, 2)} ms` : '—'}
          </p>
        </div>

        <div className="rounded-lg border border-slate-800/90 bg-[#111827] p-4">
          <p className="text-xs font-medium text-slate-400">Error Rate & Uptime</p>
          <p
            className={`mt-2 font-mono text-2xl font-semibold tabular-nums ${
              metrics && metrics.total_errors > 0 ? 'text-rose-400' : 'text-slate-100'
            }`}
          >
            {metrics ? `${(metrics.error_rate * 100).toFixed(2)}%` : '—'}
          </p>
          <p className="mt-1 font-mono text-xs tabular-nums text-slate-400">
            {metrics ? `${metrics.total_errors} errors` : '—'} · Uptime:{' '}
            {health ? formatUptime(health.uptime_seconds) : '—'}
          </p>
        </div>
      </div>

      {/* Latency Chart + Calculation Breakdown */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <Panel
            title="Recent API Request Latency"
            subtitle="Measured server response time (ms) across the latest API calls"
          >
            {loading && !metrics ? (
              <TableSkeleton rows={5} cols={4} />
            ) : latencyChartData.length === 0 ? (
              <EmptyState
                title="No latency samples recorded"
                description="Execute pricing or analytics requests to populate live server latency telemetry."
              />
            ) : (
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={latencyChartData}
                    margin={{ top: 8, right: 12, left: 0, bottom: 8 }}
                  >
                    <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" vertical={false} />
                    <XAxis
                      dataKey="idx"
                      stroke="#64748b"
                      tick={{ fill: '#94a3b8', fontSize: 11, fontFamily: 'IBM Plex Mono' }}
                    />
                    <YAxis
                      stroke="#64748b"
                      tick={{ fill: '#94a3b8', fontSize: 11, fontFamily: 'IBM Plex Mono' }}
                      tickFormatter={(v: number) => `${v}ms`}
                    />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0f172a',
                        border: '1px solid #334155',
                        borderRadius: '6px',
                        fontSize: '12px',
                        color: '#f1f5f9',
                      }}
                      labelFormatter={(_label: unknown, payload) => {
                        const row = payload?.[0]?.payload as { path?: string; statusCode?: number } | undefined;
                        return row ? `${row.path} (HTTP ${row.statusCode})` : '';
                      }}
                      formatter={(val: unknown) => [`${formatNumber(Number(val), 2)} ms`, 'Latency']}
                    />
                    <Bar dataKey="durationMs" fill="#3b82f6" radius={[3, 3, 0, 0]} maxBarSize={24} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </Panel>
        </div>

        <div className="lg:col-span-5 space-y-6">
          <Panel
            title="Calculation Statistics by Engine"
            subtitle="Live invocation counts recorded by backend calculation services"
          >
            {calcBreakdown.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-400">
                No pricing or analytics calculations executed since service start.
              </p>
            ) : (
              <div className="space-y-2.5">
                {calcBreakdown.map(([type, count]) => {
                  const pct =
                    metrics && metrics.total_calculations > 0
                      ? (count / metrics.total_calculations) * 100
                      : 0;
                  return (
                    <div key={type} className="space-y-1">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-mono text-slate-300">{type}</span>
                        <span className="font-mono tabular-nums text-slate-100">
                          {count.toLocaleString()} ({pct.toFixed(0)}%)
                        </span>
                      </div>
                      <div className="h-1.5 w-full rounded-full bg-slate-800">
                        <div
                          className="h-1.5 rounded-full bg-blue-500"
                          style={{ width: `${Math.max(4, pct)}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Panel>

          <Panel
            title="Error Statistics"
            subtitle="HTTP 4xx/5xx error distribution and structured domain error codes"
          >
            {errorStatusEntries.length === 0 && errorCodeEntries.length === 0 ? (
              <p className="py-4 text-center text-xs text-emerald-400">
                Zero API or calculation errors recorded in current runtime window.
              </p>
            ) : (
              <div className="grid grid-cols-2 gap-4 text-xs">
                <div>
                  <p className="mb-2 font-medium text-slate-400">By HTTP Status</p>
                  <ul className="space-y-1.5 font-mono tabular-nums">
                    {errorStatusEntries.map(([status, count]) => (
                      <li key={status} className="flex justify-between text-slate-200">
                        <span className="text-rose-400">HTTP {status}</span>
                        <span>{count}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <div>
                  <p className="mb-2 font-medium text-slate-400">By Error Code</p>
                  <ul className="space-y-1.5 font-mono tabular-nums">
                    {errorCodeEntries.map(([code, count]) => (
                      <li key={code} className="flex justify-between gap-2 text-slate-200">
                        <span className="truncate text-amber-300">{code}</span>
                        <span>{count}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            )}
          </Panel>
        </div>
      </div>

      {/* Recent API Requests Table */}
      <Panel
        title="Recent API Requests"
        subtitle="Chronological server request trace with HTTP status, response latency, and error classification"
      >
        {!metrics || metrics.recent_requests.length === 0 ? (
          <EmptyState
            title="No request log entries"
            description="API calls will appear here as you interact with BondForge endpoints."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-[11px] font-medium uppercase tracking-wider text-slate-400">
                  <th className="pb-2.5 pr-4">Timestamp</th>
                  <th className="pb-2.5 pr-4">Method</th>
                  <th className="pb-2.5 pr-4">Endpoint</th>
                  <th className="pb-2.5 pr-4">Status</th>
                  <th className="pb-2.5 pr-4 text-right">Latency</th>
                  <th className="pb-2.5">Error Code</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 font-mono tabular-nums">
                {metrics.recent_requests.slice(0, 25).map((req, idx) => (
                  <tr key={`${req.timestamp}-${idx}`} className="hover:bg-slate-800/35">
                    <td className="py-2 pr-4 text-slate-400">
                      {new Date(req.timestamp).toLocaleTimeString()}
                    </td>
                    <td className="py-2 pr-4 font-semibold text-slate-200">{req.method}</td>
                    <td className="py-2 pr-4 text-slate-200">{req.path}</td>
                    <td className="py-2 pr-4">
                      <span
                        className={
                          req.status_code >= 500
                            ? 'text-rose-400'
                            : req.status_code >= 400
                              ? 'text-amber-400'
                              : 'text-emerald-400'
                        }
                      >
                        {req.status_code}
                      </span>
                    </td>
                    <td className="py-2 pr-4 text-right text-slate-200">
                      {formatNumber(req.duration_ms, 2)} ms
                    </td>
                    <td className="py-2 text-slate-400">{req.error_code ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
