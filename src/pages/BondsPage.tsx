import { useCallback, useEffect, useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight, Pencil, Plus, RefreshCw, Search, Trash2, X } from 'lucide-react';
import { api, BondForgeApiError, bondToFormState, buildBondPayload } from '../api/client';
import type {
  ApiErrorInfo,
  BondFormState,
  BusinessDayConvention,
  CompoundingConvention,
  DayCountConvention,
  HolidayCalendar,
  PaginationMeta,
  RegisteredBond,
  ScheduleResponse,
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
  secondaryBtnClass,
  selectClass,
  TableSkeleton,
} from '../components/UiPrimitives';
import type { NavPage } from './DashboardPage';

interface BondsPageProps {
  onNavigate: (page: NavPage, bondId?: string) => void;
}

const INITIAL_FORM: BondFormState = {
  name: '',
  isin: '',
  currency: 'INR',
  face_value: '1000',
  redemption_value: '1000',
  coupon_rate: '0.0725',
  coupon_frequency: 2,
  issue_date: '2025-01-15',
  dated_date: '2025-01-15',
  maturity_date: '2030-01-15',
  first_coupon_date: '',
  last_coupon_date: '',
  day_count_convention: 'ACT_ACT_ICMA',
  compounding_convention: 'PERIODIC',
  business_day_convention: 'UNADJUSTED',
  schedule_direction: 'BACKWARD_FROM_MATURITY',
  adjusted_accrual: false,
  end_of_month: false,
  ex_dividend_days: 0,
  calendar_id: '',
};

const PAGE_SIZE = 15;

