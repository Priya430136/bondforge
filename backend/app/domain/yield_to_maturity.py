"""Module 10: Yield to Maturity (YTM) Calculation.

Solves the nonlinear pricing equation:
    ``f(y) = P_dirty(y) - P_target_dirty = 0``

Algorithm (Safeguarded Newton-Raphson + Brent's Method Fallback):
1. Validates the target price (> 0), term sheet, settlement date, and solver config.
2. Enforces the compounding yield domain (``y > -m`` for periodic/annual compounding,
   or ``y >= 0`` when ``allow_negative_yields=False``).
3. Deterministically brackets the root ``[a, b]`` such that ``f(a) >= 0 >= f(b)``
   (exploiting strict monotonicity of option-free non-negative cash-flow bonds).
4. Runs **Safeguarded Newton-Raphson** using the exact analytical derivative
   ``f'(y) = dP_dirty/dy`` from :mod:`app.domain.pricing`, retaining bracket guarantees.
5. Whenever a Newton step leaves the bracket or fails to achieve sufficient bracket
   contraction, automatically switches to **Brent's Method** (inverse quadratic
   interpolation / secant / bisection) which guarantees superlinear convergence on
   smooth functions and guaranteed bracket convergence on pathological inputs.
6. Raises :class:`YieldConvergenceError` with diagnostic details on non-convergence
   or unbracketable target prices.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.core.exceptions import InvalidTermSheetError, YieldConvergenceError
from app.core.precision import financial_context, quantize_decimal
from app.domain.accrued_interest import calculate_accrued_interest_detail
from app.domain.cashflows import compute_remaining_cashflow_times
from app.domain.models import (
    BondSpec,
    CashFlowItem,
    CompoundingConvention,
    CouponPeriod,
    PriceBasis,
    RoundingConfig,
    YieldSolveResult,
    YieldSolverConfig,
)
from app.domain.pricing import (
    _price_cf_times_from_yield_impl,
    dirty_price_and_d1_from_yield,
    dirty_price_only_from_yield,
)
from app.domain.validation import (
    compounding_frequency_divisor,
    validate_bond_term_sheet,
    validate_settlement_date,
    validate_solver_config,
)


def _domain_lower_bound(bond: BondSpec, config: YieldSolverConfig) -> Decimal:
    if not config.allow_negative_yields:
        domain_min = Decimal("0")
    elif bond.compounding_convention == CompoundingConvention.CONTINUOUS:
        domain_min = Decimal("-4.5")
    else:
        m = Decimal(compounding_frequency_divisor(bond.coupon_frequency, bond.compounding_convention))
        domain_min = -m + Decimal("0.0001")

    if config.min_yield_bound is not None:
        return max(domain_min, config.min_yield_bound)
    return domain_min


def _brent_solve(
    eval_f,
    a: Decimal,
    b: Decimal,
    fa: Decimal,
    fb: Decimal,
    tolerance: Decimal,
    remaining_iters: int,
) -> tuple[Decimal, int, Decimal]:
    """Pure Decimal Brent's root-finding method (inverse quadratic / secant / bisection)."""
    c = a
    fc = fa
    d = b - a
    e = d

    for step in range(1, remaining_iters + 1):
        if (fb > Decimal("0") and fc > Decimal("0")) or (fb < Decimal("0") and fc < Decimal("0")):
            c = a
            fc = fa
            d = b - a
            e = d

        if abs(fc) < abs(fb):
            a, b, c = b, c, b
            fa, fb, fc = fb, fc, fb

        tol_act = Decimal("2") * Decimal("1e-18") * abs(b) + tolerance / Decimal("2")
        m = (c - b) / Decimal("2")

        if abs(fb) <= tolerance or abs(m) <= tol_act:
            return b, step, abs(fb)

        if abs(e) >= tol_act and abs(fa) > abs(fb):
            s = fb / fa
            if a == c:
                # Secant step
                p = Decimal("2") * m * s
                q = Decimal("1") - s
            else:
                # Inverse quadratic interpolation
                q_ratio = fa / fc
                r_ratio = fb / fc
                p = s * (
                    Decimal("2") * m * q_ratio * (q_ratio - r_ratio)
                    - (b - a) * (r_ratio - Decimal("1"))
                )
                q = (q_ratio - Decimal("1")) * (r_ratio - Decimal("1")) * (s - Decimal("1"))

            if p > Decimal("0"):
                q = -q
            p = abs(p)

            cond1 = Decimal("2") * p < min(
                Decimal("3") * m * q - abs(tol_act * q),
                abs(e * q),
            )
            if q != Decimal("0") and cond1:
                e = d
                d = p / q
            else:
                d = m
                e = m
        else:
            d = m
            e = m

        a = b
        fa = fb
        if abs(d) > tol_act:
            b = b + d
        else:
            b = b + (tol_act if m > Decimal("0") else -tol_act)
        fb = eval_f(b)

    raise YieldConvergenceError(
        "Brent's method failed to converge within the allocated iteration budget.",
        details={"last_yield": str(b), "residual": str(abs(fb)), "tolerance": str(tolerance)},
    )


