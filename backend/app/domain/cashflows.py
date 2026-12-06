"""Module 5: Cash-Flow Generation.

Converts contractual :class:`CouponPeriod` schedules into exact ``Decimal``
monetary :class:`CashFlowItem` entries (coupon + principal) and computes
remaining future cash flows with exact time-to-payment fractions ``t_i`` from a
given ``settlement_date``.

Coupon Amount Formula:
- Regular/stub coupon period: ``C_i = FaceValue * CouponRate * DCF(period_i)``.
  Under ``ACT_ACT_ICMA`` for a long first/last stub exceeding one notional period,
  the ICMA two-segment rule splits the stub into a notional regular period plus
  residual sub-period using the period's ``reference_start_date`` / ``reference_end_date``.
- Zero-coupon bond: ``C_i = 0``; final redemption cash flow equals ``redemption_value``.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from functools import lru_cache

from app.domain.conventions.calendars import add_months
from app.domain.coupon_schedule import generate_coupon_schedule
from app.domain.day_count import year_fraction
from app.domain.models import (
    BondSpec,
    CashFlowItem,
    CouponFrequency,
    CouponPeriod,
    DayCountConvention,
    StubType,
)
from app.domain.validation import validate_bond_term_sheet, validate_settlement_date


def _icma_period_dcf(bond: BondSpec, period: CouponPeriod) -> tuple[int, Decimal]:
    """Compute ACT/ACT (ICMA) day-count fraction, handling short and long irregular stubs."""
    actual_days = (period.accrual_end_date - period.accrual_start_date).days
    freq = int(bond.coupon_frequency)
    months_step = 12 // freq

    if period.stub_type == StubType.LONG_FIRST:
        # ICMA long front stub: split backward from accrual_end_date into regular notional period + residual
        split_date = add_months(period.accrual_end_date, -months_step, end_of_month=bond.end_of_month)
        if split_date > period.accrual_start_date:
            prior_ref_start = add_months(split_date, -months_step, end_of_month=bond.end_of_month)
            _, frac_first = year_fraction(
                period.accrual_start_date,
                split_date,
                DayCountConvention.ACT_ACT_ICMA,
                frequency=bond.coupon_frequency,
                ref_start=prior_ref_start,
                ref_end=split_date,
            )
            _, frac_second = year_fraction(
                split_date,
                period.accrual_end_date,
                DayCountConvention.ACT_ACT_ICMA,
                frequency=bond.coupon_frequency,
                ref_start=split_date,
                ref_end=period.accrual_end_date,
            )
            return actual_days, frac_first + frac_second

    if period.stub_type == StubType.LONG_LAST:
        # ICMA long back stub: split forward from accrual_start_date into regular notional period + residual
        split_date = add_months(period.accrual_start_date, months_step, end_of_month=bond.end_of_month)
        if split_date < period.accrual_end_date:
            next_ref_end = add_months(split_date, months_step, end_of_month=bond.end_of_month)
            _, frac_first = year_fraction(
                period.accrual_start_date,
                split_date,
                DayCountConvention.ACT_ACT_ICMA,
                frequency=bond.coupon_frequency,
                ref_start=period.accrual_start_date,
                ref_end=split_date,
            )
            _, frac_second = year_fraction(
                split_date,
                period.accrual_end_date,
                DayCountConvention.ACT_ACT_ICMA,
                frequency=bond.coupon_frequency,
                ref_start=split_date,
                ref_end=next_ref_end,
            )
            return actual_days, frac_first + frac_second

    return year_fraction(
        period.accrual_start_date,
        period.accrual_end_date,
        DayCountConvention.ACT_ACT_ICMA,
        frequency=bond.coupon_frequency,
        ref_start=period.reference_start_date,
        ref_end=period.reference_end_date,
    )


def _build_cashflows_for_periods(
    bond: BondSpec,
    coupon_periods: tuple[CouponPeriod, ...],
    settlement_date: date | None = None,
) -> tuple[CashFlowItem, ...]:
    items: list[CashFlowItem] = []

    for period in coupon_periods:
        if bond.coupon_frequency == CouponFrequency.ZERO:
            accrual_days, dcf = year_fraction(
                period.accrual_start_date,
                period.accrual_end_date,
                bond.day_count_convention,
                frequency=CouponFrequency.ANNUAL,
            )
            coupon_amount = Decimal("0")
        elif bond.day_count_convention == DayCountConvention.ACT_ACT_ICMA:
            accrual_days, dcf = _icma_period_dcf(bond, period)
            coupon_amount = bond.face_value * bond.coupon_rate * dcf
        else:
            accrual_days, dcf = year_fraction(
                period.accrual_start_date,
                period.accrual_end_date,
                bond.day_count_convention,
                frequency=bond.coupon_frequency,
                ref_start=period.reference_start_date,
                ref_end=period.reference_end_date,
            )
            coupon_amount = bond.face_value * bond.coupon_rate * dcf

        principal_amount = bond.redemption_value if period.is_final_period else Decimal("0")

        is_ex_div = False
        if (
            settlement_date is not None
            and period.ex_dividend_date is not None
            and period.payment_date > settlement_date
            and settlement_date >= period.ex_dividend_date
        ):
            is_ex_div = True

        items.append(
            CashFlowItem(
                sequence_no=period.period_index,
                accrual_start_date=period.accrual_start_date,
                accrual_end_date=period.accrual_end_date,
                payment_date=period.payment_date,
                accrual_days=accrual_days,
                day_count_fraction=dcf,
                coupon_amount=coupon_amount,
                principal_amount=principal_amount,
                total_cashflow=coupon_amount + principal_amount,
                stub_type=period.stub_type,
                is_stub=period.is_stub,
                is_ex_dividend_excluded=is_ex_div,
            )
        )

    return tuple(items)


@lru_cache(maxsize=4096)
def _generate_base_cashflows_cached(bond: BondSpec) -> tuple[CashFlowItem, ...]:
    """Pure, deterministic contractual cash flows cached by immutable BondSpec."""
    validate_bond_term_sheet(bond)
    coupon_periods = generate_coupon_schedule(bond)
    return _build_cashflows_for_periods(bond, coupon_periods, settlement_date=None)


def generate_cashflows(
    bond: BondSpec,
    settlement_date: date | None = None,
    *,
    periods: tuple[CouponPeriod, ...] | None = None,
) -> tuple[CashFlowItem, ...]:
    """Generate the complete contractual cash-flow schedule for a bond.

    If ``settlement_date`` is supplied, it is validated against issue/maturity bounds
    and each period's ``is_ex_dividend_excluded`` flag is evaluated.
    """
    if periods is None:
        base_cfs = _generate_base_cashflows_cached(bond)
        if settlement_date is None:
            return base_cfs
        validate_settlement_date(bond, settlement_date)
        if bond.ex_dividend_days == 0:
            return base_cfs
        coupon_periods = generate_coupon_schedule(bond)
        adjusted: list[CashFlowItem] = []
        for cf, period in zip(base_cfs, coupon_periods, strict=True):
            is_ex_div = (
                period.ex_dividend_date is not None
                and period.payment_date > settlement_date
                and settlement_date >= period.ex_dividend_date
            )
            if is_ex_div:
                adjusted.append(
                    CashFlowItem(
                        sequence_no=cf.sequence_no,
                        accrual_start_date=cf.accrual_start_date,
                        accrual_end_date=cf.accrual_end_date,
                        payment_date=cf.payment_date,
                        accrual_days=cf.accrual_days,
                        day_count_fraction=cf.day_count_fraction,
                        coupon_amount=cf.coupon_amount,
                        principal_amount=cf.principal_amount,
                        total_cashflow=cf.total_cashflow,
                        stub_type=cf.stub_type,
                        is_stub=cf.is_stub,
                        is_ex_dividend_excluded=True,
                    )
                )
            else:
                adjusted.append(cf)
        return tuple(adjusted)

    validate_bond_term_sheet(bond)
    if settlement_date is not None:
        validate_settlement_date(bond, settlement_date)
    return _build_cashflows_for_periods(bond, periods, settlement_date=settlement_date)


def icma_subperiod_fraction(
    bond: BondSpec,
    period: CouponPeriod,
    start_date: date,
    end_date: date,
) -> tuple[int, Decimal]:
    """Compute ACT/ACT (ICMA) day count and fraction for any sub-interval [start_date, end_date].

    Properly splits intervals crossing the notional boundary inside LONG_FIRST and LONG_LAST
    irregular stubs so that ``DCF(start, settle) + DCF(settle, end) == DCF(start, end)``.
    """
    actual_days = (end_date - start_date).days
    if actual_days == 0:
        return 0, Decimal("0")

    months_step = 12 // int(bond.coupon_frequency)

    if period.stub_type == StubType.LONG_FIRST:
        split_date = add_months(period.accrual_end_date, -months_step, end_of_month=bond.end_of_month)
        if split_date > period.accrual_start_date:
            prior_ref = add_months(split_date, -months_step, end_of_month=bond.end_of_month)
            if start_date < split_date < end_date:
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
                return year_fraction(
                    start_date,
                    end_date,
                    DayCountConvention.ACT_ACT_ICMA,
                    frequency=bond.coupon_frequency,
                    ref_start=prior_ref,
                    ref_end=split_date,
                )
            return year_fraction(
                start_date,
                end_date,
                DayCountConvention.ACT_ACT_ICMA,
                frequency=bond.coupon_frequency,
                ref_start=split_date,
                ref_end=period.accrual_end_date,
            )

    if period.stub_type == StubType.LONG_LAST:
        split_date = add_months(period.accrual_start_date, months_step, end_of_month=bond.end_of_month)
        if split_date < period.accrual_end_date:
            next_ref = add_months(split_date, months_step, end_of_month=bond.end_of_month)
            if start_date < split_date < end_date:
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
                ref_start=period.accrual_start_date,
                ref_end=split_date,
            )

    return year_fraction(
        start_date,
        end_date,
        DayCountConvention.ACT_ACT_ICMA,
        frequency=bond.coupon_frequency,
        ref_start=period.reference_start_date,
        ref_end=period.reference_end_date,
    )


def _compute_remaining_cf_times_impl(
    bond: BondSpec,
    settlement_date: date,
    coupon_periods: tuple[CouponPeriod, ...],
    cfs: tuple[CashFlowItem, ...],
) -> tuple[tuple[CashFlowItem, Decimal], ...]:
    period_by_index = {p.period_index: p for p in coupon_periods}
    remaining: list[tuple[CashFlowItem, Decimal]] = []

    if bond.day_count_convention == DayCountConvention.ACT_ACT_ICMA and bond.coupon_frequency != CouponFrequency.ZERO:
        cumulative_years = Decimal("0")
        started = False
        for cf in cfs:
            if cf.payment_date <= settlement_date:
                continue
            period = period_by_index.get(cf.sequence_no)
            if not started:
                started = True
                if cf.accrual_start_date <= settlement_date < cf.accrual_end_date and period is not None:
                    _, first_frac = icma_subperiod_fraction(
                        bond,
                        period,
                        settlement_date,
                        cf.accrual_end_date,
                    )
                    cumulative_years = first_frac
                elif settlement_date < cf.accrual_start_date and period is not None:
                    # When-issued / settlement before the dated date. Use the
                    # first coupon period as the ICMA reference interval rather
                    # than replacing it with ACT/ACT-ISDA.
                    _, first_frac = icma_subperiod_fraction(
                        bond,
                        period,
                        settlement_date,
                        cf.accrual_end_date,
                    )
                    cumulative_years = first_frac
                else:
                    _, first_frac = year_fraction(
                        settlement_date,
                        cf.payment_date,
                        DayCountConvention.ACT_ACT_ISDA,
                    )
                    cumulative_years = first_frac
            else:
                cumulative_years += cf.day_count_fraction

            if not cf.is_ex_dividend_excluded:
                remaining.append((cf, cumulative_years))
        return tuple(remaining)

    eff_freq = bond.coupon_frequency if bond.coupon_frequency != CouponFrequency.ZERO else CouponFrequency.ANNUAL
    for cf in cfs:
        if cf.payment_date <= settlement_date or cf.is_ex_dividend_excluded:
            continue
        _, t_years = year_fraction(
            settlement_date,
            cf.payment_date,
            bond.day_count_convention,
            frequency=eff_freq,
        )
        remaining.append((cf, t_years))

    return tuple(remaining)


@lru_cache(maxsize=4096)
def _compute_remaining_cf_times_cached(
    bond: BondSpec,
    settlement_date: date,
) -> tuple[tuple[CashFlowItem, Decimal], ...]:
    validate_settlement_date(bond, settlement_date)
    coupon_periods = generate_coupon_schedule(bond)
    cfs = generate_cashflows(bond, settlement_date)
    return _compute_remaining_cf_times_impl(bond, settlement_date, coupon_periods, cfs)


def compute_remaining_cashflow_times(
    bond: BondSpec,
    settlement_date: date,
    cashflows: tuple[CashFlowItem, ...] | None = None,
    *,
    periods: tuple[CouponPeriod, ...] | None = None,
) -> tuple[tuple[CashFlowItem, Decimal], ...]:
    """Filter future cash flows strictly after ``settlement_date`` and compute ``t_i`` (years).

    Time-to-Payment Rules:
    - Under ``ACT_ACT_ICMA`` for coupon-bearing bonds, discounting follows standard ICMA
      cumulative period fractions: the active fractional period from ``settlement_date`` to
      the next coupon date uses the active period's reference period (including two-segment
      splitting for long stubs), and each subsequent period adds its contractual ICMA period
      fraction (ensuring exact par-bond identity when ``yield == coupon_rate`` on any coupon date).
    - Under ``ACT_ACT_ISDA``, ``ACT_365_FIXED``, ``ACT_360``, ``THIRTY_360_US``,
      ``THIRTY_E_360``, and zero-coupon bonds, ``t_i = DCF(settlement_date, payment_date)``.
    """
    if cashflows is None and periods is None:
        return _compute_remaining_cf_times_cached(bond, settlement_date)
    validate_settlement_date(bond, settlement_date)
    coupon_periods = periods if periods is not None else generate_coupon_schedule(bond)
    cfs = cashflows if cashflows is not None else generate_cashflows(bond, settlement_date, periods=coupon_periods)
    return _compute_remaining_cf_times_impl(bond, settlement_date, coupon_periods, cfs)


def clear_cashflow_caches() -> None:
    """Clear bounded cash-flow and remaining-time LRU caches."""
    _generate_base_cashflows_cached.cache_clear()
    _compute_remaining_cf_times_cached.cache_clear()