export function BondsPage({ onNavigate }: BondsPageProps) {
  const [bonds, setBonds] = useState<RegisteredBond[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta>({
    total: 0,
    limit: PAGE_SIZE,
    offset: 0,
    returned: 0,
    has_more: false,
  });
  const [calendars, setCalendars] = useState<HolidayCalendar[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiErrorInfo | null>(null);

  // Filters & search
  const [searchQuery, setSearchQuery] = useState('');
  const [currencyFilter, setCurrencyFilter] = useState('');
  const [dccFilter, setDccFilter] = useState('');
  const [offset, setOffset] = useState(0);

  // Registration form
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [editingBondId, setEditingBondId] = useState<string | null>(null);
  const [form, setForm] = useState<BondFormState>(INITIAL_FORM);
  const [couponPctInput, setCouponPctInput] = useState('7.25');
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Detail inspector
  const [selectedBond, setSelectedBond] = useState<RegisteredBond | null>(null);
  const [selectedSchedule, setSelectedSchedule] = useState<ScheduleResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [deletingBondId, setDeletingBondId] = useState<string | null>(null);

  const loadBonds = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [bondsRes, calRes] = await Promise.all([
        api.listBonds({
          limit: PAGE_SIZE,
          offset,
          currency: currencyFilter || undefined,
          day_count_convention: dccFilter || undefined,
        }),
        api.listCalendars(50, 0),
      ]);
      setBonds(bondsRes.items);
      setPagination(bondsRes.pagination);
      setCalendars(calRes.items);
    } catch (err) {
      if (err instanceof BondForgeApiError) setError(err.info);
      else setError({ code: 'LOAD_ERROR', message: 'Failed to retrieve registered bonds.' });
    } finally {
      setLoading(false);
    }
  }, [offset, currencyFilter, dccFilter]);

  useEffect(() => {
    void loadBonds();
  }, [loadBonds]);

  const filteredBonds = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return bonds;
    return bonds.filter(
      (b) =>
        b.name.toLowerCase().includes(q) ||
        (b.isin && b.isin.toLowerCase().includes(q)) ||
        b.id.toLowerCase().includes(q),
    );
  }, [bonds, searchQuery]);

  const handleInspectBond = async (bondId: string) => {
    setDetailLoading(true);
    setError(null);
    try {
      const [detail, sched] = await Promise.all([
        api.getBond(bondId),
        api.generateSchedule({ bond_id: bondId }),
      ]);
      setSelectedBond(detail);
      setSelectedSchedule(sched);
    } catch (err) {
      if (err instanceof BondForgeApiError) setError(err.info);
      else setError({ code: 'DETAIL_ERROR', message: 'Failed to load bond details.' });
    } finally {
      setDetailLoading(false);
    }
  };

  const handleEditBond = async (bondId: string) => {
    setError(null);
    setFormError(null);
    try {
      const bond = await api.getBond(bondId);
      setForm(bondToFormState(bond));
      setCouponPctInput((Number(bond.coupon_rate) * 100).toString());
      setEditingBondId(bond.id);
      setShowCreateForm(true);
    } catch (err) {
      if (err instanceof BondForgeApiError) setError(err.info);
      else setError({ code: 'BOND_LOAD_ERROR', message: 'Failed to load bond for editing.' });
    }
  };

  const handleDeleteBond = async (bond: RegisteredBond) => {
    if (!window.confirm(`Delete "${bond.name}"? Persisted valuations may prevent deletion.`)) return;
    setDeletingBondId(bond.id);
    setError(null);
    try {
      await api.deleteBond(bond.id);
      if (selectedBond?.id === bond.id) {
        setSelectedBond(null);
        setSelectedSchedule(null);
      }
      if (editingBondId === bond.id) {
        setShowCreateForm(false);
        setEditingBondId(null);
      }
      await loadBonds();
    } catch (err) {
      if (err instanceof BondForgeApiError) setError(err.info);
      else setError({ code: 'BOND_DELETE_ERROR', message: 'Failed to delete bond instrument.' });
    } finally {
      setDeletingBondId(null);
    }
  };

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    setError(null);

    if (!form.name.trim()) {
      setFormError('Instrument name is required.');
      return;
    }
    const faceNum = Number(form.face_value);
    if (!Number.isFinite(faceNum) || faceNum <= 0) {
      setFormError('Face value must be a positive number.');
      return;
    }
    const couponPct = Number(couponPctInput);
    if (!Number.isFinite(couponPct) || couponPct < 0 || couponPct > 200) {
      setFormError('Annual coupon rate must be between 0% and 200%.');
      return;
    }
    if (form.coupon_frequency === 0 && couponPct !== 0) {
      setFormError('Zero-coupon bonds must have a 0% coupon rate.');
      return;
    }
    if (form.maturity_date <= form.dated_date) {
      setFormError('Maturity date must be strictly after dated date.');
      return;
    }
    if (form.isin.trim() && form.isin.trim().length !== 12) {
      setFormError('ISIN must be exactly 12 characters if provided.');
      return;
    }

    const decimalCoupon = (couponPct / 100).toFixed(8).replace(/0+$/, '').replace(/\.$/, '') || '0';
    setSubmitting(true);
    try {
      const body = buildBondPayload({ ...form, coupon_rate: decimalCoupon });
      const saved = editingBondId
        ? await api.updateBond(editingBondId, body)
        : await api.registerBond(body);
      setShowCreateForm(false);
      setEditingBondId(null);
      setForm(INITIAL_FORM);
      setCouponPctInput('7.25');
      setOffset(0);
      await loadBonds();
      await handleInspectBond(saved.id);
    } catch (err) {
      if (err instanceof BondForgeApiError) setError(err.info);
      else setError({ code: 'REGISTER_ERROR', message: 'Failed to register bond instrument.' });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-100">Bond Management</h1>
          <p className="mt-1 text-xs text-slate-400">
            Register fixed-rate and zero-coupon instruments, inspect contractual schedules, and launch valuations.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button type="button" onClick={() => void loadBonds()} className={secondaryBtnClass} disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
          <button
            type="button"
            onClick={() => {
              if (showCreateForm) {
                setShowCreateForm(false);
                setEditingBondId(null);
                setForm(INITIAL_FORM);
                setCouponPctInput('7.25');
                setFormError(null);
              } else {
                setEditingBondId(null);
                setShowCreateForm(true);
              }
            }}
            className={primaryBtnClass}
          >
            {showCreateForm ? <X className="h-4 w-4" /> : <Plus className="h-4 w-4" />}
            {showCreateForm ? 'Close Form' : 'Register Bond'}
          </button>
        </div>
      </div>

      <ErrorBanner error={error} onDismiss={() => setError(null)} />

      {/* Registration Form */}
      {showCreateForm && (
        <Panel
          title={editingBondId ? 'Update Bond Instrument' : 'Register New Bond Instrument'}
          subtitle="All contractual term-sheet rules are validated before persistence"
        >
          <form onSubmit={handleRegister} className="space-y-4">
            {formError && (
              <div className="rounded-md border border-amber-500/35 bg-amber-950/30 px-3.5 py-2.5 text-xs text-amber-200">
                {formError}
              </div>
            )}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="sm:col-span-2">
                <label className={labelClass} htmlFor="reg-name">
                  Instrument Name
                </label>
                <input
                  id="reg-name"
                  type="text"
                  required
                  placeholder="e.g. 7.25% Sovereign Bond 2030"
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  className={inputClass}
                />
              </div>
              <div>
                <label className={labelClass} htmlFor="reg-isin">
                  ISIN (Optional, 12 chars)
                </label>
                <input
                  id="reg-isin"
                  type="text"
                  maxLength={12}
                  placeholder="IN0020250011"
                  value={form.isin}
                  onChange={(e) => setForm({ ...form, isin: e.target.value.toUpperCase() })}
                  className={monoInputClass}
                />
              </div>
              <div>
                <label className={labelClass} htmlFor="reg-currency">
                  Currency
                </label>
                <input
                  id="reg-currency"
                  type="text"
                  maxLength={3}
                  required
                  value={form.currency}
                  onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })}
                  className={monoInputClass}
                />
              </div>

              <div>
                <label className={labelClass} htmlFor="reg-face">
                  Face Value
                </label>
                <input
                  id="reg-face"
                  type="text"
                  required
                  value={form.face_value}
                  onChange={(e) => setForm({ ...form, face_value: e.target.value, redemption_value: e.target.value })}
                  className={monoInputClass}
                />
              </div>
              <div>
                <label className={labelClass} htmlFor="reg-coupon">
                  Annual Coupon Rate (%)
                </label>
                <input
                  id="reg-coupon"
                  type="text"
                  required
                  value={couponPctInput}
                  onChange={(e) => setCouponPctInput(e.target.value)}
                  className={monoInputClass}
                />
              </div>
              <div>
                <label className={labelClass} htmlFor="reg-freq">
                  Coupon Frequency
                </label>
                <select
                  id="reg-freq"
                  value={form.coupon_frequency}
                  onChange={(e) => {
                    const freq = Number(e.target.value) as 0 | 1 | 2 | 4 | 12;
                    setForm({ ...form, coupon_frequency: freq });
                    if (freq === 0) setCouponPctInput('0');
                  }}
                  className={selectClass}
                >
                  <option value={1}>Annual (1×)</option>
                  <option value={2}>Semiannual (2×)</option>
                  <option value={4}>Quarterly (4×)</option>
                  <option value={12}>Monthly (12×)</option>
                  <option value={0}>Zero-Coupon</option>
                </select>
              </div>
              <div>
                <label className={labelClass} htmlFor="reg-dcc">
                  Day-Count Convention
                </label>
                <select
                  id="reg-dcc"
                  value={form.day_count_convention}
                  onChange={(e) => setForm({ ...form, day_count_convention: e.target.value as DayCountConvention })}
                  className={selectClass}
                >
                  {(Object.keys(DAY_COUNT_LABELS) as DayCountConvention[]).map((dcc) => (
                    <option key={dcc} value={dcc}>
                      {DAY_COUNT_LABELS[dcc]}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className={labelClass} htmlFor="reg-issue">
                  Issue Date
                </label>
                <input
                  id="reg-issue"
                  type="date"
                  required
                  value={form.issue_date}
                  onChange={(e) => setForm({ ...form, issue_date: e.target.value, dated_date: e.target.value })}
                  className={monoInputClass}
                />
              </div>
              <div>
                <label className={labelClass} htmlFor="reg-maturity">
                  Maturity Date
                </label>
                <input
                  id="reg-maturity"
                  type="date"
                  required
                  value={form.maturity_date}
                  onChange={(e) => setForm({ ...form, maturity_date: e.target.value })}
                  className={monoInputClass}
                />
              </div>
              <div>
                <label className={labelClass} htmlFor="reg-comp">
                  Compounding
                </label>
                <select
                  id="reg-comp"
                  value={form.compounding_convention}
                  onChange={(e) =>
                    setForm({ ...form, compounding_convention: e.target.value as CompoundingConvention })
                  }
                  className={selectClass}
                >
                  <option value="PERIODIC">Periodic (Frequency-Matched)</option>
                  <option value="ANNUAL">Annual Effective</option>
                  <option value="CONTINUOUS">Continuous</option>
                </select>
              </div>
              <div>
                <label className={labelClass} htmlFor="reg-bdc">
                  Business-Day Convention
                </label>
                <select
                  id="reg-bdc"
                  value={form.business_day_convention}
                  onChange={(e) =>
                    setForm({ ...form, business_day_convention: e.target.value as BusinessDayConvention })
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
                <label className={labelClass} htmlFor="reg-first">
                  First Coupon Date (Stub, Optional)
                </label>
                <input
                  id="reg-first"
                  type="date"
                  value={form.first_coupon_date}
                  onChange={(e) => setForm({ ...form, first_coupon_date: e.target.value })}
                  className={monoInputClass}
                />
              </div>
              <div>
                <label className={labelClass} htmlFor="reg-cal">
                  Holiday Calendar
                </label>
                <select
                  id="reg-cal"
                  value={form.calendar_id}
                  onChange={(e) => setForm({ ...form, calendar_id: e.target.value })}
                  className={selectClass}
                >
                  <option value="">None (Weekends Only)</option>
                  {calendars.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.code} — {c.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className={labelClass} htmlFor="reg-exdiv">
                  Ex-Dividend Days
                </label>
                <input
                  id="reg-exdiv"
                  type="number"
                  min={0}
                  max={60}
                  value={form.ex_dividend_days}
                  onChange={(e) => setForm({ ...form, ex_dividend_days: Number(e.target.value) || 0 })}
                  className={monoInputClass}
                />
              </div>
              <div className="flex items-end gap-4 pb-2">
                <label className="inline-flex items-center gap-2 text-xs text-slate-300">
                  <input
                    type="checkbox"
                    checked={form.end_of_month}
                    onChange={(e) => setForm({ ...form, end_of_month: e.target.checked })}
                    className="rounded border-slate-600 bg-[#0b1220] text-blue-600 focus:ring-blue-500"
                  />
                  End of Month
                </label>
                <label className="inline-flex items-center gap-2 text-xs text-slate-300">
                  <input
                    type="checkbox"
                    checked={form.adjusted_accrual}
                    onChange={(e) => setForm({ ...form, adjusted_accrual: e.target.checked })}
                    className="rounded border-slate-600 bg-[#0b1220] text-blue-600 focus:ring-blue-500"
                  />
                  Adjusted Accrual
                </label>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2.5 border-t border-slate-800/80 pt-4">
              <button
                type="button"
                onClick={() => {
                  setShowCreateForm(false);
                  setEditingBondId(null);
                  setForm(INITIAL_FORM);
                  setCouponPctInput('7.25');
                }}
                className={secondaryBtnClass}
              >
                Cancel
              </button>
              <button type="submit" disabled={submitting} className={primaryBtnClass}>
                {submitting ? (editingBondId ? 'Updating…' : 'Registering…') : editingBondId ? 'Save Changes' : 'Save Instrument'}
              </button>
            </div>
          </form>
        </Panel>
      )}

      {/* Search, Filter & Registry Table */}
      <Panel
        title="Registered Instruments"
        subtitle={`${pagination.total} total ${pagination.total === 1 ? 'instrument' : 'instruments'} in registry`}
      >
        <div className="mb-4 grid grid-cols-1 gap-3 md:grid-cols-4">
          <div className="relative md:col-span-2">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
            <input
              type="text"
              placeholder="Search by instrument name, ISIN, or UUID…"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className={`${inputClass} pl-9`}
            />
          </div>
          <select
            aria-label="Filter by currency"
            value={currencyFilter}
            onChange={(e) => {
              setCurrencyFilter(e.target.value);
              setOffset(0);
            }}
            className={selectClass}
          >
            <option value="">All Currencies</option>
            <option value="INR">INR</option>
            <option value="USD">USD</option>
            <option value="EUR">EUR</option>
            <option value="GBP">GBP</option>
          </select>
          <select
            aria-label="Filter by day-count convention"
            value={dccFilter}
            onChange={(e) => {
              setDccFilter(e.target.value);
              setOffset(0);
            }}
            className={selectClass}
          >
            <option value="">All Day-Count Conventions</option>
            {(Object.keys(DAY_COUNT_LABELS) as DayCountConvention[]).map((dcc) => (
              <option key={dcc} value={dcc}>
                {DAY_COUNT_LABELS[dcc]}
              </option>
            ))}
          </select>
        </div>

        {loading ? (
          <TableSkeleton rows={5} cols={7} />
        ) : filteredBonds.length === 0 ? (
          <EmptyState
            title={pagination.total === 0 ? 'No bonds registered yet' : 'No matching bonds found'}
            description={
              pagination.total === 0
                ? 'Register your first fixed-rate or zero-coupon bond to store its term sheet and price it across analytics views.'
                : 'Adjust your search query or clear filters to inspect registered instruments.'
            }
            action={
              pagination.total === 0 ? (
                <button type="button" onClick={() => setShowCreateForm(true)} className={primaryBtnClass}>
                  Register First Bond
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => {
                    setSearchQuery('');
                    setCurrencyFilter('');
                    setDccFilter('');
                    setOffset(0);
                  }}
                  className={secondaryBtnClass}
                >
                  Clear Filters
                </button>
              )
            }
          />
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-800 text-slate-400">
                    <th className="py-2.5 pr-4 font-medium">Instrument</th>
                    <th className="py-2.5 px-3 font-medium">ISIN</th>
                    <th className="py-2.5 px-3 text-right font-medium">Coupon</th>
                    <th className="py-2.5 px-3 font-medium">Maturity</th>
                    <th className="py-2.5 px-3 text-right font-medium">Face Value</th>
                    <th className="py-2.5 px-3 font-medium">Frequency</th>
                    <th className="py-2.5 px-3 font-medium">Day Count</th>
                    <th className="py-2.5 pl-3 text-right font-medium">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {filteredBonds.map((bond) => (
                    <tr
                      key={bond.id}
                      className={`transition-colors hover:bg-slate-800/35 ${
                        selectedBond?.id === bond.id ? 'bg-blue-950/25' : ''
                      }`}
                    >
                      <td className="py-3 pr-4">
                        <button
                          type="button"
                          onClick={() => void handleInspectBond(bond.id)}
                          className="text-left font-medium text-slate-100 hover:text-blue-400"
                        >
                          {bond.name}
                        </button>
                        <div className="mt-0.5 text-[11px] text-slate-500">
                          {bond.currency} · {bond.compounding_convention}
                        </div>
                      </td>
                      <td className="py-3 px-3 font-mono tabular-nums text-slate-300">
                        {bond.isin ?? '—'}
                      </td>
                      <td className="py-3 px-3 text-right font-mono tabular-nums text-slate-100">
                        {formatPercent(bond.coupon_rate, 3)}
                      </td>
                      <td className="py-3 px-3 font-mono tabular-nums text-slate-300">{bond.maturity_date}</td>
                      <td className="py-3 px-3 text-right font-mono tabular-nums text-slate-100">
                        {formatNumber(bond.face_value, 2)}
                      </td>
                      <td className="py-3 px-3 text-slate-300">
                        {FREQUENCY_LABELS[bond.coupon_frequency] ?? `${bond.coupon_frequency}×`}
                      </td>
                      <td className="py-3 px-3 text-slate-400">
                        {DAY_COUNT_LABELS[bond.day_count_convention]}
                      </td>
                      <td className="py-3 pl-3 text-right">
                        <div className="inline-flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => void handleInspectBond(bond.id)}
                            className="text-xs font-medium text-slate-300 hover:text-white"
                          >
                            Details
                          </button>
                          <span className="text-slate-700" aria-hidden="true">
                            ·
                          </span>
                          <button
                            type="button"
                            onClick={() => onNavigate('calculator', bond.id)}
                            className="text-xs font-medium text-blue-400 hover:text-blue-300"
                          >
                            Price
                          </button>
                          <span className="text-slate-700" aria-hidden="true">
                            ·
                          </span>
                          <button
                            type="button"
                            onClick={() => onNavigate('analytics', bond.id)}
                            className="text-xs font-medium text-blue-400 hover:text-blue-300"
                          >
                            Analyze
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleEditBond(bond.id)}
                            className="inline-flex items-center gap-1 text-xs font-medium text-slate-300 hover:text-white"
                          >
                            <Pencil className="h-3 w-3" />
                            Edit
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleDeleteBond(bond)}
                            disabled={deletingBondId === bond.id}
                            className="inline-flex items-center gap-1 text-xs font-medium text-rose-300 hover:text-rose-200 disabled:opacity-50"
                          >
                            <Trash2 className="h-3 w-3" />
                            {deletingBondId === bond.id ? 'Deleting…' : 'Delete'}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Pagination Footer */}
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-800/80 pt-3 text-xs text-slate-400">
              <span className="font-mono tabular-nums">
                Showing {pagination.total === 0 ? 0 : pagination.offset + 1}–
                {pagination.offset + pagination.returned} of {pagination.total}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                  className={`${secondaryBtnClass} px-3 py-1.5 text-xs`}
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Previous
                </button>
                <button
                  type="button"
                  disabled={!pagination.has_more}
                  onClick={() => setOffset(offset + PAGE_SIZE)}
                  className={`${secondaryBtnClass} px-3 py-1.5 text-xs`}
                >
                  Next
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </>
        )}
      </Panel>

      {/* Bond Detail Inspector */}
      {(selectedBond || detailLoading) && (
        <Panel
          title={selectedBond ? `Instrument Detail — ${selectedBond.name}` : 'Loading Instrument Detail'}
          subtitle={
            selectedBond
              ? `ID ${selectedBond.id} · ${selectedBond.isin ? `ISIN ${selectedBond.isin} · ` : ''}Registered ${selectedBond.created_at.slice(0, 10)}`
              : undefined
          }
          action={
            selectedBond ? (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => onNavigate('calculator', selectedBond.id)}
                  className={primaryBtnClass}
                >
                  Open in Pricing Calculator
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setSelectedBond(null);
                    setSelectedSchedule(null);
                  }}
                  className={secondaryBtnClass}
                >
                  Close
                </button>
              </div>
            ) : undefined
          }
        >
          {detailLoading || !selectedBond ? (
            <TableSkeleton rows={4} cols={4} />
          ) : (
            <div className="space-y-6">
              <div className="grid grid-cols-2 gap-x-6 gap-y-4 border-b border-slate-800/80 pb-5 text-xs sm:grid-cols-4">
                <div>
                  <div className="text-slate-400">Face / Redemption</div>
                  <div className="mt-1 font-mono tabular-nums text-sm text-slate-100">
                    {formatNumber(selectedBond.face_value, 2)} / {formatNumber(selectedBond.redemption_value, 2)}{' '}
                    {selectedBond.currency}
                  </div>
                </div>
                <div>
                  <div className="text-slate-400">Coupon Rate &amp; Frequency</div>
                  <div className="mt-1 font-mono tabular-nums text-sm text-slate-100">
                    {formatPercent(selectedBond.coupon_rate, 4)} · {FREQUENCY_LABELS[selectedBond.coupon_frequency]}
                  </div>
                </div>
                <div>
                  <div className="text-slate-400">Issue / Maturity</div>
                  <div className="mt-1 font-mono tabular-nums text-sm text-slate-100">
                    {selectedBond.issue_date} → {selectedBond.maturity_date}
                  </div>
                </div>
                <div>
                  <div className="text-slate-400">Conventions</div>
                  <div className="mt-1 text-sm text-slate-200">
                    {DAY_COUNT_LABELS[selectedBond.day_count_convention]} · {selectedBond.compounding_convention}
                  </div>
                </div>
              </div>

              {selectedSchedule && (
                <div>
                  <div className="mb-3 flex items-center justify-between text-xs">
                    <h3 className="font-semibold text-slate-200">Contractual Cash-Flow Schedule</h3>
                    <span className="font-mono tabular-nums text-slate-400">
                      {selectedSchedule.total_periods} scheduled{' '}
                      {selectedSchedule.total_periods === 1 ? 'period' : 'periods'}
                    </span>
                  </div>
                  <div className="max-h-72 overflow-auto">
                    <table className="w-full border-collapse text-left text-xs">
                      <thead>
                        <tr className="border-b border-slate-800 text-slate-400">
                          <th className="py-2 pr-3 font-medium">#</th>
                          <th className="py-2 px-3 font-medium">Accrual Period</th>
                          <th className="py-2 px-3 font-medium">Payment Date</th>
                          <th className="py-2 px-3 text-right font-medium">DCF</th>
                          <th className="py-2 px-3 text-right font-medium">Coupon</th>
                          <th className="py-2 px-3 text-right font-medium">Principal</th>
                          <th className="py-2 pl-3 text-right font-medium">Total</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                        {selectedSchedule.cashflows.map((cf) => (
                          <tr key={cf.sequence_no} className="hover:bg-slate-800/35">
                            <td className="py-2 pr-3 text-slate-400">{cf.sequence_no}</td>
                            <td className="py-2 px-3 text-slate-300">
                              {cf.accrual_start_date} → {cf.accrual_end_date}
                            </td>
                            <td className="py-2 px-3 text-slate-200">{cf.payment_date}</td>
                            <td className="py-2 px-3 text-right text-slate-400">
                              {formatNumber(cf.day_count_fraction, 6)}
                            </td>
                            <td className="py-2 px-3 text-right text-slate-200">
                              {formatNumber(cf.coupon_amount, 4)}
                            </td>
                            <td className="py-2 px-3 text-right text-slate-200">
                              {formatNumber(cf.principal_amount, 2)}
                            </td>
                            <td className="py-2 pl-3 text-right text-slate-100">
                              {formatNumber(cf.total_cashflow, 4)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}
        </Panel>
      )}
    </div>
  );
}