def solve_ytm_raw(
    bond: BondSpec,
    settlement_date: date,
    target_dirty_price: Decimal,
    *,
    config: YieldSolverConfig | None = None,
    cashflows: tuple[CashFlowItem, ...] | None = None,
    periods: tuple[CouponPeriod, ...] | None = None,
    cf_times: tuple[tuple[CashFlowItem, Decimal], ...] | None = None,
) -> tuple[Decimal, int, Decimal, str]:
    """Solve ``P_dirty(y) = target_dirty_price`` returning ``(ytm, iterations, residual, method)``."""
    cfg = config or YieldSolverConfig()
    validate_bond_term_sheet(bond)
    validate_settlement_date(bond, settlement_date)
    validate_solver_config(cfg)

    if not target_dirty_price.is_finite() or target_dirty_price <= Decimal("0"):
        raise InvalidTermSheetError(
            "Target dirty price must be a strictly positive finite Decimal.",
            details={"target_dirty_price": str(target_dirty_price)},
        )

    resolved_cf_times = (
        cf_times
        if cf_times is not None
        else compute_remaining_cashflow_times(bond, settlement_date, cashflows=cashflows, periods=periods)
    )
    if not resolved_cf_times:
        raise InvalidTermSheetError(
            "No future cash flows remain after settlement date.",
            details={"settlement_date": settlement_date.isoformat()},
        )

    low_limit = _domain_lower_bound(bond, cfg)
    high_limit = cfg.max_yield_bound
    comp = bond.compounding_convention
    freq = bond.coupon_frequency
    allow_neg = cfg.allow_negative_yields

    def eval_f_only(y: Decimal) -> Decimal:
        return dirty_price_only_from_yield(
            resolved_cf_times, y, comp, freq, allow_negative_yields=allow_neg
        ) - target_dirty_price

    def eval_fn(y: Decimal) -> tuple[Decimal, Decimal]:
        dirty, d1 = dirty_price_and_d1_from_yield(
            resolved_cf_times, y, comp, freq, allow_negative_yields=allow_neg
        )
        return dirty - target_dirty_price, d1

    # Deterministic bracket search
    low = max(low_limit, Decimal("0") if not cfg.allow_negative_yields else Decimal("-0.25"))
    high = min(high_limit, Decimal("0.50"))
    if low >= high:
        low = low_limit
        high = high_limit

    f_low = eval_f_only(low)
    f_high = eval_f_only(high)

    # Expand lower bound toward low_limit if target price exceeds P(low)
    expand_steps = 0
    while f_low < Decimal("0") and low > low_limit and expand_steps < 25:
        low = max(low_limit, (low + low_limit) / Decimal("2") if low < Decimal("0") else low - Decimal("0.25"))
        f_low = eval_f_only(low)
        expand_steps += 1
        if low == low_limit:
            break

    # Expand upper bound toward high_limit if target price is below P(high)
    expand_steps = 0
    while f_high > Decimal("0") and high < high_limit and expand_steps < 30:
        high = min(high_limit, high * Decimal("2"))
        f_high = eval_f_only(high)
        expand_steps += 1
        if high == high_limit:
            break

    if abs(f_low) <= cfg.tolerance:
        return low, 0, abs(f_low), "BRACKET_EXACT"
    if abs(f_high) <= cfg.tolerance:
        return high, 0, abs(f_high), "BRACKET_EXACT"

    if f_low * f_high > Decimal("0"):
        raise YieldConvergenceError(
            "Unable to bracket a valid Yield to Maturity within the permitted yield domain.",
            details={
                "target_dirty_price": str(target_dirty_price),
                "bracket_low": str(low),
                "bracket_high": str(high),
                "price_at_low": str(f_low + target_dirty_price),
                "price_at_high": str(f_high + target_dirty_price),
                "allow_negative_yields": cfg.allow_negative_yields,
            },
        )

    # Initial guess: coupon rate if strictly inside bracket, otherwise bracket midpoint
    y = bond.coupon_rate if low < bond.coupon_rate < high else (low + high) / Decimal("2")
    stagnant_steps = 0
    prev_width = high - low

    for iteration in range(1, cfg.max_iterations + 1):
        fy, dfy = eval_fn(y)
        if abs(fy) <= cfg.tolerance:
            return y, iteration, abs(fy), "SAFEGUARDED_NEWTON"

        if fy > Decimal("0"):
            low = y
            f_low = fy
        else:
            high = y
            f_high = fy

        width = high - low
        if width <= cfg.tolerance:
            mid = (low + high) / Decimal("2")
            f_mid = eval_f_only(mid)
            return mid, iteration, abs(f_mid), "SAFEGUARDED_NEWTON"

        newton_valid = False
        if dfy != Decimal("0"):
            candidate = y - (fy / dfy)
            if low < candidate < high:
                y = candidate
                newton_valid = True

        if not newton_valid or width > prev_width * Decimal("0.9"):
            stagnant_steps += 1
        else:
            stagnant_steps = 0
        prev_width = width

        # Hand off to Brent's method if Newton leaves the bracket or stalls
        if not newton_valid or stagnant_steps >= 3:
            remaining = max(1, cfg.max_iterations - iteration)
            root, brent_iters, residual = _brent_solve(
                eval_f_only,
                low,
                high,
                f_low,
                f_high,
                cfg.tolerance,
                remaining,
            )
            return root, iteration + brent_iters, residual, "NEWTON_BRENT_HYBRID"

    fy_final = eval_f_only(y)
    raise YieldConvergenceError(
        f"YTM solver did not converge within {cfg.max_iterations} iterations.",
        details={
            "last_yield": str(y),
            "residual": str(abs(fy_final)),
            "tolerance": str(cfg.tolerance),
            "max_iterations": cfg.max_iterations,
        },
    )


