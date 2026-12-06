"""Module 11: Duration Calculation.

Computes analytical and finite-difference fixed-income duration metrics:

Formulas:
- **Macaulay Duration** (years):
  ``D_mac = (1 / P_dirty) * sum_i (t_i * PV_i)``
- **Modified Duration** (years):
  ``D_mod = -(1 / P_dirty) * (dP_dirty / dy)``
  (Equals ``D_mac / (1 + y/m)`` under periodic compounding and ``D_mac`` under continuous compounding.)
- **Dollar Duration**:
  ``D_$ = -dP_dirty / dy = P_dirty * D_mod``
- **DV01 / PV01** (price value of 1 basis point = 0.0001 yield shift):
  ``DV01 = D_$ * 10^(-4)``
- **Effective Duration** (central finite-difference bump-and-reprice for ``dy = bump_bps / 10000``):
  ``D_eff = (P(y - dy) - P(y + dy)) / (2 * P(y) * dy)``
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.core.exceptions import InvalidTermSheetError
from app.core.precision import financial_context, quantize_decimal
from app.domain.cashflows import compute_remaining_cashflow_times
from app.domain.models import (
    BondSpec,
    CashFlowItem,
    CouponPeriod,
    DurationResult,
    RoundingConfig,
    YieldCurveSpec,
)
from app.domain.pricing import (
    _price_cf_times_from_yield_impl,
    dirty_price_only_from_yield,
    price_bond_from_curve,
)
from app.domain.validation import validate_bond_term_sheet, validate_settlement_date, validate_yield_domain


def calculate_duration(
    bond: BondSpec,
    settlement_date: date,
    ytm: Decimal,
    *,
    curve: YieldCurveSpec | None = None,
    spread_bps: Decimal = Decimal("0"),
    bump_bps: Decimal = Decimal("1"),
    allow_negative_yields: bool = True,
    rounding_config: RoundingConfig | None = None,
    cashflows: tuple[CashFlowItem, ...] | None = None,
    periods: tuple[CouponPeriod, ...] | None = None,
) -> DurationResult:
    """Compute Macaulay, Modified, Effective Duration, Dollar Duration, and DV01."""
    if not bump_bps.is_finite() or bump_bps <= Decimal("0"):
        raise InvalidTermSheetError(
            "Duration bump_bps must be a strictly positive finite Decimal.",
            details={"bump_bps": str(bump_bps)},
        )

    rc = rounding_config or RoundingConfig()
    with financial_context(rc.rounding_mode):
        validate_bond_term_sheet(bond)
        validate_settlement_date(bond, settlement_date)

        cf_times = compute_remaining_cashflow_times(
            bond, settlement_date, cashflows=cashflows, periods=periods
        )
        if not cf_times:
            raise InvalidTermSheetError(
                "No future cash flows remain after settlement date.",
                details={"settlement_date": settlement_date.isoformat()},
            )

        dirty, d1, _, weighted_time, _ = _price_cf_times_from_yield_impl(
            cf_times,
            ytm,
            bond.compounding_convention,
            bond.coupon_frequency,
            allow_negative_yields=allow_negative_yields,
            compute_derivatives=True,
            build_cashflows=False,
        )

        if dirty <= Decimal("0"):
            raise InvalidTermSheetError("Dirty price must be strictly positive to compute duration.")

        macaulay_dur = weighted_time / dirty
        modified_dur = -d1 / dirty
        dollar_dur = -d1
        dv01 = dollar_dur * Decimal("0.0001")

        dy = bump_bps / Decimal("10000")
        if curve is not None:
            p0 = price_bond_from_curve(
                bond, settlement_date, curve, spread_bps=spread_bps, cf_times=cf_times, build_cashflows=False, _validated=True
            ).dirty_price
            p_up = price_bond_from_curve(
                bond, settlement_date, curve, spread_bps=spread_bps + bump_bps, cf_times=cf_times, build_cashflows=False, _validated=True
            ).dirty_price
            p_dn = price_bond_from_curve(
                bond, settlement_date, curve, spread_bps=spread_bps - bump_bps, cf_times=cf_times, build_cashflows=False, _validated=True
            ).dirty_price
            effective_dur = (p_dn - p_up) / (Decimal("2") * p0 * dy)
        else:
            p0 = dirty
            p_up = dirty_price_only_from_yield(
                cf_times,
                ytm + dy,
                bond.compounding_convention,
                bond.coupon_frequency,
                allow_negative_yields=allow_negative_yields,
            )
            can_bump_down = True
            try:
                validate_yield_domain(
                    ytm - dy,
                    bond.compounding_convention,
                    bond.coupon_frequency,
                    allow_negative_yields=allow_negative_yields,
                )
            except InvalidTermSheetError:
                can_bump_down = False

            if can_bump_down:
                p_dn = dirty_price_only_from_yield(
                    cf_times,
                    ytm - dy,
                    bond.compounding_convention,
                    bond.coupon_frequency,
                    allow_negative_yields=allow_negative_yields,
                )
                effective_dur = (p_dn - p_up) / (Decimal("2") * p0 * dy)
            else:
                p_up2 = dirty_price_only_from_yield(
                    cf_times,
                    ytm + Decimal("2") * dy,
                    bond.compounding_convention,
                    bond.coupon_frequency,
                    allow_negative_yields=allow_negative_yields,
                )
                effective_dur = (Decimal("3") * p0 - Decimal("4") * p_up + p_up2) / (Decimal("2") * p0 * dy)

        q_risk = lambda v: quantize_decimal(v, rc.risk_decimals, rc.rounding_mode)
        q_price = lambda v: quantize_decimal(v, rc.price_decimals, rc.rounding_mode)

        return DurationResult(
            macaulay_duration=q_risk(macaulay_dur),
            modified_duration=q_risk(modified_dur),
            effective_duration=q_risk(effective_dur),
            dollar_duration=q_price(dollar_dur),
            dv01=q_price(dv01),
            bump_bps=bump_bps,
        )
