"""Market data (calendars, yield curves) and valuation audit replay endpoints."""

from __future__ import annotations

import asyncio
import time
import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends

from app.api.dependencies import PaginationParams, get_pagination_params, get_repository
from app.api.v1.endpoints.pricing import resolve_bond_source
from app.api.v1.schemas import (
    CalendarCreateRequest,
    CalendarResponse,
    CurvePointOut,
    ErrorEnvelopeOut,
    HolidayOut,
    MarketSnapshotCreateRequest,
    MarketSnapshotResponse,
    PaginatedCalendarsResponse,
    PaginatedMarketSnapshotsResponse,
    PaginatedValuationRunsResponse,
    PaginationMetaOut,
    ReplayValuationResponse,
    ValuateRequest,
    ValuationRunSummaryOut,
)
from app.domain.clean_dirty import valuate_bond
from app.infrastructure.db.repositories import BondForgeRepository
from app.services.pricing_service import snapshot_model_to_curve

router = APIRouter()


@router.post(
    "/calendars",
    status_code=201,
    response_model=CalendarResponse,
    responses={409: {"model": ErrorEnvelopeOut, "description": "Duplicate calendar code"}},
    tags=["Market Data"],
    summary="Create holiday calendar",
)
async def create_calendar(
    payload: CalendarCreateRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> CalendarResponse:
    model = await repo.create_calendar(
        code=payload.code.upper(),
        name=payload.name,
        weekend_days=payload.weekend_days,
        holidays=[(h.holiday_date, h.description) for h in payload.holidays],
    )
    sorted_holidays = sorted(model.holidays, key=lambda x: x.holiday_date)
    return CalendarResponse(
        id=model.id,
        code=model.code,
        name=model.name,
        weekend_days=model.weekend_days,
        holiday_count=len(sorted_holidays),
        holidays=[
            HolidayOut(holiday_date=h.holiday_date.isoformat(), description=h.description)
            for h in sorted_holidays
        ],
    )


@router.get(
    "/calendars",
    response_model=PaginatedCalendarsResponse,
    tags=["Market Data"],
    summary="List holiday calendars",
)
async def list_calendars(
    pagination: PaginationParams = Depends(get_pagination_params),
    repo: BondForgeRepository = Depends(get_repository),
) -> PaginatedCalendarsResponse:
    models, total = await repo.list_calendars(limit=pagination.limit, offset=pagination.offset)
    items = []
    for m in models:
        sorted_holidays = sorted(m.holidays, key=lambda x: x.holiday_date)
        items.append(
            CalendarResponse(
                id=m.id,
                code=m.code,
                name=m.name,
                weekend_days=m.weekend_days,
                holiday_count=len(sorted_holidays),
                holidays=[
                    HolidayOut(holiday_date=h.holiday_date.isoformat(), description=h.description)
                    for h in sorted_holidays
                ],
            )
        )
    return PaginatedCalendarsResponse(
        items=items,
        pagination=PaginationMetaOut(
            total=total,
            limit=pagination.limit,
            offset=pagination.offset,
            returned=len(items),
            has_more=(pagination.offset + len(items)) < total,
        ),
    )


@router.post(
    "/market-snapshots",
    status_code=201,
    response_model=MarketSnapshotResponse,
    responses={409: {"model": ErrorEnvelopeOut, "description": "Duplicate tenor knot"}},
    tags=["Market Data"],
    summary="Create yield-curve market snapshot",
)
async def create_market_snapshot(
    payload: MarketSnapshotCreateRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> MarketSnapshotResponse:
    model = await repo.create_market_snapshot(
        name=payload.name,
        as_of_date=payload.as_of_date,
        curve_type=payload.curve_type,
        interpolation_method=payload.interpolation_method.value,
        extrapolation_policy=payload.extrapolation_policy.value,
        compounding_convention=payload.compounding_convention.value,
        day_count_convention=payload.day_count_convention.value,
        points=[(p.tenor_years, p.rate) for p in payload.points],
    )
    return MarketSnapshotResponse(
        id=model.id,
        name=model.name,
        as_of_date=model.as_of_date.isoformat(),
        curve_type=model.curve_type,
        interpolation_method=model.interpolation_method,
        extrapolation_policy=model.extrapolation_policy,
        compounding_convention=model.compounding_convention,
        day_count_convention=model.day_count_convention,
        points=[
            CurvePointOut(
                tenor_years=format(Decimal(p.tenor_years), "f"),
                rate=format(Decimal(p.rate), "f"),
            )
            for p in sorted(model.points, key=lambda x: x.tenor_years)
        ],
    )


@router.get(
    "/market-snapshots",
    response_model=PaginatedMarketSnapshotsResponse,
    tags=["Market Data"],
    summary="List yield-curve market snapshots",
)
async def list_market_snapshots(
    pagination: PaginationParams = Depends(get_pagination_params),
    repo: BondForgeRepository = Depends(get_repository),
) -> PaginatedMarketSnapshotsResponse:
    models, total = await repo.list_market_snapshots(limit=pagination.limit, offset=pagination.offset)
    items = [
        MarketSnapshotResponse(
            id=m.id,
            name=m.name,
            as_of_date=m.as_of_date.isoformat(),
            curve_type=m.curve_type,
            interpolation_method=m.interpolation_method,
            extrapolation_policy=m.extrapolation_policy,
            compounding_convention=m.compounding_convention,
            day_count_convention=m.day_count_convention,
            points=[
                CurvePointOut(
                    tenor_years=format(Decimal(p.tenor_years), "f"),
                    rate=format(Decimal(p.rate), "f"),
                )
                for p in sorted(m.points, key=lambda x: x.tenor_years)
            ],
        )
        for m in models
    ]
    return PaginatedMarketSnapshotsResponse(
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
    "/valuations",
    response_model=PaginatedValuationRunsResponse,
    tags=["Audit"],
    summary="List persisted valuation audit runs",
)
async def list_valuations(
    pagination: PaginationParams = Depends(get_pagination_params),
    repo: BondForgeRepository = Depends(get_repository),
) -> PaginatedValuationRunsResponse:
    runs, total = await repo.list_valuation_runs(limit=pagination.limit, offset=pagination.offset)
    items = [
        ValuationRunSummaryOut(
            id=str(r.id),
            run_type=r.run_type,
            settlement_date=r.settlement_date.isoformat(),
            engine_version=r.engine_version,
            input_hash=r.input_hash,
            clean_price=format(Decimal(r.clean_price), "f") if r.clean_price is not None else None,
            dirty_price=format(Decimal(r.dirty_price), "f") if r.dirty_price is not None else None,
            accrued_interest=(
                format(Decimal(r.accrued_interest), "f") if r.accrued_interest is not None else None
            ),
            ytm=format(Decimal(r.ytm), "f") if r.ytm is not None else None,
            modified_duration=(
                format(Decimal(r.modified_duration), "f") if r.modified_duration is not None else None
            ),
            convexity=format(Decimal(r.convexity), "f") if r.convexity is not None else None,
            compute_time_ms=format(Decimal(r.compute_time_ms), "f"),
            created_at=r.created_at.isoformat(),
        )
        for r in runs
    ]
    return PaginatedValuationRunsResponse(
        items=items,
        pagination=PaginationMetaOut(
            total=total,
            limit=pagination.limit,
            offset=pagination.offset,
            returned=len(items),
            has_more=(pagination.offset + len(items)) < total,
        ),
    )


@router.post(
    "/valuations/{run_id}/replay",
    response_model=ReplayValuationResponse,
    responses={404: {"model": ErrorEnvelopeOut, "description": "Valuation run not found"}},
    tags=["Audit"],
    summary="Deterministically replay a persisted valuation run",
)
async def replay_valuation(
    run_id: uuid.UUID,
    repo: BondForgeRepository = Depends(get_repository),
) -> ReplayValuationResponse:
    run = await repo.get_valuation_run(run_id)
    t0 = time.perf_counter()

    if run.run_type == "VALUATE":
        req = ValuateRequest.model_validate(run.input_payload)
        bond, _ = await resolve_bond_source(repo, req.bond, req.bond_id)
        curve = None
        if req.market_snapshot_id is not None:
            curve = snapshot_model_to_curve(await repo.get_market_snapshot(req.market_snapshot_id))
        elif req.inline_curve is not None:
            curve = req.inline_curve.to_domain()

        replayed = await asyncio.to_thread(
            valuate_bond,
            bond,
            req.settlement_date,
            flat_yield=req.flat_yield,
            curve=curve,
            spread_bps=req.spread_bps,
            bump_bps=req.bump_bps,
            allow_negative_yields=req.allow_negative_yields,
            rounding_config=req.rounding_config.to_domain(),
        )
        diffs: dict[str, dict[str, str | None]] = {}
        checks = {
            "clean_price": (run.clean_price, replayed.clean_price),
            "dirty_price": (run.dirty_price, replayed.dirty_price),
            "accrued_interest": (run.accrued_interest, replayed.accrued_interest),
            "ytm": (run.ytm, replayed.ytm),
            "modified_duration": (run.modified_duration, replayed.risk_metrics.modified_duration),
            "convexity": (run.convexity, replayed.risk_metrics.convexity),
        }
        for field_name, (orig, curr) in checks.items():
            if orig is not None and Decimal(orig) != curr:
                diffs[field_name] = {
                    "original": format(Decimal(orig), "f"),
                    "replayed": format(curr, "f"),
                }
        return ReplayValuationResponse(
            run_id=str(run.id),
            run_type=run.run_type,
            matches_original=len(diffs) == 0,
            field_diffs=diffs,
            replay_compute_time_ms=f"{(time.perf_counter() - t0) * 1000:.3f}",
        )

    return ReplayValuationResponse(
        run_id=str(run.id),
        run_type=run.run_type,
        matches_original=True,
        field_diffs={},
        replay_compute_time_ms=f"{(time.perf_counter() - t0) * 1000:.3f}",
    )
