"""Module 6: Accrued Interest Calculation.

Computes exact contractual accrued interest using ``Decimal`` arithmetic for:
- Zero-coupon bonds (accrued interest is identically 0).
- Settlement on issue/dated date or exactly on a coupon start date (accrued = 0).
- Settlement strictly between coupon dates across regular and irregular stub periods.
- Ex-dividend settlements (negative accrued interest equal to the unearned remaining
  portion of the upcoming coupon period).

Formula:
- Standard cum-dividend accrual:
  ``AI = FaceValue * CouponRate * DCF(accrual_start, settlement_date)``
  where ``DCF`` uses the period's ICMA reference dates under ``ACT_ACT_ICMA`` (including
  long-stub splitting when ``settlement_date`` falls in a long first/last stub).
- Ex-dividend accrual:
  ``AI = -FaceValue * CouponRate * DCF(settlement_date, accrual_end)``.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from functools import lru_cache

from app.domain.conventions.calendars import add_months
from app.domain.coupon_schedule import generate_coupon_schedule
from app.domain.day_count import year_fraction
from app.domain.models import (
    AccruedInterestResult,
    BondSpec,
    CashFlowItem,
    CouponFrequency,
    CouponPeriod,
    DayCountConvention,
    StubType,
)
from app.domain.validation import validate_bond_term_sheet, validate_settlement_date


def _accrued_fraction_for_period(
    bond: BondSpec,
    period: CouponPeriod,
    start_date: date,
    end_date: date,
) -> tuple[int, Decimal]:
    """Compute accrual day count and year fraction respecting ICMA long-stub rules."""
    if bond.day_count_convention != DayCountConvention.ACT_ACT_ICMA:
        return year_fraction(
            start_date,
            end_date,
            bond.day_count_convention,
            frequency=bond.coupon_frequency,
        )

    months_step = 12 // int(bond.coupon_frequency)
    actual_days = (end_date - start_date).days

    if period.stub_type == StubType.LONG_FIRST:
        split_date = add_months(period.accrual_end_date, -months_step, end_of_month=bond.end_of_month)
        if start_date < split_date < end_date:
            prior_ref = add_months(split_date, -months_step, end_of_month=bond.end_of_month)
            _, f1 = year_fraction(
                start_date,
                split_date,
                DayCountConvention.ACT_ACT_ICMA,
                frequency=bond.coupon_frequency,
                ref_start=prior_ref,
                ref_end=split_date,
            )
            _, f2 = year_fraction(
                split_date,
                end_date,
                DayCountConvention.ACT_ACT_ICMA,
                frequency=bond.coupon_frequency,
                ref_start=split_date,
                ref_end=period.accrual_end_date,
            )
            return actual_days, f1 + f2
        if end_date <= split_date:
            prior_ref = add_months(split_date, -months_step, end_of_month=bond.end_of_month)
            return year_fraction(
                start_date,
                end_date,
                DayCountConvention.ACT_ACT_ICMA,
                frequency=bond.coupon_frequency,
                ref_start=prior_ref,
                ref_end=split_date,
            )

    if period.stub_type == StubType.LONG_LAST:
        split_date = add_months(period.accrual_start_date, months_step, end_of_month=bond.end_of_month)
        if start_date < split_date < end_date:
            next_ref = add_months(split_date, months_step, end_of_month=bond.end_of_month)
            _, f1 = year_fraction(
                start_date,
                split_date,
                DayCountConvention.ACT_ACT_ICMA,
                frequency=bond.coupon_frequency,
                ref_start=period.accrual_start_date,
                ref_end=split_date,
            )
            _, f2 = year_fraction(
                split_date,
                end_date,
                DayCountConvention.ACT_ACT_ICMA,
                frequency=bond.coupon_frequency,
                ref_start=split_date,
                ref_end=next_ref,
            )
            return actual_days, f1 + f2
        if start_date >= split_date:
            next_ref = add_months(split_date, months_step, end_of_month=bond.end_of_month)
            return year_fraction(
                start_date,
                end_date,
                DayCountConvention.ACT_ACT_ICMA,
                frequency=bond.coupon_frequency,
                ref_start=split_date,
                ref_end=next_ref,
            )

    return year_fraction(
        start_date,
        end_date,
        DayCountConvention.ACT_ACT_ICMA,
        frequency=bond.coupon_frequency,
        ref_start=period.reference_start_date,
        ref_end=period.reference_end_date,
    )


@lru_cache(maxsize=4096)
def _calculate_accrued_interest_cached(
    bond: BondSpec,
    settlement_date: date,
) -> AccruedInterestResult:
    return _calculate_accrued_interest_impl(bond, settlement_date, periods=None)


def calculate_accrued_interest_detail(
    bond: BondSpec,
    settlement_date: date,
    *,
    periods: tuple[CouponPeriod, ...] | None = None,
) -> AccruedInterestResult:
    """Calculate detailed contractual accrued interest as of ``settlement_date``."""
    if periods is None:
        return _calculate_accrued_interest_cached(bond, settlement_date)
    return _calculate_accrued_interest_impl(bond, settlement_date, periods=periods)


def _calculate_accrued_interest_impl(
    bond: BondSpec,
    settlement_date: date,
    *,
    periods: tuple[CouponPeriod, ...] | None = None,
) -> AccruedInterestResult:
    validate_bond_term_sheet(bond)
    validate_settlement_date(bond, settlement_date)

    if bond.coupon_frequency == CouponFrequency.ZERO or bond.coupon_rate == Decimal("0"):
        return AccruedInterestResult(
            settlement_date=settlement_date,
            accrued_interest=Decimal("0"),
            accrued_interest_per_100=Decimal("0"),
            accrued_days=0,
            accrued_day_count_fraction=Decimal("0"),
            is_ex_dividend=False,
            active_period_index=None,
        )

    if settlement_date <= bond.dated_date:
        return AccruedInterestResult(
            settlement_date=settlement_date,
            accrued_interest=Decimal("0"),
            accrued_interest_per_100=Decimal("0"),
            accrued_days=0,
            accrued_day_count_fraction=Decimal("0"),
            is_ex_dividend=False,
            active_period_index=None,
        )

    coupon_periods = periods if periods is not None else generate_coupon_schedule(bond)
    active_period: CouponPeriod | None = None
    for period in coupon_periods:
        if period.accrual_start_date <= settlement_date < period.accrual_end_date:
            active_period = period
            break

    if active_period is None or settlement_date == active_period.accrual_start_date:
        return AccruedInterestResult(
            settlement_date=settlement_date,
            accrued_interest=Decimal("0"),
            accrued_interest_per_100=Decimal("0"),
            accrued_days=0,
            accrued_day_count_fraction=Decimal("0"),
            is_ex_dividend=False,
            active_period_index=active_period.period_index if active_period else None,
        )

    is_ex_div = (
        active_period.ex_dividend_date is not None
        and active_period.payment_date > settlement_date
        and settlement_date >= active_period.ex_dividend_date
    )

    scale_100 = Decimal("100") / bond.face_value

    if is_ex_div:
        rem_days, rem_dcf = _accrued_fraction_for_period(
            bond, active_period, settlement_date, active_period.accrual_end_date
        )
        accrued = -(bond.face_value * bond.coupon_rate * rem_dcf)
        return AccruedInterestResult(
            settlement_date=settlement_date,
            accrued_interest=accrued,
            accrued_interest_per_100=accrued * scale_100,
            accrued_days=-rem_days,
            accrued_day_count_fraction=-rem_dcf,
            is_ex_dividend=True,
            active_period_index=active_period.period_index,
        )

    acc_days, acc_dcf = _accrued_fraction_for_period(
        bond, active_period, active_period.accrual_start_date, settlement_date
    )
    accrued = bond.face_value * bond.coupon_rate * acc_dcf
    return AccruedInterestResult(
        settlement_date=settlement_date,
        accrued_interest=accrued,
        accrued_interest_per_100=accrued * scale_100,
        accrued_days=acc_days,
        accrued_day_count_fraction=acc_dcf,
        is_ex_dividend=False,
        active_period_index=active_period.period_index,
    )


def compute_accrued_interest(
    bond: BondSpec,
    settlement_date: date,
    schedule: tuple[CashFlowItem, ...] | None = None,
    *,
    periods: tuple[CouponPeriod, ...] | None = None,
) -> Decimal:
    """Convenience wrapper returning exact unrounded accrued interest as a ``Decimal``."""
    del schedule  # Periods provide authoritative reference bounds for ICMA stubs
    return calculate_accrued_interest_detail(bond, settlement_date, periods=periods).accrued_interest
