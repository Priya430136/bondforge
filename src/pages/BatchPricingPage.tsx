import { useCallback, useMemo, useRef, useState } from 'react';
import { Download, FileSpreadsheet, Play, Plus, Trash2, Upload } from 'lucide-react';
import { api, BondForgeApiError } from '../api/client';
import type {
  ApiErrorInfo,
  BatchResponse,
  DayCountConvention,
} from '../api/types';
import { ErrorBanner } from '../components/ErrorBanner';
import {
  EmptyState,
  formatNumber,
  inputClass,
  labelClass,
  monoInputClass,
  Panel,
  primaryBtnClass,
  sanitizeCsvCell,
  secondaryBtnClass,
  selectClass,
} from '../components/UiPrimitives';

interface BatchDraftRow {
  item_id: string;
  bond_id?: string;
  name: string;
  currency: string;
  face_value: string;
  redemption_value: string;
  coupon_rate: string;
  coupon_frequency: number;
  issue_date: string;
  dated_date: string;
  maturity_date: string;
  day_count_convention: string;
  compounding_convention: string;
  settlement_date: string;
  flat_yield: string;
  allow_negative_yields: boolean;
}

const VALID_DAY_COUNTS = new Set<string>([
  'ACT_ACT_ICMA',
  'ACT_ACT_ISDA',
  'ACT_365_FIXED',
  'ACT_360',
  'THIRTY_360_US',
  'THIRTY_E_360',
]);

const VALID_FREQUENCIES = new Set<number>([0, 1, 2, 4, 12]);

const CSV_TEMPLATE_HEADERS = [
  'item_id',
  'name',
  'currency',
  'face_value',
  'redemption_value',
  'coupon_rate',
  'coupon_frequency',
  'issue_date',
  'dated_date',
  'maturity_date',
  'day_count_convention',
  'compounding_convention',
  'settlement_date',
  'flat_yield',
  'allow_negative_yields',
];

function parseCsvText(rawText: string): string[][] {
  const text = rawText.replace(/^\uFEFF/, '');
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = '';
  let inQuotes = false;

  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (inQuotes) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          cell += '"';
          i += 1;
        } else {
          inQuotes = false;
        }
      } else {
        cell += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === ',') {
      row.push(cell.trim());
      cell = '';
    } else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && text[i + 1] === '\n') i += 1;
      row.push(cell.trim());
      if (row.some((c) => c.length > 0)) rows.push(row);
      row = [];
      cell = '';
    } else {
      cell += ch;
    }
  }
  if (cell.length > 0 || row.length > 0) {
    row.push(cell.trim());
    if (row.some((c) => c.length > 0)) rows.push(row);
  }
  return rows;
}

function validateDraftRow(row: BatchDraftRow): string[] {
  const issues: string[] = [];
  if (!row.item_id.trim()) issues.push('Missing item_id');
  if (!row.settlement_date.trim()) issues.push('Missing settlement_date');
  const yNum = Number(row.flat_yield);
  if (!row.flat_yield.trim() || !Number.isFinite(yNum)) {
    issues.push('Invalid flat_yield');
  } else if (!row.allow_negative_yields && yNum < 0) {
    issues.push('Negative yield disallowed');
  }

  if (!row.bond_id) {
    if (!Number.isFinite(Number(row.face_value)) || Number(row.face_value) <= 0) {
      issues.push('face_value must be > 0');
    }
    if (!Number.isFinite(Number(row.coupon_rate)) || Number(row.coupon_rate) < 0) {
      issues.push('coupon_rate must be >= 0');
    }
    if (!VALID_FREQUENCIES.has(Number(row.coupon_frequency))) {
      issues.push('coupon_frequency must be 0,1,2,4,12');
    }
    if (!VALID_DAY_COUNTS.has(row.day_count_convention)) {
      issues.push('Unsupported day_count_convention');
    }
    if (!row.dated_date || !row.maturity_date || row.maturity_date <= row.dated_date) {
      issues.push('maturity_date must follow dated_date');
    } else if (row.settlement_date && row.settlement_date >= row.maturity_date) {
      issues.push('settlement_date must precede maturity_date');
    }
  }
  return issues;
}

