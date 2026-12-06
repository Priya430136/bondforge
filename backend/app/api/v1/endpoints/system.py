"""System health, readiness, and supported convention discovery endpoints."""

from __future__ import annotations

import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from app.api.v1.schemas import ConventionsResponse, ErrorEnvelopeOut, HealthResponse, ReadyResponse
from app.core.config import Settings, get_settings
from app.core.exceptions import DatabaseUnavailableError
from app.core.precision import RoundingMode
from app.domain.models import (
    BusinessDayConvention,
    CompoundingConvention,
    CouponFrequency,
    DayCountConvention,
    ElasticityModelType,
    ExtrapolationPolicy,
    InterpolationMethod,
    NegativeQuantityPolicy,
    PriceBasis,
    ScheduleDirection,
)
from app.core.metrics import metrics_store
from app.infrastructure.db.session import check_database_health

router = APIRouter(tags=["System"])

_STARTED_AT_MONOTONIC = time.monotonic()


@router.get(
    "/metrics",
    summary="Live API and calculation metrics",
    description="Returns observed request latency, calculation counts, and error statistics collected in-process.",
)
async def system_metrics() -> dict:
    return metrics_store.snapshot()


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Application health status",
    description=(
        "Returns application liveness, API/engine version metadata, uptime, and non-sensitive "
        "PostgreSQL connectivity status. Never exposes connection strings or credentials."
    ),
)
async def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    db_ok = await check_database_health()
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        service="bondforge-api",
        api_version="v1",
        engine_version=settings.engine_version,
        environment=settings.env,
        database="connected" if db_ok else "unavailable",
        timestamp=datetime.now(timezone.utc),
        uptime_seconds=round(time.monotonic() - _STARTED_AT_MONOTONIC, 3),
    )


@router.get(
    "/ready",
    response_model=ReadyResponse,
    responses={503: {"model": ErrorEnvelopeOut, "description": "PostgreSQL is unreachable"}},
    summary="Readiness probe",
    description="Verifies that PostgreSQL is reachable before routing production traffic.",
)
async def ready(settings: Settings = Depends(get_settings)) -> ReadyResponse:
    db_ok = await check_database_health()
    if not db_ok:
        raise DatabaseUnavailableError("PostgreSQL readiness check failed.")
    return ReadyResponse(
        status="ready",
        database="connected",
        engine_version=settings.engine_version,
    )


@router.get(
    "/conventions",
    response_model=ConventionsResponse,
    summary="Supported and unsupported financial conventions",
    description="Explicitly enumerates all supported conventions versus unsupported instrument features.",
)
async def list_conventions() -> ConventionsResponse:
    return ConventionsResponse(
        supported={
            "day_count_conventions": [c.value for c in DayCountConvention],
            "coupon_frequencies": [int(f) for f in CouponFrequency],
            "compounding_conventions": [c.value for c in CompoundingConvention],
            "business_day_conventions": [c.value for c in BusinessDayConvention],
            "schedule_directions": [s.value for s in ScheduleDirection],
            "interpolation_methods": [m.value for m in InterpolationMethod],
            "extrapolation_policies": [p.value for p in ExtrapolationPolicy],
            "rounding_modes": [r.value for r in RoundingMode],
            "price_bases": [p.value for p in PriceBasis],
            "elasticity_models": [e.value for e in ElasticityModelType],
            "negative_quantity_policies": [p.value for p in NegativeQuantityPolicy],
        },
        unsupported=[
            "FLOATING_RATE_NOTES",
            "INFLATION_LINKED_BONDS",
            "CALLABLE_PUTABLE_EMBEDDED_OPTIONS",
            "AMORTIZING_SINKING_FUND",
            "PERPETUAL_BONDS",
            "BUS_252",
            "ACT_365L",
        ],
    )
