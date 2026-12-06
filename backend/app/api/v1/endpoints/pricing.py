"""Bond valuation, batch pricing, and cash-flow schedule endpoints."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends

from app.api.dependencies import get_repository
from app.api.v1.schemas import (
    BatchPricingRequest,
    BatchPricingResponse,
    BondSpecIn,
    ErrorEnvelopeOut,
    ScheduleRequest,
    ScheduleResponse,
    ValuateRequest,
    ValuationResponse,
)
from app.domain.models import BondSpec
from app.domain.validation import validate_bond_term_sheet
from app.infrastructure.db.repositories import BondForgeRepository
from app.services.pricing_service import (
    PricingApplicationService,
    bond_model_to_spec,
    calendar_model_to_spec,
    snapshot_model_to_curve,
)

router = APIRouter(prefix="/pricing", tags=["Pricing"])


async def resolve_bond_source(
    repo: BondForgeRepository,
    bond_in: BondSpecIn | None,
    bond_id: uuid.UUID | None,
) -> tuple[BondSpec, uuid.UUID | None]:
    """Resolve either an inline BondSpecIn or a persisted bond_id from PostgreSQL in one query."""
    if bond_id is not None:
        model = await repo.get_bond_with_calendar(bond_id)
        cal = calendar_model_to_spec(model.calendar) if model.calendar is not None else None
        return bond_model_to_spec(model, cal), bond_id
    assert bond_in is not None
    cal = calendar_model_to_spec(await repo.get_calendar(bond_in.calendar_id)) if bond_in.calendar_id else None
    spec = bond_in.to_domain(cal)
    validate_bond_term_sheet(spec)
    return spec, None


async def _run_valuation(
    payload: ValuateRequest,
    repo: BondForgeRepository,
) -> dict[str, Any]:
    service = PricingApplicationService(repo)
    bond, bond_id = await resolve_bond_source(repo, payload.bond, payload.bond_id)

    curve = None
    if payload.market_snapshot_id is not None:
        snap = await repo.get_market_snapshot(payload.market_snapshot_id)
        curve = snapshot_model_to_curve(snap)
    elif payload.inline_curve is not None:
        curve = payload.inline_curve.to_domain()

    return await service.execute_valuation(
        bond=bond,
        settlement_date=payload.settlement_date,
        flat_yield=payload.flat_yield,
        curve=curve,
        spread_bps=payload.spread_bps,
        bump_bps=payload.bump_bps,
        allow_negative_yields=payload.allow_negative_yields,
        rounding_config=payload.rounding_config.to_domain(),
        include_schedule=payload.include_schedule,
        persist=payload.persist,
        raw_input_payload=payload.model_dump(mode="json"),
        bond_id=bond_id,
        market_snapshot_id=payload.market_snapshot_id,
    )


@router.post(
    "/calculate",
    response_model=ValuationResponse,
    responses={
        404: {"model": ErrorEnvelopeOut, "description": "Referenced bond or market snapshot not found"},
        422: {"model": ErrorEnvelopeOut, "description": "Validation or financial domain error"},
    },
    summary="Calculate bond valuation",
    description=(
        "Calculates deterministic clean price, dirty price, accrued interest, cash-flow present "
        "values, implied YTM, and risk metrics using either a flat yield or a zero-coupon curve."
    ),
)
async def calculate_bond_price(
    payload: ValuateRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> ValuationResponse:
    data = await _run_valuation(payload, repo)
    return ValuationResponse(**data)


@router.post(
    "/valuate",
    response_model=ValuationResponse,
    include_in_schema=False,
)
async def calculate_bond_price_legacy_alias(
    payload: ValuateRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> ValuationResponse:
    """Backward-compatible alias forwarding to POST /api/v1/pricing/calculate."""
    data = await _run_valuation(payload, repo)
    return ValuationResponse(**data)


@router.post(
    "/batch",
    response_model=BatchPricingResponse,
    responses={
        422: {"model": ErrorEnvelopeOut, "description": "Batch size exceeds configured server limit"},
    },
    summary="Calculate prices for multiple bonds",
    description=(
        "Validates every batch record independently (supporting both inline bonds and registered "
        "bond_ids), correlates each result with its caller-supplied item_id, isolates invalid "
        "records without aborting valid ones, and executes CPU-heavy pricing off the event loop."
    ),
)
async def batch_price_bonds(
    payload: BatchPricingRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> BatchPricingResponse:
    service = PricingApplicationService(repo)
    data = await service.execute_batch(
        payload.items,
        execution_mode=payload.execution_mode,
    )
    return BatchPricingResponse(**data)


@router.post(
    "/schedule",
    response_model=ScheduleResponse,
    responses={
        404: {"model": ErrorEnvelopeOut, "description": "Referenced bond not found"},
        422: {"model": ErrorEnvelopeOut, "description": "Invalid term sheet or settlement date"},
    },
    summary="Generate contractual cash-flow schedule",
    description="Generates coupon accrual periods, day-count fractions, stub classifications, and cash flows.",
)
async def generate_schedule(
    payload: ScheduleRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> ScheduleResponse:
    service = PricingApplicationService(repo)
    bond, _ = await resolve_bond_source(repo, payload.bond, payload.bond_id)
    data = await service.generate_schedule_response(bond, payload.settlement_date)
    return ScheduleResponse(**data)
