from __future__ import annotations

import calendar
from datetime import date, timedelta

from app.core.exceptions import UnsupportedConventionError
from app.domain.models import BusinessDayConvention, HolidayCalendarSpec


DEFAULT_CALENDAR = HolidayCalendarSpec(code="WEEKEND_SAT_SUN")


def is_month_end(d: date) -> bool:
    return d.day == calendar.monthrange(d.year, d.month)[1]


def add_months(d: date, months: int, *, end_of_month: bool = False) -> date:
    total_months = (d.year * 12 + (d.month - 1)) + months
    target_year = total_months // 12
    target_month = (total_months % 12) + 1
    last_day = calendar.monthrange(target_year, target_month)[1]
    if end_of_month and is_month_end(d):
        target_day = last_day
    else:
        target_day = min(d.day, last_day)
    return date(target_year, target_month, target_day)


def is_business_day(d: date, cal: HolidayCalendarSpec | None = None) -> bool:
    active_cal = cal or DEFAULT_CALENDAR
    if d.weekday() in active_cal.weekend_days:
        return False
    return d not in active_cal.holidays


def adjust_business_day(
    d: date,
    convention: BusinessDayConvention,
    cal: HolidayCalendarSpec | None = None,
) -> date:
    if convention == BusinessDayConvention.UNADJUSTED:
        return d

    if is_business_day(d, cal):
        return d

    if convention == BusinessDayConvention.FOLLOWING:
        cur = d
        while not is_business_day(cur, cal):
            cur += timedelta(days=1)
        return cur

    if convention == BusinessDayConvention.PRECEDING:
        cur = d
        while not is_business_day(cur, cal):
            cur -= timedelta(days=1)
        return cur

    if convention == BusinessDayConvention.MODIFIED_FOLLOWING:
        cur = d
        while not is_business_day(cur, cal):
            cur += timedelta(days=1)
        if cur.month != d.month:
            cur = d
            while not is_business_day(cur, cal):
                cur -= timedelta(days=1)
        return cur

    raise UnsupportedConventionError(
        f"Business-day convention '{convention}' is not supported.",
        details={"business_day_convention": str(convention)},
    )


def shift_business_days(
    d: date,
    offset_days: int,
    cal: HolidayCalendarSpec | None = None,
) -> date:
    if offset_days == 0:
        return d
    step = 1 if offset_days > 0 else -1
    remaining = abs(offset_days)
    cur = d
    while remaining > 0:
        cur += timedelta(days=step)
        if is_business_day(cur, cal):
            remaining -= 1
    return cur
