"""Bond instrument registration and retrieval endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response

from app.api.dependencies import PaginationParams, get_pagination_params, get_repository
from app.api.v1.schemas import (
    BondResponse,
    BondSpecIn,
    ErrorEnvelopeOut,
    PaginatedBondsResponse,
    PaginationMetaOut,
)
from app.domain.models import DayCountConvention
from app.domain.validation import validate_bond_term_sheet
from app.infrastructure.db.repositories import BondForgeRepository
from app.services.pricing_service import bond_model_to_dict, calendar_model_to_spec

router = APIRouter(prefix="/bonds", tags=["Bonds"])


def _bond_record(payload: BondSpecIn) -> dict:
    spec = payload.to_domain()
    return {
        "name": spec.name,
        "isin": spec.isin,
        "currency": spec.currency,
        "face_value": spec.face_value,
        "redemption_value": spec.redemption_value,
        "coupon_rate": spec.coupon_rate,
        "coupon_frequency": int(spec.coupon_frequency),
        "issue_date": spec.issue_date,
        "dated_date": spec.dated_date,
        "first_coupon_date": spec.first_coupon_date,
        "last_coupon_date": spec.last_coupon_date,
        "maturity_date": spec.maturity_date,
        "day_count_convention": spec.day_count_convention.value,
        "compounding_convention": spec.compounding_convention.value,
        "business_day_convention": spec.business_day_convention.value,
        "schedule_direction": spec.schedule_direction.value,
        "adjusted_accrual": spec.adjusted_accrual,
        "end_of_month": spec.end_of_month,
        "ex_dividend_days": spec.ex_dividend_days,
        "calendar_id": payload.calendar_id,
    }


@router.post(
    "",
    status_code=201,
    response_model=BondResponse,
    responses={
        404: {"model": ErrorEnvelopeOut, "description": "Referenced holiday calendar not found"},
        409: {"model": ErrorEnvelopeOut, "description": "Duplicate ISIN"},
        422: {"model": ErrorEnvelopeOut, "description": "Invalid bond term sheet"},
    },
    summary="Register a new bond",
    description=(
        "Validates a fixed-rate or zero-coupon bond term sheet against all domain rules and "
        "persists it in PostgreSQL inside a database transaction."
    ),
)
async def register_bond(
    payload: BondSpecIn,
    repo: BondForgeRepository = Depends(get_repository),
) -> BondResponse:
    calendar = (
        calendar_model_to_spec(await repo.get_calendar(payload.calendar_id))
        if payload.calendar_id is not None
        else None
    )
    spec = payload.to_domain(calendar)
    validate_bond_term_sheet(spec)

    model = await repo.create_bond(_bond_record(payload))
    return BondResponse(**bond_model_to_dict(model))


@router.get(
    "",
    response_model=PaginatedBondsResponse,
    responses={
        422: {"model": ErrorEnvelopeOut, "description": "Invalid pagination or filter parameters"},
    },
    summary="Retrieve registered bonds",
    description=(
        "Returns a paginated list of registered bond instruments with configurable limit/offset "
        "bounds and optional currency, ISIN, or day-count convention filters."
    ),
)
async def list_bonds(
    pagination: PaginationParams = Depends(get_pagination_params),
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    isin: str | None = Query(default=None, min_length=12, max_length=12),
    day_count_convention: DayCountConvention | None = Query(default=None),
    repo: BondForgeRepository = Depends(get_repository),
) -> PaginatedBondsResponse:
    models, total = await repo.list_bonds(
        limit=pagination.limit,
        offset=pagination.offset,
        currency=currency,
        isin=isin,
        day_count_convention=day_count_convention.value if day_count_convention else None,
    )
    items = [BondResponse(**bond_model_to_dict(m)) for m in models]
    return PaginatedBondsResponse(
        items=items,
        pagination=PaginationMetaOut(
            total=total,
            limit=pagination.limit,
            offset=pagination.offset,
            returned=len(items),
            has_more=(pagination.offset + len(items)) < total,
        ),
    )


@router.get(
    "/{bond_id}",
    response_model=BondResponse,
    responses={
        404: {"model": ErrorEnvelopeOut, "description": "Bond instrument not found"},
    },
    summary="Retrieve bond details",
    description="Fetches the full contractual term sheet of a registered bond by UUID.",
)
async def get_bond_details(
    bond_id: uuid.UUID,
    repo: BondForgeRepository = Depends(get_repository),
) -> BondResponse:
    model = await repo.get_bond(bond_id)
    return BondResponse(**bond_model_to_dict(model))


@router.put(
    "/{bond_id}",
    response_model=BondResponse,
    responses={
        404: {"model": ErrorEnvelopeOut, "description": "Bond or referenced calendar not found"},
        409: {"model": ErrorEnvelopeOut, "description": "Updated bond conflicts with an existing record"},
        422: {"model": ErrorEnvelopeOut, "description": "Invalid bond term sheet"},
    },
    summary="Update a registered bond",
)
async def update_bond(
    bond_id: uuid.UUID,
    payload: BondSpecIn,
    repo: BondForgeRepository = Depends(get_repository),
) -> BondResponse:
    calendar = (
        calendar_model_to_spec(await repo.get_calendar(payload.calendar_id))
        if payload.calendar_id is not None
        else None
    )
    spec = payload.to_domain(calendar)
    validate_bond_term_sheet(spec)
    model = await repo.update_bond(bond_id, _bond_record(payload))
    return BondResponse(**bond_model_to_dict(model))


@router.delete(
    "/{bond_id}",
    status_code=204,
    responses={
        404: {"model": ErrorEnvelopeOut, "description": "Bond instrument not found"},
        409: {"model": ErrorEnvelopeOut, "description": "Bond is referenced by persisted valuation runs"},
    },
    summary="Delete an unreferenced registered bond",
)
async def delete_bond(
    bond_id: uuid.UUID,
    repo: BondForgeRepository = Depends(get_repository),
) -> Response:
    await repo.delete_bond(bond_id)
    return Response(status_code=204)
