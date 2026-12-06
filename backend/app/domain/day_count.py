"""Module 3: Day-Count Convention Calculations.

Implements exact ``Decimal`` accrual day counts and year fractions across six
explicitly defined market convention variants:

1. ``ACT_ACT_ICMA`` (Actual/Actual ICMA / Bond Basis):
   ``DCF = ActualDays(d1, d2) / (m * ActualDays(ref_start, ref_end))``
   where ``m`` is the annual coupon frequency and ``[ref_start, ref_end]`` is the
   notional regular coupon period (supporting short/long irregular stubs).

2. ``ACT_ACT_ISDA`` (Actual/Actual ISDA):
   Splits the interval at January 1 calendar-year boundaries:
   ``DCF = sum_y (DaysInYear_y / (366 if is_leap(y) else 365))``.

3. ``ACT_365_FIXED`` (Actual/365 Fixed):
   ``DCF = ActualDays(d1, d2) / 365`` (fixed 365 denominator even in leap years).

4. ``ACT_360`` (Actual/360 Money Market Basis):
   ``DCF = ActualDays(d1, d2) / 360``.

5. ``THIRTY_360_US`` (30/360 US / NASD Bond Basis):
   Applies US end-of-February and 31st-day rules:
   - If ``d1`` is last day of Feb and ``d2`` is last day of Feb -> ``D2 = 30``.
   - If ``d1`` is last day of Feb -> ``D1 = 30``.
   - If ``D2 == 31`` and ``D1 >= 30`` -> ``D2 = 30``.
   - If ``D1 == 31`` -> ``D1 = 30``.
   ``DCF = (360*(Y2-Y1) + 30*(M2-M1) + (D2-D1)) / 360``.

6. ``THIRTY_E_360`` (30E/360 Eurobond Basis):
   ``D1 = min(d1.day, 30)``, ``D2 = min(d2.day, 30)``.
   ``DCF = (360*(Y2-Y1) + 30*(M2-M1) + (D2-D1)) / 360``.
"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal

from app.core.exceptions import InvalidTermSheetError, UnsupportedConventionError
from app.domain.models import CouponFrequency, DayCountConvention


def is_leap_year(year: int) -> bool:
    """Return True if ``year`` is a Gregorian leap year."""
    return calendar.isleap(year)


def _is_last_day_of_february(d: date) -> bool:
    return d.month == 2 and d.day == calendar.monthrange(d.year, 2)[1]


def _act_act_isda_fraction(start_date: date, end_date: date) -> Decimal:
    if start_date.year == end_date.year:
        denom = Decimal(366 if is_leap_year(start_date.year) else 365)
        return Decimal((end_date - start_date).days) / denom

    total = Decimal("0")
    first_boundary = date(start_date.year + 1, 1, 1)
    first_days = (first_boundary - start_date).days
    total += Decimal(first_days) / Decimal(366 if is_leap_year(start_date.year) else 365)

    full_intervening_years = end_date.year - start_date.year - 1
    if full_intervening_years > 0:
        total += Decimal(full_intervening_years)

    last_boundary = date(end_date.year, 1, 1)
    last_days = (end_date - last_boundary).days
    total += Decimal(last_days) / Decimal(366 if is_leap_year(end_date.year) else 365)
    return total


def _thirty_360_us_days(start_date: date, end_date: date) -> int:
    d1, m1, y1 = start_date.day, start_date.month, start_date.year
    d2, m2, y2 = end_date.day, end_date.month, end_date.year

    if _is_last_day_of_february(start_date) and _is_last_day_of_february(end_date):
        d2 = 30
    if _is_last_day_of_february(start_date):
        d1 = 30
    if d2 == 31 and d1 >= 30:
        d2 = 30
    if d1 == 31:
        d1 = 30

    return 360 * (y2 - y1) + 30 * (m2 - m1) + (d2 - d1)


def _thirty_e_360_days(start_date: date, end_date: date) -> int:
    d1 = min(start_date.day, 30)
    d2 = min(end_date.day, 30)
    return 360 * (end_date.year - start_date.year) + 30 * (end_date.month - start_date.month) + (d2 - d1)


def year_fraction(
    start_date: date,
    end_date: date,
    convention: DayCountConvention,
    *,
    frequency: CouponFrequency = CouponFrequency.SEMI_ANNUAL,
    ref_start: date | None = None,
    ref_end: date | None = None,
) -> tuple[int, Decimal]:
    """Compute ``(day_count, year_fraction)`` using exact ``Decimal`` arithmetic.

    Parameters
    ----------
    start_date:
        Inclusive start of the accrual/discounting interval.
    end_date:
        Exclusive end of the accrual/discounting interval (must be ``>= start_date``).
    convention:
        Explicitly selected :class:`DayCountConvention`.
    frequency:
        Annual coupon frequency used by ``ACT_ACT_ICMA``.
    ref_start, ref_end:
        Notional regular reference coupon period dates required by ``ACT_ACT_ICMA``
        (essential for accurate short/long first and last irregular stubs).
    """
    if end_date < start_date:
        raise InvalidTermSheetError(
            "End date cannot precede start date in day-count calculation.",
            details={"start_date": start_date.isoformat(), "end_date": end_date.isoformat()},
        )
    if end_date == start_date:
        return 0, Decimal("0")

    actual_days = (end_date - start_date).days

    if convention == DayCountConvention.ACT_365_FIXED:
        return actual_days, Decimal(actual_days) / Decimal(365)

    if convention == DayCountConvention.ACT_360:
        return actual_days, Decimal(actual_days) / Decimal(360)

    if convention == DayCountConvention.ACT_ACT_ISDA:
        return actual_days, _act_act_isda_fraction(start_date, end_date)

    if convention == DayCountConvention.ACT_ACT_ICMA:
        freq = int(frequency) if int(frequency) > 0 else 1
        r_start = ref_start or start_date
        r_end = ref_end or end_date
        ref_days = (r_end - r_start).days
        if ref_days <= 0:
            raise InvalidTermSheetError(
                "ACT/ACT (ICMA) requires a strictly positive reference coupon period.",
                details={"ref_start": r_start.isoformat(), "ref_end": r_end.isoformat()},
            )
        return actual_days, Decimal(actual_days) / (Decimal(freq) * Decimal(ref_days))

    if convention == DayCountConvention.THIRTY_360_US:
        days_30 = _thirty_360_us_days(start_date, end_date)
        return days_30, Decimal(days_30) / Decimal(360)

    if convention == DayCountConvention.THIRTY_E_360:
        days_30e = _thirty_e_360_days(start_date, end_date)
        return days_30e, Decimal(days_30e) / Decimal(360)

    raise UnsupportedConventionError(
        f"Day-count convention '{convention}' is not supported.",
        details={"day_count_convention": str(convention)},
    )