def solve_ytm(
    bond: BondSpec,
    settlement_date: date,
    target_price: Decimal,
    price_basis: PriceBasis = PriceBasis.CLEAN,
    *,
    tolerance: Decimal = Decimal("1e-12"),
    max_iterations: int = 100,
    allow_negative_yields: bool = True,
    bump_bps: Decimal = Decimal("1"),
    rounding_config: RoundingConfig | None = None,
) -> YieldSolveResult:
    """Solve Yield to Maturity from a clean or dirty target price and compute full risk metrics."""
    from app.domain.clean_dirty import _compute_shared_risk_metrics

    rc = rounding_config or RoundingConfig()
    solver_cfg = YieldSolverConfig(
        tolerance=tolerance,
        max_iterations=max_iterations,
        allow_negative_yields=allow_negative_yields,
    )

    with financial_context(rc.rounding_mode):
        validate_bond_term_sheet(bond)
        validate_settlement_date(bond, settlement_date)
        validate_solver_config(solver_cfg)

        if not target_price.is_finite() or target_price <= Decimal("0"):
            raise InvalidTermSheetError(
                "Target market price must be strictly positive.",
                details={"target_price": str(target_price)},
            )

        accrued_detail = calculate_accrued_interest_detail(bond, settlement_date)
        accrued_raw = accrued_detail.accrued_interest
        cf_times = compute_remaining_cashflow_times(bond, settlement_date)
        if not cf_times:
            raise InvalidTermSheetError(
                "No future cash flows remain after settlement date.",
                details={"settlement_date": settlement_date.isoformat()},
            )

        target_dirty = target_price + accrued_raw if price_basis == PriceBasis.CLEAN else target_price
        ytm_raw, iterations, residual, method_used = solve_ytm_raw(
            bond,
            settlement_date,
            target_dirty_price=target_dirty,
            config=solver_cfg,
            cf_times=cf_times,
        )

        implied_dirty, d1_raw, d2_raw, weighted_time, _ = _price_cf_times_from_yield_impl(
            cf_times,
            ytm_raw,
            bond.compounding_convention,
            bond.coupon_frequency,
            allow_negative_yields=allow_negative_yields,
            compute_derivatives=True,
            build_cashflows=False,
        )
        implied_clean = implied_dirty - accrued_raw

        risk = _compute_shared_risk_metrics(
            bond,
            settlement_date,
            cf_times,
            ytm_raw,
            base_dirty=implied_dirty,
            base_d1=d1_raw,
            base_d2=d2_raw,
            base_weighted_time=weighted_time,
            curve=None,
            spread_bps=Decimal("0"),
            bump_bps=bump_bps,
            allow_negative_yields=allow_negative_yields,
            rc=rc,
        )

        q_price = lambda v: quantize_decimal(v, rc.price_decimals, rc.rounding_mode)
        q_yield = lambda v: quantize_decimal(v, rc.yield_decimals, rc.rounding_mode)

        return YieldSolveResult(
            ytm=q_yield(ytm_raw),
            implied_clean_price=q_price(implied_clean),
            implied_dirty_price=q_price(implied_dirty),
            accrued_interest=q_price(accrued_raw),
            iterations=iterations,
            residual=quantize_decimal(residual, 14, rc.rounding_mode),
            method_used=method_used,
            risk_metrics=risk,
        )
