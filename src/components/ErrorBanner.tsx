import { AlertTriangle, X } from 'lucide-react';
import type { ApiErrorInfo } from '../api/types';

interface ErrorBannerProps {
  error: ApiErrorInfo | null;
  onDismiss?: () => void;
}

export function ErrorBanner({ error, onDismiss }: ErrorBannerProps) {
  if (!error) return null;

  const fieldErrors = Array.isArray(error.details?.field_errors)
    ? (error.details.field_errors as Array<{ loc?: string; msg?: string }>)
    : [];

  return (
    <div
      role="alert"
      className="rounded-lg border border-rose-500/35 bg-rose-950/35 px-4 py-3 text-sm text-rose-100"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2.5">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2 text-xs text-rose-300">
              <span className="font-mono font-semibold">{error.code}</span>
              {error.trace_id && (
                <>
                  <span aria-hidden="true">·</span>
                  <span className="font-mono text-rose-300/80">Trace {error.trace_id.slice(0, 8)}</span>
                </>
              )}
            </div>
            <p className="text-sm text-rose-100">{error.message}</p>
            {fieldErrors.length > 0 && (
              <ul className="mt-1.5 space-y-1 border-t border-rose-500/20 pt-1.5 font-mono text-xs text-rose-200/90">
                {fieldErrors.slice(0, 6).map((fe, idx) => (
                  <li key={idx}>
                    {fe.loc ? `${fe.loc}: ` : ''}
                    {fe.msg}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
        {onDismiss && (
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss error"
            className="rounded p-1 text-rose-300 transition-colors hover:bg-rose-900/40 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>
    </div>
  );
}
