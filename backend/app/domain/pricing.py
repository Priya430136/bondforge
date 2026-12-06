"""Module 8: Bond Price Calculation.

Computes exact present-value (dirty) bond prices and per-cash-flow present-value
attribution using either:
1. A flat yield ``y`` with analytical 1st and 2nd yield derivatives:
   - ``P_dirty(y)    = sum_i CF_i * DF(y, t_i)``
   - ``dP_dirty/dy   = sum_i CF_i * dDF/dy(y, t_i)``
   - ``d2P_dirty/dy2 = sum_i CF_i * d2DF/dy2(y, t_i)``
2. A zero-coupon yield curve ``z(t)`` with an optional parallel spread ``s`` (in bps):
   - ``P_dirty = sum_i CF_i * DF_curve(z(t_i) + s, t_i)``.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.core.exceptions import InvalidTermSheetError, UnsupportedConventionError
from app.domain.cashflows import compute_remaining_cashflow_times
from app.domain.engine.curve import curve_discount_factor
from app.domain.models import (
    BondPriceResult,
    BondSpec,
    CashFlowItem,
    CompoundingConvention,
    CouponFrequency,
    CouponPeriod,
    YieldCurveSpec,
)
from app.domain.validation import (
    compounding_frequency_divisor,
    validate_bond_term_sheet,
    validate_settlement_date,
    validate_yield_domain,
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


def _price_cf_times_from_yield_impl(
    cf_times: tuple[tuple[CashFlowItem, Decimal], ...],
    yield_rate: Decimal,
    compounding: CompoundingConvention,
    frequency: CouponFrequency,
    *,
    allow_negative_yields: bool = True,
    compute_derivatives: bool = True,
    build_cashflows: bool = True,
) -> tuple[Decimal, Decimal, Decimal, Decimal, tuple[CashFlowItem, ...]]:
    """Exact 28-digit Decimal pricer over precomputed ``(CashFlowItem, t_years)`` pairs.

    Hoists yield-domain validation, ``1 + y/m``, and ``ln(1 + y/m)`` outside the
    per-cash-flow loop and uses exact multiplicative stepping when consecutive
    cash flows are spaced by exactly ``1/m`` years (preserving 28-digit precision
    while avoiding redundant transcendental ``Decimal.exp()`` evaluations).
    """
    validate_yield_domain(
        yield_rate,
        compounding,
        frequency,
        allow_negative_yields=allow_negative_yields,
    )

    dirty = _ZERO
    d1_total = _ZERO
    d2_total = _ZERO
    weighted_time = _ZERO
    valued: list[CashFlowItem] = []

    if compounding == CompoundingConvention.CONTINUOUS:
        neg_y = -yield_rate
        for cf, t_years in cf_times:
            if t_years < _ZERO or not t_years.is_finite():
                raise InvalidTermSheetError(
                    "Time to payment must be a finite non-negative Decimal.",
                    details={"time_years": str(t_years)},
                )
            df = _ONE if t_years == _ZERO else (neg_y * t_years).exp()
            amt = cf.total_cashflow
            pv = amt * df
            dirty += pv
            if compute_derivatives:
                weighted_time += t_years * pv
                d1_total += -t_years * pv
                d2_total += (t_years * t_years) * pv
            if build_cashflows:
                valued.append(
                    CashFlowItem(
                        sequence_no=cf.sequence_no,
                        accrual_start_date=cf.accrual_start_date,
                        accrual_end_date=cf.accrual_end_date,
                        payment_date=cf.payment_date,
                        accrual_days=cf.accrual_days,
                        day_count_fraction=cf.day_count_fraction,
                        coupon_amount=cf.coupon_amount,
                        principal_amount=cf.principal_amount,
                        total_cashflow=amt,
                        stub_type=cf.stub_type,
                        is_stub=cf.is_stub,
                        is_ex_dividend_excluded=cf.is_ex_dividend_excluded,
                        time_to_payment_years=t_years,
                        discount_factor=df,
                        present_value=pv,
                    )
                )
        return dirty, d1_total, d2_total, weighted_time, tuple(valued)

    if compounding in (CompoundingConvention.PERIODIC, CompoundingConvention.ANNUAL):
        m_int = compounding_frequency_divisor(frequency, compounding)
        m = Decimal(m_int)
        inv_m = _ONE / m
        base = _ONE + (yield_rate / m)
        inv_base = _ONE / base
        inv_base_sq = inv_base * inv_base
        ln_base: Decimal | None = None

        prev_exp: Decimal | None = None
        prev_df: Decimal | None = None

        for cf, t_years in cf_times:
            if t_years < _ZERO or not t_years.is_finite():
                raise InvalidTermSheetError(
                    "Time to payment must be a finite non-negative Decimal.",
                    details={"time_years": str(t_years)},
                )
            if t_years == _ZERO:
                df = _ONE
                prev_exp = _ZERO
                prev_df = _ONE
            else:
                exponent = m * t_years
                if prev_exp is not None and prev_df is not None and (exponent - prev_exp) == _ONE:
                    df = prev_df * inv_base
                else:
                    if ln_base is None:
                        ln_base = base.ln()
                    df = (-exponent * ln_base).exp()
                prev_exp = exponent
                prev_df = df

            amt = cf.total_cashflow
            pv = amt * df
            dirty += pv
            if compute_derivatives:
                t_pv = t_years * pv
                weighted_time += t_pv
                d1_total += -t_pv * inv_base
                d2_total += t_pv * (t_years + inv_m) * inv_base_sq
            if build_cashflows:
                valued.append(
                    CashFlowItem(
                        sequence_no=cf.sequence_no,
                        accrual_start_date=cf.accrual_start_date,
                        accrual_end_date=cf.accrual_end_date,
                        payment_date=cf.payment_date,
                        accrual_days=cf.accrual_days,
                        day_count_fraction=cf.day_count_fraction,
                        coupon_amount=cf.coupon_amount,
                        principal_amount=cf.principal_amount,
                        total_cashflow=amt,
                        stub_type=cf.stub_type,
                        is_stub=cf.is_stub,
                        is_ex_dividend_excluded=cf.is_ex_dividend_excluded,
                        time_to_payment_years=t_years,
                        discount_factor=df,
                        present_value=pv,
                    )
                )
        return dirty, d1_total, d2_total, weighted_time, tuple(valued)

    raise UnsupportedConventionError(
        f"Compounding convention '{compounding}' is not supported.",
        details={"compounding_convention": str(compounding)},
    )


def dirty_price_only_from_yield(
    cf_times: tuple[tuple[CashFlowItem, Decimal], ...],
    yield_rate: Decimal,
    compounding: CompoundingConvention,
    frequency: CouponFrequency,
    *,
    allow_negative_yields: bool = True,
) -> Decimal:
    """Fast exact dirty price without derivative or CashFlowItem allocations."""
    dirty, _, _, _, _ = _price_cf_times_from_yield_impl(
        cf_times,
        yield_rate,
        compounding,
        frequency,
        allow_negative_yields=allow_negative_yields,
        compute_derivatives=False,
        build_cashflows=False,
    )
    return dirty


def dirty_price_and_d1_from_yield(
    cf_times: tuple[tuple[CashFlowItem, Decimal], ...],
    yield_rate: Decimal,
    compounding: CompoundingConvention,
    frequency: CouponFrequency,
    *,
    allow_negative_yields: bool = True,
) -> tuple[Decimal, Decimal]:
    """Fast exact dirty price and first derivative (dP/dy) for YTM root-finding."""
    dirty, d1, _, _, _ = _price_cf_times_from_yield_impl(
        cf_times,
        yield_rate,
        compounding,
        frequency,
        allow_negative_yields=allow_negative_yields,
        compute_derivatives=True,
        build_cashflows=False,
    )
    return dirty, d1


def price_bond_from_yield(
    bond: BondSpec,
    settlement_date: date,
    yield_rate: Decimal,
    *,
    allow_negative_yields: bool = True,
    cashflows: tuple[CashFlowItem, ...] | None = None,
    periods: tuple[CouponPeriod, ...] | None = None,
    cf_times: tuple[tuple[CashFlowItem, Decimal], ...] | None = None,
    _validated: bool = False,
) -> BondPriceResult:
    """Compute exact unrounded dirty bond price and analytical yield derivatives from flat yield."""
    if not _validated:
        validate_bond_term_sheet(bond)
        validate_settlement_date(bond, settlement_date)

    resolved_cf_times = (
        cf_times
        if cf_times is not None
        else compute_remaining_cashflow_times(
            bond, settlement_date, cashflows=cashflows, periods=periods
        )
    )
    if not resolved_cf_times:
        raise InvalidTermSheetError(
            "No future cash flows remain after settlement date.",
            details={"settlement_date": settlement_date.isoformat()},
        )

    dirty, d1_total, d2_total, _, valued = _price_cf_times_from_yield_impl(
        resolved_cf_times,
        yield_rate,
        bond.compounding_convention,
        bond.coupon_frequency,
        allow_negative_yields=allow_negative_yields,
        compute_derivatives=True,
        build_cashflows=True,
    )

    return BondPriceResult(
        dirty_price=dirty,
        first_derivative_dy=d1_total,
        second_derivative_dy2=d2_total,
        valued_cashflows=valued,
    )


def price_bond_from_curve(
    bond: BondSpec,
    settlement_date: date,
    curve: YieldCurveSpec,
    *,
    spread_bps: Decimal = Decimal("0"),
    cashflows: tuple[CashFlowItem, ...] | None = None,
    periods: tuple[CouponPeriod, ...] | None = None,
    cf_times: tuple[tuple[CashFlowItem, Decimal], ...] | None = None,
    build_cashflows: bool = True,
    _validated: bool = False,
) -> BondPriceResult:
    """Compute exact unrounded dirty bond price by discounting each cash flow off a zero curve."""
    if not _validated:
        validate_bond_term_sheet(bond)
        validate_settlement_date(bond, settlement_date)

    resolved_cf_times = (
        cf_times
        if cf_times is not None
        else compute_remaining_cashflow_times(
            bond, settlement_date, cashflows=cashflows, periods=periods
        )
    )
    if not resolved_cf_times:
        raise InvalidTermSheetError(
            "No future cash flows remain after settlement date.",
            details={"settlement_date": settlement_date.isoformat()},
        )

    spread_decimal = spread_bps / Decimal("10000")
    dirty = _ZERO
    valued: list[CashFlowItem] = []

    for cf, t_years in resolved_cf_times:
        df = curve_discount_factor(curve, t_years, spread_decimal)
        pv = cf.total_cashflow * df
        dirty += pv
        if build_cashflows:
            valued.append(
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
                    is_ex_dividend_excluded=cf.is_ex_dividend_excluded,
                    time_to_payment_years=t_years,
                    discount_factor=df,
                    present_value=pv,
                )
            )

    return BondPriceResult(
        dirty_price=dirty,
        first_derivative_dy=None,
        second_derivative_dy2=None,
        valued_cashflows=tuple(valued),
    )
