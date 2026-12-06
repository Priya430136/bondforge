import type { ReactNode } from 'react';
import type { DayCountConvention } from '../api/types';

export const FREQUENCY_LABELS: Record<number, string> = {
  0: 'Zero-Coupon',
  1: 'Annual (1×)',
  2: 'Semiannual (2×)',
  4: 'Quarterly (4×)',
  12: 'Monthly (12×)',
};

export const DAY_COUNT_LABELS: Record<DayCountConvention, string> = {
  ACT_ACT_ICMA: 'Actual/Actual (ICMA)',
  ACT_ACT_ISDA: 'Actual/Actual (ISDA)',
  ACT_365_FIXED: 'Actual/365 (Fixed)',
  ACT_360: 'Actual/360',
  THIRTY_360_US: '30/360 (US)',
  THIRTY_E_360: '30E/360 (Eurobond)',
};

export const inputClass =
  'w-full rounded-md border border-slate-700/80 bg-[#0b1220] px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500/60 transition-colors';

export const monoInputClass = `${inputClass} font-mono tabular-nums`;

export const selectClass =
  'w-full rounded-md border border-slate-700/80 bg-[#0b1220] px-3 py-2 text-sm text-slate-100 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500/60 transition-colors';

export const primaryBtnClass =
  'inline-flex items-center justify-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-blue-500 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap shrink-0';

export const secondaryBtnClass =
  'inline-flex items-center justify-center gap-2 rounded-md border border-slate-700 bg-[#111a2c] px-4 py-2 text-sm font-medium text-slate-200 transition-colors hover:border-slate-600 hover:bg-slate-800/80 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap shrink-0';

export const labelClass = 'block text-xs font-medium text-slate-400 mb-1.5';

export function formatNumber(value: string | number | null | undefined, decimals = 4): string {
  if (value === null || value === undefined || value === '') return '—';
  const num = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(num)) return '—';
  return num.toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

export function formatPercent(decimalRate: string | number | null | undefined, decimals = 4): string {
  if (decimalRate === null || decimalRate === undefined || decimalRate === '') return '—';
  const num = typeof decimalRate === 'number' ? decimalRate : Number(decimalRate);
  if (!Number.isFinite(num)) return '—';
  return `${(num * 100).toFixed(decimals)}%`;
}

export function sanitizeCsvCell(value: string | number | boolean | null | undefined): string {
  const raw = value === null || value === undefined ? '' : String(value);
  // Prevent CSV formula injection when opened in spreadsheet software
  const safe = /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw;
  if (/[",\n\r]/.test(safe)) {
    return `"${safe.replace(/"/g, '""')}"`;
  }
  return safe;
}

export function Panel({
  title,
  subtitle,
  action,
  children,
  className = '',
}: {
  title?: string;
  subtitle?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-lg border border-slate-800/90 bg-[#111827] ${className}`}>
      {(title || action) && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 px-5 py-3.5">
          <div className="min-w-0">
            {title && <h2 className="text-sm font-semibold text-slate-100">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-xs text-slate-400">{subtitle}</p>}
          </div>
          {action && <div className="flex items-center gap-2 shrink-0">{action}</div>}
        </div>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-12 text-center">
      <h3 className="text-sm font-semibold text-slate-200">{title}</h3>
      <p className="mt-1.5 max-w-md text-xs leading-relaxed text-slate-400">{description}</p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function TableSkeleton({ rows = 5, cols = 6 }: { rows?: number; cols?: number }) {
  return (
    <div className="space-y-2.5 py-2" aria-busy="true" aria-label="Loading data">
      {Array.from({ length: rows }).map((_, rIdx) => (
        <div
          key={rIdx}
          className="grid gap-4 rounded bg-slate-800/35 px-3 py-2.5"
          style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}
        >
          {Array.from({ length: cols }).map((__, cIdx) => (
            <div key={cIdx} className="h-3.5 rounded bg-slate-800/80" />
          ))}
        </div>
      ))}
    </div>
  );
}
