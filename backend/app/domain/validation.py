"""Module 2: Bond Term-Sheet, Settlement, and Yield-Domain Validation.

Enforces strict contractual invariants before any financial calculation executes:
- Positive face and redemption values, finite decimals.
- Consistent coupon rate and payment frequency (including zero-coupon enforcement).
- Strict chronological date ordering across issue, dated, stub, and maturity dates.
- Explicit rejection of matured bonds (settlement_date >= maturity_date) and pre-issue settlement.
- Explicit yield-domain validation for negative and boundary yields under each compounding mode.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.core.exceptions import (
    InvalidTermSheetError,
    SettlementDateError,
    UnsupportedConventionError,
)
from app.domain.models import (
    BondSpec,
    BusinessDayConvention,
    CompoundingConvention,
    CouponFrequency,
    DayCountConvention,
    ScheduleDirection,
    YieldCurveSpec,
    YieldSolverConfig,
)


SUPPORTED_DAY_COUNTS: frozenset[DayCountConvention] = frozenset(DayCountConvention)
SUPPORTED_COMPOUNDING: frozenset[CompoundingConvention] = frozenset(CompoundingConvention)
SUPPORTED_BIZ_DAY: frozenset[BusinessDayConvention] = frozenset(BusinessDayConvention)
SUPPORTED_FREQUENCIES: frozenset[CouponFrequency] = frozenset(CouponFrequency)
SUPPORTED_DIRECTIONS: frozenset[ScheduleDirection] = frozenset(ScheduleDirection)


def _require_finite(value: Decimal, field_name: str) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise InvalidTermSheetError(
            f"Field '{field_name}' must be a finite Decimal value.",
            details={"field": field_name, "value": str(value)},
        )


def validate_bond_term_sheet(bond: BondSpec) -> None:
    """Validate all contractual term-sheet fields and market convention selections."""
    _require_finite(bond.face_value, "face_value")
    _require_finite(bond.redemption_value, "redemption_value")
    _require_finite(bond.coupon_rate, "coupon_rate")

    if bond.face_value <= Decimal("0"):
        raise InvalidTermSheetError(
            "Face value must be strictly positive.",
            details={"face_value": str(bond.face_value)},
        )
    if bond.redemption_value <= Decimal("0"):
        raise InvalidTermSheetError(
            "Redemption value must be strictly positive.",
            details={"redemption_value": str(bond.redemption_value)},
        )
    if bond.coupon_rate < Decimal("0"):
        raise InvalidTermSheetError(
            "Contractual fixed coupon rate cannot be negative.",
            details={"coupon_rate": str(bond.coupon_rate)},
        )

    if bond.coupon_frequency not in SUPPORTED_FREQUENCIES:
        raise UnsupportedConventionError(
            f"Coupon frequency '{bond.coupon_frequency}' is not supported.",
            details={"coupon_frequency": str(bond.coupon_frequency)},
        )
    if bond.day_count_convention not in SUPPORTED_DAY_COUNTS:
        raise UnsupportedConventionError(
            f"Day-count convention '{bond.day_count_convention}' is not supported.",
            details={"day_count_convention": str(bond.day_count_convention)},
        )
    if bond.compounding_convention not in SUPPORTED_COMPOUNDING:
        raise UnsupportedConventionError(
            f"Compounding convention '{bond.compounding_convention}' is not supported.",
            details={"compounding_convention": str(bond.compounding_convention)},
        )
    if bond.business_day_convention not in SUPPORTED_BIZ_DAY:
        raise UnsupportedConventionError(
            f"Business-day convention '{bond.business_day_convention}' is not supported.",
            details={"business_day_convention": str(bond.business_day_convention)},
        )
    if bond.schedule_direction not in SUPPORTED_DIRECTIONS:
        raise UnsupportedConventionError(
            f"Schedule direction '{bond.schedule_direction}' is not supported.",
            details={"schedule_direction": str(bond.schedule_direction)},
        )

    # Zero-coupon consistency
    if bond.coupon_frequency == CouponFrequency.ZERO and bond.coupon_rate != Decimal("0"):
        raise InvalidTermSheetError(
            "Zero-coupon bond (coupon_frequency=0) must have coupon_rate equal to 0.",
            details={"coupon_rate": str(bond.coupon_rate)},
        )
    if bond.coupon_frequency == CouponFrequency.ZERO and (
        bond.first_coupon_date is not None or bond.last_coupon_date is not None
    ):
        raise InvalidTermSheetError(
            "Zero-coupon bond cannot specify first_coupon_date or last_coupon_date.",
        )

    # Chronological date invariants
    if bond.dated_date < bond.issue_date:
        raise InvalidTermSheetError(
            "Dated date (accrual start) cannot precede issue date.",
            details={"issue_date": bond.issue_date.isoformat(), "dated_date": bond.dated_date.isoformat()},
        )
    if bond.maturity_date <= bond.dated_date:
        raise InvalidTermSheetError(
            "Maturity date must be strictly after dated date.",
            details={"dated_date": bond.dated_date.isoformat(), "maturity_date": bond.maturity_date.isoformat()},
        )

    if bond.first_coupon_date is not None:
        if not (bond.dated_date < bond.first_coupon_date <= bond.maturity_date):
            raise InvalidTermSheetError(
                "First coupon date must fall after dated_date and on or before maturity_date.",
                details={
                    "dated_date": bond.dated_date.isoformat(),
                    "first_coupon_date": bond.first_coupon_date.isoformat(),
                    "maturity_date": bond.maturity_date.isoformat(),
                },
            )
    if bond.last_coupon_date is not None:
        if not (bond.dated_date < bond.last_coupon_date < bond.maturity_date):
            raise InvalidTermSheetError(
                "Last coupon date must fall strictly between dated_date and maturity_date.",
                details={
                    "dated_date": bond.dated_date.isoformat(),
                    "last_coupon_date": bond.last_coupon_date.isoformat(),
                    "maturity_date": bond.maturity_date.isoformat(),
                },
            )
    if (
        bond.first_coupon_date is not None
        and bond.last_coupon_date is not None
        and bond.first_coupon_date > bond.last_coupon_date
    ):
        raise InvalidTermSheetError(
            "First coupon date cannot be later than last coupon date.",
            details={
                "first_coupon_date": bond.first_coupon_date.isoformat(),
                "last_coupon_date": bond.last_coupon_date.isoformat(),
            },
        )

    if bond.ex_dividend_days < 0:
        raise InvalidTermSheetError(
            "Ex-dividend days cannot be negative.",
            details={"ex_dividend_days": bond.ex_dividend_days},
        )


def validate_settlement_date(bond: BondSpec, settlement_date: date) -> None:
    """Ensure settlement_date falls on or after issue_date and strictly before maturity_date."""
    if settlement_date < bond.issue_date:
        raise SettlementDateError(
            "Settlement date cannot precede bond issue date.",
            details={
                "settlement_date": settlement_date.isoformat(),
                "issue_date": bond.issue_date.isoformat(),
            },
        )
    if settlement_date >= bond.maturity_date:
        raise SettlementDateError(
            "Bond has already matured: settlement date must be strictly before maturity date.",
            details={
                "settlement_date": settlement_date.isoformat(),
                "maturity_date": bond.maturity_date.isoformat(),
            },
        )


def compounding_frequency_divisor(
    frequency: CouponFrequency,
    compounding: CompoundingConvention,
) -> int:
    """Return compounding periods per year ``m`` (0 for continuous compounding)."""
    if compounding == CompoundingConvention.CONTINUOUS:
        return 0
    if compounding == CompoundingConvention.ANNUAL:
        return 1
    if compounding == CompoundingConvention.PERIODIC:
        return int(frequency) if int(frequency) > 0 else 1
    raise UnsupportedConventionError(
        f"Compounding convention '{compounding}' is not supported.",
        details={"compounding_convention": str(compounding)},
    )


def validate_yield_domain(
    yield_rate: Decimal,
    compounding: CompoundingConvention,
    frequency: CouponFrequency,
    *,
    allow_negative_yields: bool = True,
) -> None:
    """Validate that a market yield lies inside the mathematically valid discounting domain.

    Domain Rules:
    - Yield must be finite.
    - If ``allow_negative_yields`` is False, yields < 0 are rejected.
    - For ``PERIODIC`` / ``ANNUAL`` compounding with frequency ``m``, the compounding base
      ``(1 + y / m)`` must be strictly positive, so ``y > -m`` is strictly required.
    - For ``CONTINUOUS`` compounding, any finite real yield is mathematically defined,
      though extreme negative yields (< -5.0, i.e., -500%) are rejected to prevent overflow.
    """
    _require_finite(yield_rate, "yield_rate")

    if not allow_negative_yields and yield_rate < Decimal("0"):
        raise InvalidTermSheetError(
            "Negative market yields are disallowed by the active valuation configuration.",
            details={"yield_rate": str(yield_rate)},
        )

    if compounding == CompoundingConvention.CONTINUOUS:
        if yield_rate < Decimal("-5") or yield_rate > Decimal("100"):
            raise InvalidTermSheetError(
                "Continuous yield rate is outside safe numerical domain [-5.0, 100.0].",
                details={"yield_rate": str(yield_rate)},
            )
        return

    m = Decimal(compounding_frequency_divisor(frequency, compounding))
    if Decimal("1") + (yield_rate / m) <= Decimal("0"):
        raise InvalidTermSheetError(
            f"Yield rate {yield_rate} violates periodic compounding domain: requires y > -{m} (1 + y/m > 0).",
            details={"yield_rate": str(yield_rate), "compounding_frequency": str(m)},
        )


def validate_yield_curve(curve: YieldCurveSpec) -> None:
    """Validate that a yield curve has strictly positive, strictly unique tenors and finite rates."""
    if not curve.points:
        raise InvalidTermSheetError("Yield curve must contain at least one tenor point.")

    seen_tenors: set[Decimal] = set()
    for pt in curve.points:
        _require_finite(pt.tenor_years, "tenor_years")
        _require_finite(pt.rate, "rate")
        if pt.tenor_years <= Decimal("0"):
            raise InvalidTermSheetError(
                "Yield curve tenor_years must be strictly positive.",
                details={"tenor_years": str(pt.tenor_years)},
            )
        if pt.tenor_years in seen_tenors:
            raise InvalidTermSheetError(
                "Yield curve contains duplicate tenor_years knots.",
                details={"tenor_years": str(pt.tenor_years)},
            )
        validate_yield_domain(
            pt.rate,
            curve.compounding_convention,
            CouponFrequency.ANNUAL,
            allow_negative_yields=True,
        )
        seen_tenors.add(pt.tenor_years)


def validate_solver_config(config: YieldSolverConfig) -> None:
    """Validate numerical solver tolerances, iteration cap, and bounds."""
    _require_finite(config.tolerance, "tolerance")
    _require_finite(config.max_yield_bound, "max_yield_bound")
    if config.tolerance <= Decimal("0"):
        raise InvalidTermSheetError("Solver tolerance must be strictly positive.")
    if config.max_iterations < 1:
        raise InvalidTermSheetError("Solver max_iterations must be at least 1.")
    if config.min_yield_bound is not None:
        _require_finite(config.min_yield_bound, "min_yield_bound")
        if config.min_yield_bound >= config.max_yield_bound:
            raise InvalidTermSheetError("Solver min_yield_bound must be strictly less than max_yield_bound.")
