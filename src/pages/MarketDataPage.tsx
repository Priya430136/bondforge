import { useCallback, useEffect, useState } from 'react';
import { Plus, RefreshCw, Trash2 } from 'lucide-react';
import { api, BondForgeApiError } from '../api/client';
import type {
  ApiErrorInfo,
  CompoundingConvention,
  DayCountConvention,
  ExtrapolationPolicy,
  HolidayCalendar,
  InterpolationMethod,
  MarketSnapshot,
} from '../api/types';
import { ErrorBanner } from '../components/ErrorBanner';
import {
  DAY_COUNT_LABELS,
  EmptyState,
  inputClass,
  labelClass,
  monoInputClass,
  Panel,
  primaryBtnClass,
  secondaryBtnClass,
  selectClass,
  TableSkeleton,
} from '../components/UiPrimitives';

interface HolidayDraft {
  holiday_date: string;
  description: string;
}

interface CurvePointDraft {
  tenor_years: string;
  rate: string;
}

const WEEKDAYS = [
  { value: 0, label: 'Mon' },
  { value: 1, label: 'Tue' },
  { value: 2, label: 'Wed' },
  { value: 3, label: 'Thu' },
  { value: 4, label: 'Fri' },
  { value: 5, label: 'Sat' },
  { value: 6, label: 'Sun' },
];

