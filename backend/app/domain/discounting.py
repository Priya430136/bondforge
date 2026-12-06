"""Module 7: Discount Factor Calculation.

Computes exact ``Decimal`` discount factors ``DF(y, t)`` and analytical yield
derivatives ``dDF/dy`` and ``d2DF/dy2`` across all supported compounding modes,
plus a vectorized ``NumPy`` helper for high-throughput numerical scenario grids.

Formulas:
1. Periodic (``m`` payments/year) and Annual (``m = 1``):
   - ``DF(y, t)   = (1 + y/m)^(-m * t)``
   - ``dDF/dy     = -t * DF(y, t) / (1 + y/m)``
   - ``d2DF/dy2   = t * (t + 1/m) * DF(y, t) / (1 + y/m)^2``
   Domain: ``1 + y/m > 0`` (i.e. ``y > -m``).

2. Continuous compounding:
   - ``DF(y, t)   = exp(-y * t)``
   - ``dDF/dy     = -t * DF(y, t)``
   - ``d2DF/dy2   = t^2 * DF(y, t)``
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from app.core.exceptions import InvalidTermSheetError, UnsupportedConventionError
from app.domain.models import CompoundingConvention, CouponFrequency
from app.domain.validation import compounding_frequency_divisor, validate_yield_domain

if TYPE_CHECKING:
    import numpy as np


def discount_factor(
    yield_rate: Decimal,
    time_years: Decimal,
    compounding: CompoundingConvention,
    frequency: CouponFrequency = CouponFrequency.SEMI_ANNUAL,
    *,
    allow_negative_yields: bool = True,
) -> Decimal:
    """Return exact ``Decimal`` discount factor ``DF(y, t)``."""
    df, _, _ = discount_factor_and_derivatives(
        yield_rate=yield_rate,
        time_years=time_years,
        compounding=compounding,
        frequency=frequency,
        allow_negative_yields=allow_negative_yields,
    )
    return df


def discount_factor_and_derivatives(
    yield_rate: Decimal,
    time_years: Decimal,
    compounding: CompoundingConvention,
    frequency: CouponFrequency = CouponFrequency.SEMI_ANNUAL,
    *,
    allow_negative_yields: bool = True,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return ``(DF, dDF/dy, d2DF/dy2)`` in exact 28-digit ``Decimal`` arithmetic."""
    if not time_years.is_finite() or time_years < Decimal("0"):
        raise InvalidTermSheetError(
            "Time to payment must be a finite non-negative Decimal.",
            details={"time_years": str(time_years)},
        )
    validate_yield_domain(
        yield_rate,
        compounding,
        frequency,
        allow_negative_yields=allow_negative_yields,
    )

    if time_years == Decimal("0"):
        return Decimal("1"), Decimal("0"), Decimal("0")

    if compounding == CompoundingConvention.CONTINUOUS:
        df = (-yield_rate * time_years).exp()
        d1 = -time_years * df
        d2 = (time_years * time_years) * df
        return df, d1, d2

    if compounding in (CompoundingConvention.PERIODIC, CompoundingConvention.ANNUAL):
        m = Decimal(compounding_frequency_divisor(frequency, compounding))
        base = Decimal("1") + (yield_rate / m)
        exponent = m * time_years
        # Exact fractional exponentiation in Decimal via exp(-m * t * ln(1 + y/m))
        df = (-exponent * base.ln()).exp()
        inv_base = Decimal("1") / base
        d1 = -time_years * df * inv_base
        d2 = time_years * (time_years + (Decimal("1") / m)) * df * inv_base * inv_base
        return df, d1, d2

    raise UnsupportedConventionError(
        f"Compounding convention '{compounding}' is not supported.",
        details={"compounding_convention": str(compounding)},
    )


def vectorized_discount_factors(
    yields: np.ndarray,
    times: np.ndarray,
    compounding: CompoundingConvention,
    frequency: CouponFrequency = CouponFrequency.SEMI_ANNUAL,
) -> np.ndarray:
    """Vectorized ``NumPy`` float64 discount factor matrix for numerical grids.

    Parameters
    ----------
    yields:
        1D or column array of yields (e.g. shape ``(N, 1)``).
    times:
        1D or row array of times in years (e.g. shape ``(1, K)`` or ``(N, K)``).
    """
    import numpy as np

    y_arr = np.asarray(yields, dtype=np.float64)
    t_arr = np.asarray(times, dtype=np.float64)

    if np.any(t_arr < 0.0):
        raise InvalidTermSheetError("Negative cash-flow times are not permitted in vectorized discounting.")

    if compounding == CompoundingConvention.CONTINUOUS:
        return np.exp(-y_arr * t_arr)

    m = float(compounding_frequency_divisor(frequency, compounding))
    base = 1.0 + (y_arr / m)
    if np.any(base <= 0.0):
        raise InvalidTermSheetError(
            f"Vectorized yield array violates periodic compounding domain (1 + y/{int(m)} <= 0)."
        )
    return np.power(base, -m * t_arr)