export function BatchPricingPage() {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [rows, setRows] = useState<BatchDraftRow[]>([]);
  const [executionMode, setExecutionMode] = useState<'EXACT_DECIMAL' | 'VECTORIZED_NUMPY'>(
    'EXACT_DECIMAL',
  );
  const [fileName, setFileName] = useState<string | null>(null);
  const [executing, setExecuting] = useState<boolean>(false);
  const [loadingRegistry, setLoadingRegistry] = useState<boolean>(false);
  const [batchResult, setBatchResult] = useState<BatchResponse | null>(null);
  const [statusFilter, setStatusFilter] = useState<'ALL' | 'OK' | 'FAILED'>('ALL');
  const [parseError, setParseError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<ApiErrorInfo | null>(null);

  const handleDownloadTemplate = () => {
    const sampleRows = [
      [
        'BOND-001',
        '10Y Benchmark Note',
        'INR',
        '1000',
        '1000',
        '0.0725',
        '2',
        '2025-01-15',
        '2025-01-15',
        '2035-01-15',
        'ACT_ACT_ICMA',
        'PERIODIC',
        '2026-06-15',
        '0.0715',
        'false',
      ],
      [
        'BOND-002',
        '5Y Corporate Debenture',
        'INR',
        '1000',
        '1000',
        '0.0810',
        '4',
        '2025-03-01',
        '2025-03-01',
        '2030-03-01',
        'ACT_365_FIXED',
        'PERIODIC',
        '2026-06-15',
        '0.0795',
        'false',
      ],
      [
        'BOND-003',
        '3Y Zero-Coupon Strip',
        'USD',
        '1000',
        '1000',
        '0',
        '0',
        '2025-06-01',
        '2025-06-01',
        '2028-06-01',
        'THIRTY_360_US',
        'PERIODIC',
        '2026-06-15',
        '0.0485',
        'false',
      ],
    ];
    const csv = [
      CSV_TEMPLATE_HEADERS.join(','),
      ...sampleRows.map((r) => r.map(sanitizeCsvCell).join(',')),
    ].join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'bondforge-batch-template.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  const ingestCsvFile = useCallback(async (file: File) => {
    setParseError(null);
    setApiError(null);
    setBatchResult(null);

    if (file.size > 5 * 1024 * 1024) {
      setParseError('CSV file exceeds the 5 MB browser upload limit.');
      return;
    }

    try {
      const text = await file.text();
      const matrix = parseCsvText(text);
      if (matrix.length < 2) {
        setParseError('CSV file must include a header row and at least one data record.');
        return;
      }

      const headers = matrix[0].map((h) => h.toLowerCase().trim());
      const col = (record: string[], name: string, fallback = '') => {
        const idx = headers.indexOf(name);
        return idx >= 0 && idx < record.length ? record[idx] : fallback;
      };

      const parsed: BatchDraftRow[] = matrix.slice(1).map((rec, idx) => {
        const face = col(rec, 'face_value', '1000');
        const issue = col(rec, 'issue_date', col(rec, 'dated_date', '2025-01-15'));
        return {
          item_id: col(rec, 'item_id', `ROW-${idx + 1}`),
          bond_id: col(rec, 'bond_id') || undefined,
          name: col(rec, 'name', `Batch Bond ${idx + 1}`),
          currency: (col(rec, 'currency', 'INR') || 'INR').toUpperCase(),
          face_value: face,
          redemption_value: col(rec, 'redemption_value') || face,
          coupon_rate: col(rec, 'coupon_rate', '0'),
          coupon_frequency: Number(col(rec, 'coupon_frequency', '2')),
          issue_date: issue,
          dated_date: col(rec, 'dated_date') || issue,
          maturity_date: col(rec, 'maturity_date', ''),
          day_count_convention: col(rec, 'day_count_convention', 'ACT_ACT_ICMA').toUpperCase(),
          compounding_convention: col(rec, 'compounding_convention', 'PERIODIC').toUpperCase(),
          settlement_date: col(rec, 'settlement_date', '2026-06-15'),
          flat_yield: col(rec, 'flat_yield', ''),
          allow_negative_yields: col(rec, 'allow_negative_yields', 'false').toLowerCase() === 'true',
        };
      });

      setRows(parsed);
      setFileName(file.name);
    } catch {
      setParseError('Unable to parse the selected CSV file.');
    }
  }, []);

  const handleLoadFromRegistry = async () => {
    setLoadingRegistry(true);
    setParseError(null);
    setApiError(null);
    setBatchResult(null);
    try {
      const res = await api.listBonds({ limit: 100, offset: 0 });
      if (res.items.length === 0) {
        setParseError('No registered bonds exist yet. Upload a CSV or register bonds first.');
        return;
      }
      const mapped: BatchDraftRow[] = res.items.map((b, idx) => ({
        item_id: b.isin || `REG-${idx + 1}`,
        bond_id: b.id,
        name: b.name,
        currency: b.currency,
        face_value: b.face_value,
        redemption_value: b.redemption_value,
        coupon_rate: b.coupon_rate,
        coupon_frequency: b.coupon_frequency,
        issue_date: b.issue_date,
        dated_date: b.dated_date,
        maturity_date: b.maturity_date,
        day_count_convention: b.day_count_convention,
        compounding_convention: b.compounding_convention,
        settlement_date: '2026-06-15',
        flat_yield: b.coupon_rate,
        allow_negative_yields: false,
      }));
      setRows(mapped);
      setFileName('Registered Bond Portfolio');
    } catch (err) {
      if (err instanceof BondForgeApiError) setApiError(err.info);
    } finally {
      setLoadingRegistry(false);
    }
  };

  const handleAddBlankRow = () => {
    setRows((prev) => [
      ...prev,
      {
        item_id: `ITEM-${prev.length + 1}`,
        name: `Bond ${prev.length + 1}`,
        currency: 'INR',
        face_value: '1000',
        redemption_value: '1000',
        coupon_rate: '0.0700',
        coupon_frequency: 2,
        issue_date: '2025-01-15',
        dated_date: '2025-01-15',
        maturity_date: '2035-01-15',
        day_count_convention: 'ACT_ACT_ICMA',
        compounding_convention: 'PERIODIC',
        settlement_date: '2026-06-15',
        flat_yield: '0.0715',
        allow_negative_yields: false,
      },
    ]);
  };

  const updateRowField = <K extends keyof BatchDraftRow>(
    index: number,
    key: K,
    value: BatchDraftRow[K],
  ) => {
    setRows((prev) => prev.map((r, i) => (i === index ? { ...r, [key]: value } : r)));
  };

  const removeRow = (index: number) => {
    setRows((prev) => prev.filter((_, i) => i !== index));
  };

  const rowValidations = useMemo(() => rows.map((r) => validateDraftRow(r)), [rows]);
  const validDraftCount = useMemo(
    () => rowValidations.filter((v) => v.length === 0).length,
    [rowValidations],
  );
  const invalidDraftCount = rows.length - validDraftCount;

  const handleExecuteBatch = async () => {
    if (rows.length === 0) return;
    setExecuting(true);
    setApiError(null);
    try {
      const items = rows.map((row) => {
        if (row.bond_id) {
          return {
            item_id: row.item_id,
            bond_id: row.bond_id,
            settlement_date: row.settlement_date,
            flat_yield: row.flat_yield,
            allow_negative_yields: row.allow_negative_yields,
          };
        }
        return {
          item_id: row.item_id,
          bond: {
            name: row.name,
            isin: null,
            currency: row.currency,
            face_value: row.face_value,
            redemption_value: row.redemption_value || row.face_value,
            coupon_rate: row.coupon_rate,
            coupon_frequency: row.coupon_frequency,
            issue_date: row.issue_date,
            dated_date: row.dated_date,
            maturity_date: row.maturity_date,
            first_coupon_date: null,
            last_coupon_date: null,
            day_count_convention: row.day_count_convention as DayCountConvention,
            compounding_convention: row.compounding_convention,
            business_day_convention: 'MODIFIED_FOLLOWING',
            schedule_direction: 'BACKWARD_FROM_MATURITY',
            adjusted_accrual: false,
            end_of_month: false,
            ex_dividend_days: 0,
            calendar_id: null,
          },
          settlement_date: row.settlement_date,
          flat_yield: row.flat_yield,
          allow_negative_yields: row.allow_negative_yields,
        };
      });

      const res = await api.batchPrice({
        items,
        execution_mode: executionMode,
      });
      setBatchResult(res);
    } catch (err) {
      if (err instanceof BondForgeApiError) {
        setApiError(err.info);
      } else {
        setApiError({ code: 'BATCH_ERROR', message: 'Batch pricing execution failed.' });
      }
    } finally {
      setExecuting(false);
    }
  };

  const filteredResults = useMemo(() => {
    if (!batchResult) return [];
    if (statusFilter === 'OK') return batchResult.results.filter((r) => r.status === 'OK');
    if (statusFilter === 'FAILED') return batchResult.results.filter((r) => r.status !== 'OK');
    return batchResult.results;
  }, [batchResult, statusFilter]);

  const handleExportResultsCsv = () => {
    if (!batchResult) return;
    const headers = [
      'item_id',
      'index',
      'status',
      'clean_price',
      'dirty_price',
      'accrued_interest',
      'macaulay_duration',
      'modified_duration',
      'convexity',
      'dv01',
      'error_code',
      'error_message',
    ];
    const csvRows = batchResult.results.map((r) =>
      [
        r.item_id,
        r.index,
        r.status,
        r.clean_price ?? '',
        r.dirty_price ?? '',
        r.accrued_interest ?? '',
        r.macaulay_duration ?? '',
        r.modified_duration ?? '',
        r.convexity ?? '',
        r.dv01 ?? '',
        r.error?.code ?? '',
        r.error?.message ?? '',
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
    a.download = `bondforge-batch-results-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      <ErrorBanner error={apiError} onDismiss={() => setApiError(null)} />

      {parseError && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-lg border border-amber-500/40 bg-amber-950/35 px-4 py-3 text-sm text-amber-200"
        >
          <span>{parseError}</span>
          <button
            type="button"
            onClick={() => setParseError(null)}
            className="text-xs font-medium text-amber-300 hover:text-amber-100"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Upload & Execution Controls */}
      <Panel
        title="Batch Ingestion & Validation"
        subtitle="Upload CSV schedules or load registered bonds for fault-isolated per-record valuation"
        action={
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={handleDownloadTemplate} className={secondaryBtnClass}>
              <Download className="h-3.5 w-3.5" />
              CSV Template
            </button>
            <button
              type="button"
              onClick={() => void handleLoadFromRegistry()}
              disabled={loadingRegistry}
              className={secondaryBtnClass}
            >
              <FileSpreadsheet className="h-3.5 w-3.5" />
              {loadingRegistry ? 'Loading...' : 'Load Registered Bonds'}
            </button>
            <button type="button" onClick={handleAddBlankRow} className={secondaryBtnClass}>
              <Plus className="h-3.5 w-3.5" />
              Add Row
            </button>
          </div>
        }
      >
        <div className="space-y-5">
          {/* Dropzone */}
          <div
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const file = e.dataTransfer.files[0];
              if (file) void ingestCsvFile(file);
            }}
            className="flex flex-col items-center justify-center rounded-lg border border-dashed border-slate-700 bg-[#0b1220] px-6 py-7 text-center"
          >
            <Upload className="h-6 w-6 text-slate-400" />
            <p className="mt-2.5 text-sm font-medium text-slate-200">
              {fileName ? `Loaded: ${fileName} (${rows.length} records)` : 'Drop a CSV file here or browse from disk'}
            </p>
            <p className="mt-1 text-xs text-slate-400">
              Expected headers: item_id, name, face_value, coupon_rate, coupon_frequency, dated_date, maturity_date, day_count_convention, settlement_date, flat_yield
            </p>
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv,text/csv"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void ingestCsvFile(file);
                e.target.value = '';
              }}
            />
            <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className={secondaryBtnClass}
              >
                Select CSV File
              </button>
              {rows.length > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    setRows([]);
                    setFileName(null);
                    setBatchResult(null);
                  }}
                  className={secondaryBtnClass}
                >
                  Clear Batch
                </button>
              )}
            </div>
          </div>

          {/* Pre-flight editable records table */}
          {rows.length > 0 && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-end justify-between gap-4 border-t border-slate-800/80 pt-4">
                <div className="flex flex-wrap items-center gap-5 text-xs">
                  <span className="text-slate-400">
                    Total Records:{' '}
                    <strong className="font-mono text-slate-100 tabular-nums">{rows.length}</strong>
                  </span>
                  <span className="text-emerald-400">
                    Pre-flight Valid:{' '}
                    <strong className="font-mono tabular-nums">{validDraftCount}</strong>
                  </span>
                  {invalidDraftCount > 0 && (
                    <span className="text-amber-400">
                      Flagged Invalid:{' '}
                      <strong className="font-mono tabular-nums">{invalidDraftCount}</strong>
                      <span className="ml-1.5 text-slate-400">
                        (Server isolates invalid items without aborting valid rows)
                      </span>
                    </span>
                  )}
                </div>

                <div className="flex flex-wrap items-end gap-3">
                  <div>
                    <label htmlFor="batch-mode" className={labelClass}>
                      Execution Engine
                    </label>
                    <select
                      id="batch-mode"
                      value={executionMode}
                      onChange={(e) =>
                        setExecutionMode(e.target.value as 'EXACT_DECIMAL' | 'VECTORIZED_NUMPY')
                      }
                      className={selectClass}
                    >
                      <option value="EXACT_DECIMAL">Exact Decimal</option>
                      <option value="VECTORIZED_NUMPY">Vectorized NumPy</option>
                    </select>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleExecuteBatch()}
                    disabled={executing || rows.length === 0}
                    className={primaryBtnClass}
                  >
                    <Play className="h-3.5 w-3.5" />
                    {executing ? 'Executing Batch...' : `Execute Batch (${rows.length})`}
                  </button>
                </div>
              </div>

              <div className="overflow-x-auto max-h-80 overflow-y-auto rounded-md border border-slate-800">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-[#0e1526]">
                    <tr className="border-b border-slate-800 text-[11px] font-medium uppercase tracking-wider text-slate-400">
                      <th className="px-3 py-2.5">Item ID</th>
                      <th className="px-3 py-2.5">Instrument</th>
                      <th className="px-3 py-2.5">Face</th>
                      <th className="px-3 py-2.5">Coupon</th>
                      <th className="px-3 py-2.5">Freq</th>
                      <th className="px-3 py-2.5">Maturity</th>
                      <th className="px-3 py-2.5">Settlement</th>
                      <th className="px-3 py-2.5">Yield (Dec)</th>
                      <th className="px-3 py-2.5">Pre-Flight</th>
                      <th className="px-3 py-2.5 text-right">Remove</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {rows.map((row, idx) => {
                      const issues = rowValidations[idx];
                      return (
                        <tr key={`${row.item_id}-${idx}`} className="hover:bg-slate-800/30">
                          <td className="px-2 py-1.5">
                            <input
                              type="text"
                              value={row.item_id}
                              onChange={(e) => updateRowField(idx, 'item_id', e.target.value)}
                              className={`${monoInputClass} py-1 text-xs w-28`}
                              aria-label={`Item ID row ${idx + 1}`}
                            />
                          </td>
                          <td className="px-2 py-1.5">
                            <input
                              type="text"
                              value={row.name}
                              disabled={Boolean(row.bond_id)}
                              onChange={(e) => updateRowField(idx, 'name', e.target.value)}
                              className={`${inputClass} py-1 text-xs w-40 disabled:opacity-60`}
                              aria-label={`Instrument name row ${idx + 1}`}
                            />
                          </td>
                          <td className="px-2 py-1.5">
                            <input
                              type="text"
                              value={row.face_value}
                              disabled={Boolean(row.bond_id)}
                              onChange={(e) => updateRowField(idx, 'face_value', e.target.value)}
                              className={`${monoInputClass} py-1 text-xs w-20 disabled:opacity-60`}
                              aria-label={`Face value row ${idx + 1}`}
                            />
                          </td>
                          <td className="px-2 py-1.5">
                            <input
                              type="text"
                              value={row.coupon_rate}
                              disabled={Boolean(row.bond_id)}
                              onChange={(e) => updateRowField(idx, 'coupon_rate', e.target.value)}
                              className={`${monoInputClass} py-1 text-xs w-20 disabled:opacity-60`}
                              aria-label={`Coupon rate row ${idx + 1}`}
                            />
                          </td>
                          <td className="px-2 py-1.5">
                            <input
                              type="number"
                              value={row.coupon_frequency}
                              disabled={Boolean(row.bond_id)}
                              onChange={(e) =>
                                updateRowField(idx, 'coupon_frequency', Number(e.target.value))
                              }
                              className={`${monoInputClass} py-1 text-xs w-14 disabled:opacity-60`}
                              aria-label={`Coupon frequency row ${idx + 1}`}
                            />
                          </td>
                          <td className="px-2 py-1.5">
                            <input
                              type="date"
                              value={row.maturity_date}
                              disabled={Boolean(row.bond_id)}
                              onChange={(e) => updateRowField(idx, 'maturity_date', e.target.value)}
                              className={`${monoInputClass} py-1 text-xs w-34 disabled:opacity-60`}
                              aria-label={`Maturity date row ${idx + 1}`}
                            />
                          </td>
                          <td className="px-2 py-1.5">
                            <input
                              type="date"
                              value={row.settlement_date}
                              onChange={(e) => updateRowField(idx, 'settlement_date', e.target.value)}
                              className={`${monoInputClass} py-1 text-xs w-34`}
                              aria-label={`Settlement date row ${idx + 1}`}
                            />
                          </td>
                          <td className="px-2 py-1.5">
                            <input
                              type="text"
                              value={row.flat_yield}
                              onChange={(e) => updateRowField(idx, 'flat_yield', e.target.value)}
                              className={`${monoInputClass} py-1 text-xs w-22`}
                              aria-label={`Flat yield row ${idx + 1}`}
                            />
                          </td>
                          <td className="px-3 py-1.5 whitespace-nowrap">
                            {issues.length === 0 ? (
                              <span className="text-emerald-400 font-medium">Valid</span>
                            ) : (
                              <span className="text-amber-400" title={issues.join('; ')}>
                                {issues[0]}
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-1.5 text-right">
                            <button
                              type="button"
                              onClick={() => removeRow(idx)}
                              className="text-slate-500 hover:text-rose-400 p-1"
                              aria-label={`Remove row ${row.item_id}`}
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </Panel>

      {/* Batch Execution Results */}
      <Panel
        title="Batch Pricing Results"
        subtitle="Individual valuation outputs correlated by item_id with isolated error reporting"
        action={
          batchResult ? (
            <button type="button" onClick={handleExportResultsCsv} className={secondaryBtnClass}>
              <Download className="h-3.5 w-3.5" />
              Export Results CSV
            </button>
          ) : undefined
        }
      >
        {!batchResult ? (
          <EmptyState
            title="No batch results yet"
            description="Upload a CSV file or load your registered bond portfolio above, review pre-flight validation, and click Execute Batch."
          />
        ) : (
          <div className="space-y-5">
            {/* Summary Strip */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
              <div className="rounded-md border border-slate-800 bg-[#0b1220] p-3">
                <p className="text-[11px] text-slate-400">Total Items</p>
                <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-slate-100">
                  {batchResult.summary.total}
                </p>
              </div>
              <div className="rounded-md border border-slate-800 bg-[#0b1220] p-3">
                <p className="text-[11px] text-slate-400">Succeeded</p>
                <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-emerald-400">
                  {batchResult.summary.succeeded}
                </p>
              </div>
              <div className="rounded-md border border-slate-800 bg-[#0b1220] p-3">
                <p className="text-[11px] text-slate-400">Invalid Inputs</p>
                <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-amber-400">
                  {batchResult.summary.invalid_inputs}
                </p>
              </div>
              <div className="rounded-md border border-slate-800 bg-[#0b1220] p-3">
                <p className="text-[11px] text-slate-400">Calc Errors</p>
                <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-rose-400">
                  {batchResult.summary.calculation_errors}
                </p>
              </div>
              <div className="rounded-md border border-slate-800 bg-[#0b1220] p-3">
                <p className="text-[11px] text-slate-400">Compute Time</p>
                <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-blue-400">
                  {formatNumber(batchResult.summary.compute_time_ms, 2)} ms
                </p>
              </div>
            </div>

            {/* Filter */}
            <div className="flex items-center justify-between gap-3">
              <div className="inline-flex rounded-md border border-slate-800 bg-[#0b1220] p-0.5 text-xs">
                {(['ALL', 'OK', 'FAILED'] as const).map((tab) => (
                  <button
                    key={tab}
                    type="button"
                    onClick={() => setStatusFilter(tab)}
                    className={`rounded px-3 py-1 font-medium transition-colors ${
                      statusFilter === tab
                        ? 'bg-blue-600 text-white'
                        : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {tab === 'ALL'
                      ? `All (${batchResult.results.length})`
                      : tab === 'OK'
                        ? `Succeeded (${batchResult.summary.succeeded})`
                        : `Failed (${batchResult.summary.failed})`}
                  </button>
                ))}
              </div>
              <span className="font-mono text-xs text-slate-400">
                Mode: {batchResult.execution_mode}
              </span>
            </div>

            {/* Table */}
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-800 text-[11px] font-medium uppercase tracking-wider text-slate-400">
                    <th className="pb-2.5 pr-3">Item ID</th>
                    <th className="pb-2.5 pr-3">Status</th>
                    <th className="pb-2.5 pr-3 text-right">Clean Price</th>
                    <th className="pb-2.5 pr-3 text-right">Dirty Price</th>
                    <th className="pb-2.5 pr-3 text-right">Accrued</th>
                    <th className="pb-2.5 pr-3 text-right">Mod. Dur.</th>
                    <th className="pb-2.5 pr-3 text-right">Convexity</th>
                    <th className="pb-2.5 pr-3 text-right">DV01</th>
                    <th className="pb-2.5">Diagnostics</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70 font-mono tabular-nums">
                  {filteredResults.map((item) => (
                    <tr key={`${item.item_id}-${item.index}`} className="hover:bg-slate-800/35">
                      <td className="py-2.5 pr-3 font-medium text-slate-100">{item.item_id}</td>
                      <td className="py-2.5 pr-3 font-sans">
                        <span
                          className={
                            item.status === 'OK'
                              ? 'text-emerald-400 font-medium'
                              : item.status === 'INVALID_INPUT'
                                ? 'text-amber-400 font-medium'
                                : 'text-rose-400 font-medium'
                          }
                        >
                          {item.status}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 text-right text-slate-200">
                        {formatNumber(item.clean_price, 4)}
                      </td>
                      <td className="py-2.5 pr-3 text-right text-slate-100">
                        {formatNumber(item.dirty_price, 4)}
                      </td>
                      <td className="py-2.5 pr-3 text-right text-slate-400">
                        {formatNumber(item.accrued_interest, 4)}
                      </td>
                      <td className="py-2.5 pr-3 text-right text-slate-200">
                        {formatNumber(item.modified_duration, 4)}
                      </td>
                      <td className="py-2.5 pr-3 text-right text-slate-400">
                        {formatNumber(item.convexity, 2)}
                      </td>
                      <td className="py-2.5 pr-3 text-right text-slate-400">
                        {formatNumber(item.dv01, 6)}
                      </td>
                      <td className="py-2.5 font-sans text-slate-400">
                        {item.error ? (
                          <span className="text-rose-300">
                            [{item.error.code}] {item.error.message}
                          </span>
                        ) : (
                          '—'
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </Panel>
    </div>
  );
}