export function MarketDataPage() {
  const [calendars, setCalendars] = useState<HolidayCalendar[]>([]);
  const [snapshots, setSnapshots] = useState<MarketSnapshot[]>([]);
  const [loading, setLoading] = useState(true);
  const [savingCalendar, setSavingCalendar] = useState(false);
  const [savingSnapshot, setSavingSnapshot] = useState(false);
  const [error, setError] = useState<ApiErrorInfo | null>(null);
  const [calendarFormError, setCalendarFormError] = useState<string | null>(null);
  const [snapshotFormError, setSnapshotFormError] = useState<string | null>(null);

  const [calendarCode, setCalendarCode] = useState('');
  const [calendarName, setCalendarName] = useState('');
  const [weekendDays, setWeekendDays] = useState<number[]>([5, 6]);
  const [holidayDate, setHolidayDate] = useState('');
  const [holidayDescription, setHolidayDescription] = useState('');
  const [holidays, setHolidays] = useState<HolidayDraft[]>([]);

  const [snapshotName, setSnapshotName] = useState('');
  const [asOfDate, setAsOfDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [interpolation, setInterpolation] = useState<InterpolationMethod>('LINEAR_ZERO');
  const [extrapolation, setExtrapolation] = useState<ExtrapolationPolicy>('REJECT');
  const [compounding, setCompounding] = useState<CompoundingConvention>('ANNUAL');
  const [dayCount, setDayCount] = useState<DayCountConvention>('ACT_365_FIXED');
  const [curvePoints, setCurvePoints] = useState<CurvePointDraft[]>([]);

  const loadMarketData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [calendarResponse, snapshotResponse] = await Promise.all([
        api.listCalendars(100, 0),
        api.listMarketSnapshots(100, 0),
      ]);
      setCalendars(calendarResponse.items);
      setSnapshots(snapshotResponse.items);
    } catch (err) {
      setError(
        err instanceof BondForgeApiError
          ? err.info
          : { code: 'MARKET_DATA_LOAD_ERROR', message: 'Failed to load market data.' },
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadMarketData();
  }, [loadMarketData]);

  const handleAddHoliday = () => {
    setCalendarFormError(null);
    if (!holidayDate) {
      setCalendarFormError('Choose a holiday date before adding it.');
      return;
    }
    if (holidays.some((holiday) => holiday.holiday_date === holidayDate)) {
      setCalendarFormError('That holiday date is already in the calendar.');
      return;
    }
    setHolidays((current) => [
      ...current,
      { holiday_date: holidayDate, description: holidayDescription.trim() },
    ].sort((a, b) => a.holiday_date.localeCompare(b.holiday_date)));
    setHolidayDate('');
    setHolidayDescription('');
  };

  const handleCreateCalendar = async (event: React.FormEvent) => {
    event.preventDefault();
    setCalendarFormError(null);
    setError(null);
    if (!calendarCode.trim() || !calendarName.trim()) {
      setCalendarFormError('Calendar code and name are required.');
      return;
    }
    setSavingCalendar(true);
    try {
      await api.createCalendar({
        code: calendarCode.trim().toUpperCase(),
        name: calendarName.trim(),
        weekend_days: [...weekendDays].sort((a, b) => a - b),
        holidays: holidays.map(({ holiday_date, description }) => ({
          holiday_date,
          description: description || null,
        })),
      });
      setCalendarCode('');
      setCalendarName('');
      setWeekendDays([5, 6]);
      setHolidays([]);
      await loadMarketData();
    } catch (err) {
      if (err instanceof BondForgeApiError) setError(err.info);
      else setCalendarFormError('Failed to create holiday calendar.');
    } finally {
      setSavingCalendar(false);
    }
  };

  const handleCreateSnapshot = async (event: React.FormEvent) => {
    event.preventDefault();
    setSnapshotFormError(null);
    setError(null);
    if (!snapshotName.trim() || !asOfDate) {
      setSnapshotFormError('Snapshot name and as-of date are required.');
      return;
    }
    if (curvePoints.length === 0 || curvePoints.some((point) => !point.tenor_years || !point.rate)) {
      setSnapshotFormError('Add at least one complete tenor and rate point.');
      return;
    }
    const tenors = curvePoints.map((point) => Number(point.tenor_years));
    if (tenors.some((tenor) => !Number.isFinite(tenor) || tenor <= 0)) {
      setSnapshotFormError('Tenors must be positive finite numbers.');
      return;
    }
    if (new Set(tenors).size !== tenors.length) {
      setSnapshotFormError('Each tenor must be unique.');
      return;
    }
    if (curvePoints.some((point) => !Number.isFinite(Number(point.rate)))) {
      setSnapshotFormError('Rates must be finite decimal values.');
      return;
    }

    setSavingSnapshot(true);
    try {
      await api.createMarketSnapshot({
        name: snapshotName.trim(),
        as_of_date: asOfDate,
        curve_type: 'ZERO_CURVE',
        interpolation_method: interpolation,
        extrapolation_policy: extrapolation,
        compounding_convention: compounding,
        day_count_convention: dayCount,
        points: curvePoints.map((point) => ({
          tenor_years: point.tenor_years.trim(),
          rate: point.rate.trim(),
        })),
      });
      setSnapshotName('');
      setCurvePoints([]);
      setAsOfDate(new Date().toISOString().slice(0, 10));
      await loadMarketData();
    } catch (err) {
      if (err instanceof BondForgeApiError) setError(err.info);
      else setSnapshotFormError('Failed to create yield-curve snapshot.');
    } finally {
      setSavingSnapshot(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-100">Market Data</h1>
          <p className="mt-1 text-xs text-slate-400">
            Manage contractual holiday calendars and zero-coupon curve snapshots stored by the BondForge API.
          </p>
        </div>
        <button type="button" onClick={() => void loadMarketData()} className={secondaryBtnClass} disabled={loading}>
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      <ErrorBanner error={error} onDismiss={() => setError(null)} />

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <Panel title="Create Holiday Calendar" subtitle="Calendar data is applied to bond business-day rules">
          <form onSubmit={handleCreateCalendar} className="space-y-4">
            {calendarFormError && <p role="alert" className="text-xs text-amber-300">{calendarFormError}</p>}
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className={labelClass}>
                Code
                <input
                  required
                  value={calendarCode}
                  onChange={(event) => setCalendarCode(event.target.value)}
                  className={`${monoInputClass} mt-1`}
                  maxLength={32}
                />
              </label>
              <label className={labelClass}>
                Calendar Name
                <input
                  required
                  value={calendarName}
                  onChange={(event) => setCalendarName(event.target.value)}
                  className={`${inputClass} mt-1`}
                  maxLength={128}
                />
              </label>
            </div>

            <fieldset>
              <legend className={labelClass}>Weekend Days</legend>
              <div className="flex flex-wrap gap-3">
                {WEEKDAYS.map((day) => (
                  <label key={day.value} className="inline-flex items-center gap-1.5 text-xs text-slate-300">
                    <input
                      type="checkbox"
                      checked={weekendDays.includes(day.value)}
                      onChange={(event) =>
                        setWeekendDays((current) =>
                          event.target.checked
                            ? [...current, day.value]
                            : current.filter((value) => value !== day.value),
                        )
                      }
                      className="accent-blue-500"
                    />
                    {day.label}
                  </label>
                ))}
              </div>
            </fieldset>

            <div>
              <p className={labelClass}>Holidays</p>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_1.5fr_auto]">
                <input
                  type="date"
                  value={holidayDate}
                  onChange={(event) => setHolidayDate(event.target.value)}
                  className={inputClass}
                  aria-label="Holiday date"
                />
                <input
                  value={holidayDescription}
                  onChange={(event) => setHolidayDescription(event.target.value)}
                  className={inputClass}
                  placeholder="Description (optional)"
                  maxLength={128}
                  aria-label="Holiday description"
                />
                <button type="button" onClick={handleAddHoliday} className={secondaryBtnClass}>
                  <Plus className="h-3.5 w-3.5" />
                  Add date
                </button>
              </div>
              {holidays.length > 0 && (
                <ul className="mt-3 space-y-1.5">
                  {holidays.map((holiday) => (
                    <li
                      key={holiday.holiday_date}
                      className="flex items-center justify-between rounded border border-slate-800 px-3 py-2 text-xs"
                    >
                      <span className="font-mono text-slate-200">
                        {holiday.holiday_date}
                        {holiday.description ? ` · ${holiday.description}` : ''}
                      </span>
                      <button
                        type="button"
                        onClick={() => setHolidays((current) => current.filter((item) => item !== holiday))}
                        className="text-slate-400 hover:text-rose-300"
                        aria-label={`Remove holiday ${holiday.holiday_date}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <button type="submit" className={primaryBtnClass} disabled={savingCalendar}>
              {savingCalendar ? 'Saving…' : 'Create Calendar'}
            </button>
          </form>
        </Panel>

        <Panel title="Create Zero-Coupon Curve Snapshot" subtitle="Rates are decimal fractions; for example, 0.05 means 5%">
          <form onSubmit={handleCreateSnapshot} className="space-y-4">
            {snapshotFormError && <p role="alert" className="text-xs text-amber-300">{snapshotFormError}</p>}
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className={labelClass}>
                Snapshot Name
                <input
                  required
                  value={snapshotName}
                  onChange={(event) => setSnapshotName(event.target.value)}
                  className={`${inputClass} mt-1`}
                  maxLength={128}
                />
              </label>
              <label className={labelClass}>
                As-of Date
                <input
                  type="date"
                  required
                  value={asOfDate}
                  onChange={(event) => setAsOfDate(event.target.value)}
                  className={`${inputClass} mt-1`}
                />
              </label>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className={labelClass}>
                Interpolation
                <select
                  value={interpolation}
                  onChange={(event) => setInterpolation(event.target.value as InterpolationMethod)}
                  className={selectClass}
                >
                  <option value="LINEAR_ZERO">Linear zero</option>
                  <option value="LOG_LINEAR_DF">Log-linear discount factor</option>
                  <option value="CUBIC_SPLINE_ZERO">Cubic spline zero</option>
                </select>
              </label>
              <label className={labelClass}>
                Extrapolation
                <select
                  value={extrapolation}
                  onChange={(event) => setExtrapolation(event.target.value as ExtrapolationPolicy)}
                  className={selectClass}
                >
                  <option value="REJECT">Reject outside curve</option>
                  <option value="FLAT">Flat zero-rate extrapolation</option>
                </select>
              </label>
              <label className={labelClass}>
                Compounding
                <select
                  value={compounding}
                  onChange={(event) => setCompounding(event.target.value as CompoundingConvention)}
                  className={selectClass}
                >
                  <option value="ANNUAL">Annual</option>
                  <option value="PERIODIC">Periodic</option>
                  <option value="CONTINUOUS">Continuous</option>
                </select>
              </label>
              <label className={labelClass}>
                Day Count
                <select
                  value={dayCount}
                  onChange={(event) => setDayCount(event.target.value as DayCountConvention)}
                  className={selectClass}
                >
                  {(Object.keys(DAY_COUNT_LABELS) as DayCountConvention[]).map((convention) => (
                    <option key={convention} value={convention}>{DAY_COUNT_LABELS[convention]}</option>
                  ))}
                </select>
              </label>
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <p className={labelClass}>Tenor / Zero Rate Points</p>
                <button
                  type="button"
                  onClick={() => setCurvePoints((current) => [...current, { tenor_years: '', rate: '' }])}
                  className={secondaryBtnClass}
                >
                  <Plus className="h-3.5 w-3.5" />
                  Add knot
                </button>
              </div>
              {curvePoints.map((point, index) => (
                <div key={index} className="grid grid-cols-[1fr_1fr_auto] gap-2">
                  <input
                    value={point.tenor_years}
                    onChange={(event) =>
                      setCurvePoints((current) =>
                        current.map((item, itemIndex) =>
                          itemIndex === index ? { ...item, tenor_years: event.target.value } : item,
                        ),
                      )
                    }
                    className={monoInputClass}
                    placeholder="Tenor (years)"
                    aria-label={`Tenor for curve point ${index + 1}`}
                  />
                  <input
                    value={point.rate}
                    onChange={(event) =>
                      setCurvePoints((current) =>
                        current.map((item, itemIndex) =>
                          itemIndex === index ? { ...item, rate: event.target.value } : item,
                        ),
                      )
                    }
                    className={monoInputClass}
                    placeholder="Zero rate"
                    aria-label={`Rate for curve point ${index + 1}`}
                  />
                  <button
                    type="button"
                    onClick={() => setCurvePoints((current) => current.filter((_, itemIndex) => itemIndex !== index))}
                    className="rounded border border-slate-800 px-3 text-slate-400 hover:text-rose-300"
                    aria-label={`Remove curve point ${index + 1}`}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
              {curvePoints.length === 0 && (
                <p className="text-xs text-slate-500">Add one or more tenor/rate knots to define this curve.</p>
              )}
            </div>
            <button type="submit" className={primaryBtnClass} disabled={savingSnapshot}>
              {savingSnapshot ? 'Saving…' : 'Create Snapshot'}
            </button>
          </form>
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <Panel title="Holiday Calendars" subtitle={`${calendars.length} loaded`}>
          {loading ? (
            <TableSkeleton rows={3} cols={4} />
          ) : calendars.length === 0 ? (
            <EmptyState title="No calendars stored" description="Create a calendar above to make it available to bond term sheets." />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-800 text-slate-400">
                    <th className="py-2 pr-3">Code</th><th className="py-2 px-2">Name</th>
                    <th className="py-2 px-2">Weekend</th><th className="py-2 pl-2 text-right">Holidays</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {calendars.map((calendar) => (
                    <tr key={calendar.id}>
                      <td className="py-2 pr-3 font-mono text-slate-200">{calendar.code}</td>
                      <td className="py-2 px-2 text-slate-300">{calendar.name}</td>
                      <td className="py-2 px-2 text-slate-400">
                        {calendar.weekend_days.map((day) => WEEKDAYS[day]?.label ?? day).join(', ') || 'None'}
                      </td>
                      <td className="py-2 pl-2 text-right font-mono text-slate-300">{calendar.holiday_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <Panel title="Market Snapshots" subtitle={`${snapshots.length} loaded`}>
          {loading ? (
            <TableSkeleton rows={3} cols={4} />
          ) : snapshots.length === 0 ? (
            <EmptyState title="No snapshots stored" description="Create a zero-coupon curve snapshot above to use it in pricing." />
          ) : (
            <div className="space-y-3">
              {snapshots.map((snapshot) => (
                <div key={snapshot.id} className="rounded-md border border-slate-800 px-3.5 py-3">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="text-sm font-medium text-slate-100">{snapshot.name}</span>
                    <span className="font-mono text-[11px] text-slate-400">{snapshot.as_of_date} · {snapshot.curve_type}</span>
                  </div>
                  <p className="mt-1 text-[11px] text-slate-500">
                    {snapshot.interpolation_method} · {snapshot.compounding_convention} · {snapshot.day_count_convention}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {snapshot.points.map((point) => (
                      <span key={point.tenor_years} className="rounded bg-slate-800/70 px-2 py-1 font-mono text-[11px] text-slate-300">
                        {point.tenor_years}Y: {point.rate}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Panel>
      </div>
    </div>
  );
}
