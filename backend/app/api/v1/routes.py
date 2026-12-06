"""API v1 router aggregating modular Bonds, Pricing, Analytics, Market Data, and System endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.dependencies import get_repository
from app.api.v1.endpoints import analytics, bonds, market_data, pricing, system
from app.api.v1.schemas import (
    ElasticityRequest,
    ElasticityResponse,
    SensitivityRequest,
    SensitivityResponse,
    YieldSolveRequest,
    YieldSolveResponse,
)
from app.core.config import get_settings
from app.infrastructure.db.repositories import BondForgeRepository

settings = get_settings()

router = APIRouter(prefix=settings.api_v1_prefix)
router.include_router(system.router)
router.include_router(bonds.router)
router.include_router(pricing.router)
router.include_router(analytics.router)
router.include_router(market_data.router)


# Backward-compatible aliases hidden from Swagger UI so OpenAPI stays focused on canonical /analytics/* paths
@router.post("/pricing/yield", response_model=YieldSolveResponse, include_in_schema=False)
async def _legacy_pricing_yield(
    payload: YieldSolveRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> YieldSolveResponse:
    return await analytics.analytics_yield(payload, repo)


@router.post("/pricing/sensitivity", response_model=SensitivityResponse, include_in_schema=False)
async def _legacy_pricing_sensitivity(
    payload: SensitivityRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> SensitivityResponse:
    return await analytics.analytics_sensitivity(payload, repo)


@router.post("/pricing/elasticity", response_model=ElasticityResponse, include_in_schema=False)
async def _legacy_pricing_elasticity(
    payload: ElasticityRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> ElasticityResponse:
    return await analytics.analytics_elasticity(payload, repo)
