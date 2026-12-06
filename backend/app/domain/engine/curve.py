from __future__ import annotations

from decimal import Decimal

from app.core.exceptions import (
    CurveExtrapolationError,
    UnsupportedConventionError,
)
from app.domain.discounting import discount_factor_and_derivatives
from app.domain.models import (
    CompoundingConvention,
    CouponFrequency,
    ExtrapolationPolicy,
    InterpolationMethod,
    YieldCurvePoint,
    YieldCurveSpec,
)
from app.domain.validation import validate_yield_curve


def _validate_curve(curve: YieldCurveSpec) -> list[YieldCurvePoint]:
    validate_yield_curve(curve)
    return sorted(curve.points, key=lambda p: p.tenor_years)


def _natural_cubic_spline_eval(xs: list[Decimal], ys: list[Decimal], x: Decimal) -> Decimal:
    n = len(xs)
    if n < 3:
        # Fallback to linear when fewer than 3 knots
        for i in range(n - 1):
            if xs[i] <= x <= xs[i + 1]:
                w = (x - xs[i]) / (xs[i + 1] - xs[i])
                return ys[i] + w * (ys[i + 1] - ys[i])
        return ys[-1]

    h = [xs[i + 1] - xs[i] for i in range(n - 1)]
    alpha = [Decimal("0")] * n
    for i in range(1, n - 1):
        alpha[i] = (Decimal("3") / h[i]) * (ys[i + 1] - ys[i]) - (Decimal("3") / h[i - 1]) * (ys[i] - ys[i - 1])

    l = [Decimal("1")] + [Decimal("0")] * (n - 1)
    mu = [Decimal("0")] * n
    z = [Decimal("0")] * n

    for i in range(1, n - 1):
        l[i] = Decimal("2") * (xs[i + 1] - xs[i - 1]) - h[i - 1] * mu[i - 1]
        mu[i] = h[i] / l[i]
        z[i] = (alpha[i] - h[i - 1] * z[i - 1]) / l[i]

    l[n - 1] = Decimal("1")
    c = [Decimal("0")] * n
    b = [Decimal("0")] * (n - 1)
    d = [Decimal("0")] * (n - 1)

    for j in range(n - 2, -1, -1):
        c[j] = z[j] - mu[j] * c[j + 1]
        b[j] = (ys[j + 1] - ys[j]) / h[j] - h[j] * (c[j + 1] + Decimal("2") * c[j]) / Decimal("3")
        d[j] = (c[j + 1] - c[j]) / (Decimal("3") * h[j])

    seg = 0
    for i in range(n - 1):
        if xs[i] <= x <= xs[i + 1]:
            seg = i
            break
    dx = x - xs[seg]
    return ys[seg] + b[seg] * dx + c[seg] * dx * dx + d[seg] * dx * dx * dx


def interpolate_zero_rate(curve: YieldCurveSpec, tenor_years: Decimal) -> Decimal:
    pts = _validate_curve(curve)
    if tenor_years <= Decimal("0"):
        return pts[0].rate

    min_t = pts[0].tenor_years
    max_t = pts[-1].tenor_years

    if tenor_years < min_t:
        if curve.extrapolation_policy == ExtrapolationPolicy.FLAT:
            return pts[0].rate
        raise CurveExtrapolationError(
            "Cash-flow tenor is shorter than the earliest curve knot and extrapolation is disabled.",
            details={"tenor_years": str(tenor_years), "min_curve_tenor": str(min_t)},
        )
    if tenor_years > max_t:
        if curve.extrapolation_policy == ExtrapolationPolicy.FLAT:
            return pts[-1].rate
        raise CurveExtrapolationError(
            "Cash-flow tenor exceeds the longest curve knot and extrapolation is disabled.",
            details={"tenor_years": str(tenor_years), "max_curve_tenor": str(max_t)},
        )

    for pt in pts:
        if pt.tenor_years == tenor_years:
            return pt.rate

    if curve.interpolation_method == InterpolationMethod.LINEAR_ZERO:
        for i in range(len(pts) - 1):
            if pts[i].tenor_years <= tenor_years <= pts[i + 1].tenor_years:
                w = (tenor_years - pts[i].tenor_years) / (pts[i + 1].tenor_years - pts[i].tenor_years)
                return pts[i].rate + w * (pts[i + 1].rate - pts[i].rate)

    if curve.interpolation_method == InterpolationMethod.LOG_LINEAR_DF:
        for i in range(len(pts) - 1):
            if pts[i].tenor_years <= tenor_years <= pts[i + 1].tenor_years:
                t1, r1 = pts[i].tenor_years, pts[i].rate
                t2, r2 = pts[i + 1].tenor_years, pts[i + 1].rate
                df1, _, _ = discount_factor_and_derivatives(r1, t1, curve.compounding_convention, CouponFrequency.ANNUAL)
                df2, _, _ = discount_factor_and_derivatives(r2, t2, curve.compounding_convention, CouponFrequency.ANNUAL)
                w = (tenor_years - t1) / (t2 - t1)
                ln_df = df1.ln() + w * (df2.ln() - df1.ln())
                df_t = ln_df.exp()
                del df_t
                if curve.compounding_convention == CompoundingConvention.CONTINUOUS:
                    return -ln_df / tenor_years
                if curve.compounding_convention in (
                    CompoundingConvention.ANNUAL,
                    CompoundingConvention.PERIODIC,
                ):
                    # A curve specification has no coupon-frequency field. PERIODIC
                    # and ANNUAL therefore use the annual effective base in this
                    # implementation: DF(t) = (1 + r)^(-t).
                    return ((-ln_df / tenor_years).exp()) - Decimal("1")

    if curve.interpolation_method == InterpolationMethod.CUBIC_SPLINE_ZERO:
        xs = [p.tenor_years for p in pts]
        ys = [p.rate for p in pts]
        return _natural_cubic_spline_eval(xs, ys, tenor_years)

    raise UnsupportedConventionError(
        f"Curve interpolation method '{curve.interpolation_method}' is not supported.",
        details={"interpolation_method": str(curve.interpolation_method)},
    )


def curve_discount_factor(
    curve: YieldCurveSpec,
    tenor_years: Decimal,
    spread_decimal: Decimal = Decimal("0"),
) -> Decimal:
    zero_rate = interpolate_zero_rate(curve, tenor_years) + spread_decimal
    df, _, _ = discount_factor_and_derivatives(
        zero_rate,
        tenor_years,
        curve.compounding_convention,
        CouponFrequency.ANNUAL,
    )
    return df
