"""Module 9: Clean and Dirty Price Calculation.

Separates contractual invoice (dirty / full) price from quoted (clean / flat) price:
- ``DirtyPrice = sum_i CF_i * DF_i`` (computed by :mod:`app.domain.pricing`)
- ``AccruedInterest`` (computed by :mod:`app.domain.accrued_interest`)
- ``CleanPrice = DirtyPrice - AccruedInterest``
- ``PricePer100 = Price * (100 / FaceValue)``
- ``InvoiceAmount = DirtyPrice * Units``

Also exposes :func:`valuate_bond` as the canonical single-bond valuation orchestrator
combining schedule, cash flows, accrued interest, clean/dirty price, YTM, duration,
and convexity without duplicating any mathematical logic.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.core.exceptions import InvalidTermSheetError
from app.core.precision import financial_context, quantize_decimal
from app.domain.accrued_interest import calculate_accrued_interest_detail
from app.domain.cashflows import compute_remaining_cashflow_times
from app.domain.models import (
    BondSpec,
    CashFlowItem,
    CleanDirtyPriceResult,
    CouponPeriod,
    RiskMetrics,
    RoundingConfig,
    ValuationResult,
    YieldCurveSpec,
    YieldSolverConfig,
)
from app.domain.pricing import (
    _price_cf_times_from_yield_impl,
    dirty_price_only_from_yield,
    price_bond_from_curve,
    price_bond_from_yield,
)
from app.domain.validation import validate_bond_term_sheet, validate_settlement_date, validate_yield_domain

_ZERO = Decimal("0")
_TWO = Decimal("2")
_THREE = Decimal("3")
_FOUR = Decimal("4")
_TEN_THOUSAND = Decimal("10000")
_BP = Decimal("0.0001")
_HUNDRED = Decimal("100")


def _compute_shared_risk_metrics(
    bond: BondSpec,
    settlement_date: date,
    cf_times: tuple[tuple[CashFlowItem, Decimal], ...],
    ytm_raw: Decimal,
    *,
    base_dirty: Decimal,
    base_d1: Decimal,
    base_d2: Decimal,
    base_weighted_time: Decimal,
    curve: YieldCurveSpec | None,
    spread_bps: Decimal,
    bump_bps: Decimal,
    allow_negative_yields: bool,
    rc: RoundingConfig,
) -> RiskMetrics:
    """Compute Duration & Convexity once using shared derivatives and single bump pair."""
    if not bump_bps.is_finite() or bump_bps <= _ZERO:
        raise InvalidTermSheetError(
            "Bump size (bump_bps) must be a strictly positive finite Decimal.",
            details={"bump_bps": str(bump_bps)},
        )
    if base_dirty <= _ZERO:
        raise InvalidTermSheetError("Dirty price must be strictly positive to compute risk metrics.")

    macaulay_dur = base_weighted_time / base_dirty
    modified_dur = -base_d1 / base_dirty
    dollar_dur = -base_d1
    dv01 = dollar_dur * _BP
    analytical_conv = base_d2 / base_dirty
    dollar_conv = base_d2

    dy = bump_bps / _TEN_THOUSAND
    if curve is not None:
        p0 = base_dirty
        p_up = price_bond_from_curve(
            bond,
            settlement_date,
            curve,
            spread_bps=spread_bps + bump_bps,
            cf_times=cf_times,
            build_cashflows=False,
            _validated=True,
        ).dirty_price
        p_dn = price_bond_from_curve(
            bond,
            settlement_date,
            curve,
            spread_bps=spread_bps - bump_bps,
            cf_times=cf_times,
            build_cashflows=False,
            _validated=True,
        ).dirty_price
        effective_dur = (p_dn - p_up) / (_TWO * p0 * dy)
        effective_conv = (p_dn + p_up - _TWO * p0) / (p0 * dy * dy)
    else:
        p0 = base_dirty
        p_up = dirty_price_only_from_yield(
            cf_times,
            ytm_raw + dy,
            bond.compounding_convention,
            bond.coupon_frequency,
            allow_negative_yields=allow_negative_yields,
        )
        can_bump_down = True
        try:
            validate_yield_domain(
                ytm_raw - dy,
                bond.compounding_convention,
                bond.coupon_frequency,
                allow_negative_yields=allow_negative_yields,
            )
        except InvalidTermSheetError:
            can_bump_down = False

        if can_bump_down:
            p_dn = dirty_price_only_from_yield(
                cf_times,
                ytm_raw - dy,
                bond.compounding_convention,
                bond.coupon_frequency,
                allow_negative_yields=allow_negative_yields,
            )
            effective_dur = (p_dn - p_up) / (_TWO * p0 * dy)
            effective_conv = (p_dn + p_up - _TWO * p0) / (p0 * dy * dy)
        else:
            p_up2 = dirty_price_only_from_yield(
                cf_times,
                ytm_raw + _TWO * dy,
                bond.compounding_convention,
                bond.coupon_frequency,
                allow_negative_yields=allow_negative_yields,
            )
            effective_dur = (_THREE * p0 - _FOUR * p_up + p_up2) / (_TWO * p0 * dy)
            effective_conv = (p0 - _TWO * p_up + p_up2) / (p0 * dy * dy)

    q_risk = lambda v: quantize_decimal(v, rc.risk_decimals, rc.rounding_mode)
    q_price = lambda v: quantize_decimal(v, rc.price_decimals, rc.rounding_mode)

    return RiskMetrics(
        macaulay_duration=q_risk(macaulay_dur),
        modified_duration=q_risk(modified_dur),
        effective_duration=q_risk(effective_dur),
        convexity=q_risk(analytical_conv),
        effective_convexity=q_risk(effective_conv),
        dv01=q_price(dv01),
        bump_bps=bump_bps,
        dollar_duration=q_price(dollar_dur),
        dollar_convexity=q_price(dollar_conv),
    )


def calculate_clean_and_dirty_price(
    bond: BondSpec,
    settlement_date: date,
    *,
    flat_yield: Decimal | None = None,
    curve: YieldCurveSpec | None = None,
    spread_bps: Decimal = Decimal("0"),
    units: Decimal = Decimal("1"),
    allow_negative_yields: bool = True,
    rounding_config: RoundingConfig | None = None,
    periods: tuple[CouponPeriod, ...] | None = None,
    cashflows: tuple[CashFlowItem, ...] | None = None,
) -> CleanDirtyPriceResult:
    """Compute quantized clean price, dirty price, accrued interest, per-100 quotes, and invoice amount."""
    if (flat_yield is None) == (curve is None):
        raise InvalidTermSheetError("Provide exactly one of 'flat_yield' or 'curve'.")
    if not units.is_finite() or units <= _ZERO:
        raise InvalidTermSheetError("Units must be a strictly positive finite Decimal.")

    rc = rounding_config or RoundingConfig()
    with financial_context(rc.rounding_mode):
        validate_bond_term_sheet(bond)
        validate_settlement_date(bond, settlement_date)

        accrued_detail = calculate_accrued_interest_detail(bond, settlement_date, periods=periods)
        cf_times = compute_remaining_cashflow_times(bond, settlement_date, cashflows=cashflows, periods=periods)

        if flat_yield is not None:
            price_res = price_bond_from_yield(
                bond,
                settlement_date,
                flat_yield,
                allow_negative_yields=allow_negative_yields,
                cf_times=cf_times,
                _validated=True,
            )
        else:
            assert curve is not None
            price_res = price_bond_from_curve(
                bond,
                settlement_date,
                curve,
                spread_bps=spread_bps,
                cf_times=cf_times,
                _validated=True,
            )

        dirty_raw = price_res.dirty_price
        accrued_raw = accrued_detail.accrued_interest
        clean_raw = dirty_raw - accrued_raw
        scale_100 = _HUNDRED / bond.face_value

        q = lambda v: quantize_decimal(v, rc.price_decimals, rc.rounding_mode)

        return CleanDirtyPriceResult(
            settlement_date=settlement_date,
            dirty_price=q(dirty_raw),
            clean_price=q(clean_raw),
            accrued_interest=q(accrued_raw),
            dirty_price_per_100=q(dirty_raw * scale_100),
            clean_price_per_100=q(clean_raw * scale_100),
            accrued_interest_per_100=q(accrued_raw * scale_100),
            units=units,
            invoice_amount=q(dirty_raw * units),
            is_ex_dividend=accrued_detail.is_ex_dividend,
        )


def valuate_bond(
    bond: BondSpec,
    settlement_date: date,
    *,
    flat_yield: Decimal | None = None,
    curve: YieldCurveSpec | None = None,
    spread_bps: Decimal = Decimal("0"),
    bump_bps: Decimal = Decimal("1"),
    allow_negative_yields: bool = True,
    rounding_config: RoundingConfig | None = None,
    include_cashflows: bool = True,
    _validated: bool = False,
) -> ValuationResult:
    """Execute complete deterministic single-bond valuation and risk analytics."""
    from app.domain.yield_to_maturity import solve_ytm_raw

    if (flat_yield is None) == (curve is None):
        raise InvalidTermSheetError("Exactly one of flat_yield or curve must be provided for valuation.")

    rc = rounding_config or RoundingConfig()
    with financial_context(rc.rounding_mode):
        if not _validated:
            validate_bond_term_sheet(bond)
            validate_settlement_date(bond, settlement_date)

        accrued_detail = calculate_accrued_interest_detail(bond, settlement_date)
        cf_times = compute_remaining_cashflow_times(bond, settlement_date)
        if not cf_times:
            raise InvalidTermSheetError(
                "No future cash flows remain after settlement date.",
                details={"settlement_date": settlement_date.isoformat()},
            )

        if flat_yield is not None:
            dirty_raw, d1_raw, d2_raw, weighted_time, valued_cfs = _price_cf_times_from_yield_impl(
                cf_times,
                flat_yield,
                bond.compounding_convention,
                bond.coupon_frequency,
                allow_negative_yields=allow_negative_yields,
                compute_derivatives=True,
                build_cashflows=include_cashflows,
            )
            ytm_raw = flat_yield
            risk_dirty = dirty_raw
        else:
            assert curve is not None
            curve_res = price_bond_from_curve(
                bond,
                settlement_date,
                curve,
                spread_bps=spread_bps,
                cf_times=cf_times,
                build_cashflows=include_cashflows,
                _validated=True,
            )
            dirty_raw = curve_res.dirty_price
            valued_cfs = curve_res.valued_cashflows
            ytm_raw, _, _, _ = solve_ytm_raw(
                bond,
                settlement_date,
                target_dirty_price=dirty_raw,
                config=YieldSolverConfig(allow_negative_yields=allow_negative_yields),
                cf_times=cf_times,
            )
            risk_dirty, d1_raw, d2_raw, weighted_time, _ = _price_cf_times_from_yield_impl(
                cf_times,
                ytm_raw,
                bond.compounding_convention,
                bond.coupon_frequency,
                allow_negative_yields=allow_negative_yields,
                compute_derivatives=True,
                build_cashflows=False,
            )

        accrued_raw = accrued_detail.accrued_interest
        clean_raw = dirty_raw - accrued_raw
        scale_100 = _HUNDRED / bond.face_value

        risk = _compute_shared_risk_metrics(
            bond,
            settlement_date,
            cf_times,
            ytm_raw,
            base_dirty=risk_dirty if curve is None else dirty_raw,
            base_d1=d1_raw,
            base_d2=d2_raw,
            base_weighted_time=weighted_time,
            curve=curve,
            spread_bps=spread_bps,
            bump_bps=bump_bps,
            allow_negative_yields=allow_negative_yields,
            rc=rc,
        )

        q_price = lambda v: quantize_decimal(v, rc.price_decimals, rc.rounding_mode)
        q_yield = lambda v: quantize_decimal(v, rc.yield_decimals, rc.rounding_mode)

        if include_cashflows:
            quantized_cfs = tuple(
                CashFlowItem(
                    sequence_no=cf.sequence_no,
                    accrual_start_date=cf.accrual_start_date,
                    accrual_end_date=cf.accrual_end_date,
                    payment_date=cf.payment_date,
                    accrual_days=cf.accrual_days,
                    day_count_fraction=quantize_decimal(cf.day_count_fraction, 10, rc.rounding_mode),
                    coupon_amount=q_price(cf.coupon_amount),
                    principal_amount=q_price(cf.principal_amount),
                    total_cashflow=q_price(cf.total_cashflow),
                    stub_type=cf.stub_type,
                    is_stub=cf.is_stub,
                    is_ex_dividend_excluded=cf.is_ex_dividend_excluded,
                    time_to_payment_years=quantize_decimal(cf.time_to_payment_years or _ZERO, 10, rc.rounding_mode),
                    discount_factor=quantize_decimal(cf.discount_factor or Decimal("1"), 12, rc.rounding_mode),
                    present_value=q_price(cf.present_value or _ZERO),
                )
                for cf in valued_cfs
            )
        else:
            quantized_cfs = ()

        assumptions: dict[str, str | int | bool] = {
            "day_count_convention": bond.day_count_convention.value,
            "compounding_convention": bond.compounding_convention.value,
            "business_day_convention": bond.business_day_convention.value,
            "schedule_direction": bond.schedule_direction.value,
            "adjusted_accrual": bond.adjusted_accrual,
            "end_of_month": bond.end_of_month,
            "ex_dividend_days": bond.ex_dividend_days,
            "rounding_mode": rc.rounding_mode.value,
            "allow_negative_yields": allow_negative_yields,
            "valuation_source": "FLAT_YIELD" if flat_yield is not None else "ZERO_CURVE",
            "bump_bps": str(bump_bps),
        }

        return ValuationResult(
            settlement_date=settlement_date,
            dirty_price=q_price(dirty_raw),
            clean_price=q_price(clean_raw),
            accrued_interest=q_price(accrued_raw),
            dirty_price_per_100=q_price(dirty_raw * scale_100),
            clean_price_per_100=q_price(clean_raw * scale_100),
            accrued_interest_per_100=q_price(accrued_raw * scale_100),
            ytm=q_yield(ytm_raw),
            risk_metrics=risk,
            cashflows=quantized_cfs,
            assumptions=assumptions,
        )
