"""Fixed-income analytics endpoints: YTM, Duration & Convexity, Sensitivity, and PED."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.dependencies import get_repository
from app.api.v1.endpoints.pricing import resolve_bond_source
from app.api.v1.schemas import (
    DurationConvexityRequest,
    DurationConvexityResponse,
    ElasticityRequest,
    ElasticityResponse,
    ErrorEnvelopeOut,
    SensitivityRequest,
    SensitivityResponse,
    YieldSolveRequest,
    YieldSolveResponse,
)
from app.infrastructure.db.repositories import BondForgeRepository
from app.services.pricing_service import PricingApplicationService, snapshot_model_to_curve

router = APIRouter(prefix="/analytics", tags=["Analytics"])


@router.post(
    "/yield",
    response_model=YieldSolveResponse,
    responses={
        404: {"model": ErrorEnvelopeOut, "description": "Referenced bond not found"},
        422: {"model": ErrorEnvelopeOut, "description": "Solver convergence or domain error"},
    },
    summary="Calculate yield to maturity",
    description=(
        "Solves Yield to Maturity (YTM) from a target clean or dirty price using safeguarded "
        "Newton-Raphson with pure-Decimal Brent's method fallback."
    ),
)
async def analytics_yield(
    payload: YieldSolveRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> YieldSolveResponse:
    service = PricingApplicationService(repo)
    bond, bond_id = await resolve_bond_source(repo, payload.bond, payload.bond_id)
    data = await service.execute_yield_solve(
        bond=bond,
        settlement_date=payload.settlement_date,
        target_price=payload.target_price,
        price_basis=payload.price_basis,
        tolerance=payload.tolerance,
        max_iterations=payload.max_iterations,
        allow_negative_yields=payload.allow_negative_yields,
        bump_bps=payload.bump_bps,
        rounding_config=payload.rounding_config.to_domain(),
        persist=payload.persist,
        raw_input_payload=payload.model_dump(mode="json"),
        bond_id=bond_id,
    )
    return YieldSolveResponse(**data)


@router.post(
    "/duration",
    response_model=DurationConvexityResponse,
    responses={
        404: {"model": ErrorEnvelopeOut, "description": "Referenced bond or market snapshot not found"},
        422: {"model": ErrorEnvelopeOut, "description": "Validation or financial domain error"},
    },
    summary="Calculate duration and convexity",
    description=(
        "Computes Macaulay Duration, Modified Duration, Effective Duration, Dollar Duration, DV01, "
        "Analytical Convexity, Effective Convexity, and Dollar Convexity."
    ),
)
async def analytics_duration(
    payload: DurationConvexityRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> DurationConvexityResponse:
    service = PricingApplicationService(repo)
    bond, bond_id = await resolve_bond_source(repo, payload.bond, payload.bond_id)

    curve = None
    if payload.market_snapshot_id is not None:
        snap = await repo.get_market_snapshot(payload.market_snapshot_id)
        curve = snapshot_model_to_curve(snap)
    elif payload.inline_curve is not None:
        curve = payload.inline_curve.to_domain()

    data = await service.execute_duration_convexity(
        bond=bond,
        settlement_date=payload.settlement_date,
        flat_yield=payload.flat_yield,
        curve=curve,
        spread_bps=payload.spread_bps,
        bump_bps=payload.bump_bps,
        allow_negative_yields=payload.allow_negative_yields,
        rounding_config=payload.rounding_config.to_domain(),
        persist=payload.persist,
        raw_input_payload=payload.model_dump(mode="json"),
        bond_id=bond_id,
        market_snapshot_id=payload.market_snapshot_id,
    )
    return DurationConvexityResponse(**data)


@router.post(
    "/sensitivity",
    response_model=SensitivityResponse,
    responses={
        404: {"model": ErrorEnvelopeOut, "description": "Referenced bond not found"},
        422: {"model": ErrorEnvelopeOut, "description": "Validation or financial domain error"},
    },
    summary="Calculate interest-rate price sensitivity",
    description=(
        "Evaluates exact bond repricing across parallel yield shock scenarios and compares against "
        "1st-order Duration and 2nd-order Duration+Convexity Taylor approximations."
    ),
)
async def analytics_sensitivity(
    payload: SensitivityRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> SensitivityResponse:
    service = PricingApplicationService(repo)
    bond, bond_id = await resolve_bond_source(repo, payload.bond, payload.bond_id)
    data = await service.execute_sensitivity(
        bond=bond,
        settlement_date=payload.settlement_date,
        base_yield=payload.base_yield,
        shock_bps_list=payload.shock_bps,
        allow_negative_yields=payload.allow_negative_yields,
        rounding_config=payload.rounding_config.to_domain(),
        persist=payload.persist,
        raw_input_payload=payload.model_dump(mode="json"),
        bond_id=bond_id,
    )
    return SensitivityResponse(**data)


@router.post(
    "/elasticity",
    response_model=ElasticityResponse,
    responses={
        404: {"model": ErrorEnvelopeOut, "description": "Referenced bond not found"},
        422: {"model": ErrorEnvelopeOut, "description": "Elasticity domain or term-sheet error"},
    },
    summary="Calculate configurable price elasticity of demand",
    description=(
        "Evaluates a separate, caller-configurable demand-response model coupled to yield-shock "
        "bond repricing. Outputs explicitly distinguish analytical simulations from empirically "
        "calibrated market data."
    ),
)
async def analytics_elasticity(
    payload: ElasticityRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> ElasticityResponse:
    service = PricingApplicationService(repo)
    bond, bond_id = await resolve_bond_source(repo, payload.bond, payload.bond_id)
    data = await service.execute_elasticity(
        bond=bond,
        settlement_date=payload.settlement_date,
        base_yield=payload.base_yield,
        elasticity_spec=payload.elasticity_spec.to_domain(),
        shock_bps_list=payload.shock_bps,
        allow_negative_yields=payload.allow_negative_yields,
        rounding_config=payload.rounding_config.to_domain(),
        persist=payload.persist,
        raw_input_payload=payload.model_dump(mode="json"),
        bond_id=bond_id,
    )
    return ElasticityResponse(**data)
