"""Module 4: Coupon Schedule Generation.

Constructs deterministic contractual accrual periods (:class:`CouponPeriod`) for:
- Annual, semiannual, quarterly, monthly, and zero-coupon bonds.
- Backward-from-maturity or forward-from-issue rolling.
- Regular periods and irregular short/long first and last stub periods.
- End-of-month (EOM) preservation across leap years (Feb 28/29).
- Holiday-calendar business-day payment adjustment and optional accrual adjustment.
- Optional ex-dividend cutoff date computation.
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache

from app.domain.conventions.calendars import add_months, adjust_business_day, shift_business_days
from app.domain.models import (
    BondSpec,
    CouponFrequency,
    CouponPeriod,
    ScheduleDirection,
    StubType,
)
from app.domain.validation import validate_bond_term_sheet


def _classify_period(
    period_start: date,
    period_end: date,
    months_step: int,
    *,
    is_first: bool,
    is_last: bool,
    end_of_month: bool,
) -> tuple[StubType, date, date]:
    """Classify a period as regular or short/long stub and return its ICMA reference bounds."""
    expected_from_start = add_months(period_start, months_step, end_of_month=end_of_month)
    diff_days = (period_end - expected_from_start).days

    # Stub classification is determined from contractual boundary dates, not
    # from a calendar-day tolerance. add_months preserves month-end semantics,
    # so equality means the interval is exactly one regular coupon period.
    if period_end == expected_from_start:
        return StubType.REGULAR, period_start, period_end

    if is_first:
        ref_start = add_months(period_end, -months_step, end_of_month=end_of_month)
        ref_end = period_end
        stub_type = StubType.SHORT_FIRST if diff_days < 0 else StubType.LONG_FIRST
        return stub_type, ref_start, ref_end

    if is_last:
        ref_start = period_start
        ref_end = add_months(period_start, months_step, end_of_month=end_of_month)
        stub_type = StubType.SHORT_LAST if diff_days < 0 else StubType.LONG_LAST
        return stub_type, ref_start, ref_end

    # Interior irregular period fallback
    stub_type = StubType.SHORT_FIRST if diff_days < 0 else StubType.LONG_FIRST
    return stub_type, period_start, expected_from_start


def _build_unadjusted_boundaries(bond: BondSpec) -> list[date]:
    """Generate sorted unadjusted accrual boundary dates from dated_date to maturity_date."""
    if bond.coupon_frequency == CouponFrequency.ZERO:
        return [bond.dated_date, bond.maturity_date]

    months_step = 12 // int(bond.coupon_frequency)
    full_dates: list[date] = [bond.dated_date]

    if bond.schedule_direction == ScheduleDirection.BACKWARD_FROM_MATURITY:
        anchor_end = bond.last_coupon_date or bond.maturity_date
        anchor_start = bond.first_coupon_date or bond.dated_date

        rolling: list[date] = [anchor_end]
        step_idx = 1
        while True:
            candidate = add_months(anchor_end, -months_step * step_idx, end_of_month=bond.end_of_month)
            if candidate <= anchor_start:
                break
            rolling.append(candidate)
            step_idx += 1
        rolling.reverse()

        if bond.first_coupon_date and bond.first_coupon_date > full_dates[-1]:
            full_dates.append(bond.first_coupon_date)
        for dt in rolling:
            if dt > full_dates[-1]:
                full_dates.append(dt)
        if bond.maturity_date > full_dates[-1]:
            full_dates.append(bond.maturity_date)
        return full_dates

    # FORWARD_FROM_ISSUE
    anchor_start = bond.first_coupon_date or bond.dated_date
    anchor_end = bond.last_coupon_date or bond.maturity_date

    if bond.first_coupon_date and bond.first_coupon_date > full_dates[-1]:
        full_dates.append(bond.first_coupon_date)

    step_idx = 1
    while True:
        candidate = add_months(anchor_start, months_step * step_idx, end_of_month=bond.end_of_month)
        if candidate >= anchor_end:
            break
        if candidate > full_dates[-1]:
            full_dates.append(candidate)
        step_idx += 1

    if anchor_end > full_dates[-1]:
        full_dates.append(anchor_end)
    if bond.maturity_date > full_dates[-1]:
        full_dates.append(bond.maturity_date)
    return full_dates


@lru_cache(maxsize=4096)
def _generate_coupon_schedule_cached(bond: BondSpec) -> tuple[CouponPeriod, ...]:
    """Pure, deterministic schedule generator cached by immutable BondSpec."""
    validate_bond_term_sheet(bond)

    boundaries = _build_unadjusted_boundaries(bond)
    num_periods = len(boundaries) - 1
    periods: list[CouponPeriod] = []

    if bond.coupon_frequency == CouponFrequency.ZERO:
        unadj_start, unadj_end = boundaries[0], boundaries[1]
        payment_date = adjust_business_day(unadj_end, bond.business_day_convention, bond.calendar)
        accrual_start = (
            adjust_business_day(unadj_start, bond.business_day_convention, bond.calendar)
            if bond.adjusted_accrual
            else unadj_start
        )
        accrual_end = payment_date if bond.adjusted_accrual else unadj_end
        return (
            CouponPeriod(
                period_index=1,
                accrual_start_date=accrual_start,
                accrual_end_date=accrual_end,
                payment_date=payment_date,
                reference_start_date=accrual_start,
                reference_end_date=accrual_end,
                stub_type=StubType.ZERO_COUPON,
                is_stub=False,
                is_final_period=True,
                ex_dividend_date=None,
            ),
        )

    months_step = 12 // int(bond.coupon_frequency)
    for idx in range(num_periods):
        unadj_start = boundaries[idx]
        unadj_end = boundaries[idx + 1]
        is_first = idx == 0
        is_last = idx == num_periods - 1

        payment_date = adjust_business_day(unadj_end, bond.business_day_convention, bond.calendar)
        accrual_start = (
            adjust_business_day(unadj_start, bond.business_day_convention, bond.calendar)
            if bond.adjusted_accrual
            else unadj_start
        )
        accrual_end = payment_date if bond.adjusted_accrual else unadj_end

        stub_type, ref_start, ref_end = _classify_period(
            accrual_start,
            accrual_end,
            months_step,
            is_first=is_first,
            is_last=is_last,
            end_of_month=bond.end_of_month,
        )

        ex_div_date = (
            shift_business_days(payment_date, -bond.ex_dividend_days, bond.calendar)
            if bond.ex_dividend_days > 0
            else None
        )

        periods.append(
            CouponPeriod(
                period_index=idx + 1,
                accrual_start_date=accrual_start,
                accrual_end_date=accrual_end,
                payment_date=payment_date,
                reference_start_date=ref_start,
                reference_end_date=ref_end,
                stub_type=stub_type,
                is_stub=stub_type != StubType.REGULAR,
                is_final_period=is_last,
                ex_dividend_date=ex_div_date,
            )
        )

    return tuple(periods)


def generate_coupon_schedule(bond: BondSpec) -> tuple[CouponPeriod, ...]:
    """Generate the complete ordered tuple of contractual :class:`CouponPeriod` entries."""
    return _generate_coupon_schedule_cached(bond)


def clear_schedule_cache() -> None:
    """Clear the bounded coupon-schedule LRU cache."""
    _generate_coupon_schedule_cached.cache_clear()
