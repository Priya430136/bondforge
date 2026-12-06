"""Market data (calendars, yield curves) and valuation audit replay endpoints."""

from __future__ import annotations

import time
import uuid
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any

from fastapi import APIRouter, Depends, Response
from pydantic import ValidationError

from app.api.dependencies import PaginationParams, get_pagination_params, get_repository
from app.api.v1.endpoints.pricing import resolve_bond_source
from app.api.v1.schemas import (
    CalendarCreateRequest,
    CalendarResponse,
    CurvePointOut,
    ElasticityConfigResponse,
    ElasticityConfigWriteRequest,
    ErrorEnvelopeOut,
    ElasticityRequest,
    DurationConvexityRequest,
    HolidayOut,
    MarketSnapshotCreateRequest,
    MarketSnapshotResponse,
    PaginatedCalendarsResponse,
    PaginatedElasticityConfigsResponse,
    PaginatedMarketSnapshotsResponse,
    PaginatedValuationRunsResponse,
    PaginationMetaOut,
    ReplayValuationResponse,
    SensitivityRequest,
    ValuateRequest,
    ValuationRunSummaryOut,
    YieldSolveRequest,
)
from app.core.exceptions import InvalidTermSheetError
from app.core.hashing import compute_input_hash
from app.domain.price_elasticity import evaluate_demand_response
from app.infrastructure.db.repositories import BondForgeRepository
from app.services.pricing_service import (
    PricingApplicationService,
    bond_spec_from_replay_snapshot,
    curve_spec_from_replay_snapshot,
    snapshot_model_to_curve,
)

router = APIRouter()

# Replay compares serialized financial values using an absolute tolerance of
# 1e-8 (in the output's units) and a relative tolerance of 1e-10.
REPLAY_ABSOLUTE_TOLERANCE = Decimal("1e-8")
REPLAY_RELATIVE_TOLERANCE = Decimal("1e-10")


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


@router.get(
    "/calendars/{calendar_id}",
    response_model=CalendarResponse,
    responses={404: {"model": ErrorEnvelopeOut, "description": "Calendar not found"}},
    tags=["Market Data"],
    summary="Retrieve holiday calendar",
)
async def get_calendar(
    calendar_id: uuid.UUID,
    repo: BondForgeRepository = Depends(get_repository),
) -> CalendarResponse:
    model = await repo.get_calendar(calendar_id)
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


def _elasticity_config_record(payload: ElasticityConfigWriteRequest) -> dict[str, Any]:
    spec = payload.elasticity_spec
    evaluate_demand_response(spec.to_domain(), spec.base_price)
    serialized_spec = spec.model_dump(mode="json")
    parameter_keys = {
        "piecewise_regimes",
        "negative_quantity_policy",
        "is_calibrated_market_data",
        "calibration_note",
    }
    return {
        "name": payload.name,
        "model_type": spec.model_type.value,
        "price_basis": spec.price_basis.value,
        "base_price": spec.base_price,
        "base_quantity": spec.base_quantity,
        "elasticity_coefficient": spec.elasticity_coefficient,
        "parameters_json": {key: serialized_spec[key] for key in parameter_keys},
    }


def _elasticity_config_response(model: Any) -> ElasticityConfigResponse:
    elasticity_spec = {
        "model_type": model.model_type,
        "price_basis": model.price_basis,
        "base_price": format(Decimal(model.base_price), "f"),
        "base_quantity": format(Decimal(model.base_quantity), "f"),
        "elasticity_coefficient": (
            format(Decimal(model.elasticity_coefficient), "f")
            if model.elasticity_coefficient is not None
            else None
        ),
        **model.parameters_json,
    }
    return ElasticityConfigResponse(
        id=model.id,
        name=model.name,
        elasticity_spec=elasticity_spec,
        created_at=model.created_at,
    )


@router.post(
    "/elasticity-configs",
    status_code=201,
    response_model=ElasticityConfigResponse,
    responses={409: {"model": ErrorEnvelopeOut, "description": "Configuration name already exists"}},
    tags=["Analytics"],
    summary="Create an elasticity configuration",
)
async def create_elasticity_config(
    payload: ElasticityConfigWriteRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> ElasticityConfigResponse:
    model = await repo.create_elasticity_config(_elasticity_config_record(payload))
    return _elasticity_config_response(model)


@router.get(
    "/elasticity-configs",
    response_model=PaginatedElasticityConfigsResponse,
    tags=["Analytics"],
    summary="List saved elasticity configurations",
)
async def list_elasticity_configs(
    pagination: PaginationParams = Depends(get_pagination_params),
    repo: BondForgeRepository = Depends(get_repository),
) -> PaginatedElasticityConfigsResponse:
    models, total = await repo.list_elasticity_configs(limit=pagination.limit, offset=pagination.offset)
    items = [_elasticity_config_response(model) for model in models]
    return PaginatedElasticityConfigsResponse(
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
    "/elasticity-configs/{config_id}",
    response_model=ElasticityConfigResponse,
    responses={404: {"model": ErrorEnvelopeOut, "description": "Configuration not found"}},
    tags=["Analytics"],
    summary="Retrieve a saved elasticity configuration",
)
async def get_elasticity_config(
    config_id: uuid.UUID,
    repo: BondForgeRepository = Depends(get_repository),
) -> ElasticityConfigResponse:
    return _elasticity_config_response(await repo.get_elasticity_config(config_id))


@router.put(
    "/elasticity-configs/{config_id}",
    response_model=ElasticityConfigResponse,
    responses={
        404: {"model": ErrorEnvelopeOut, "description": "Configuration not found"},
        409: {"model": ErrorEnvelopeOut, "description": "Configuration name already exists"},
    },
    tags=["Analytics"],
    summary="Update a saved elasticity configuration",
)
async def update_elasticity_config(
    config_id: uuid.UUID,
    payload: ElasticityConfigWriteRequest,
    repo: BondForgeRepository = Depends(get_repository),
) -> ElasticityConfigResponse:
    model = await repo.update_elasticity_config(config_id, _elasticity_config_record(payload))
    return _elasticity_config_response(model)


@router.delete(
    "/elasticity-configs/{config_id}",
    status_code=204,
    responses={
        404: {"model": ErrorEnvelopeOut, "description": "Configuration not found"},
        409: {"model": ErrorEnvelopeOut, "description": "Configuration is referenced by persisted valuation runs"},
    },
    tags=["Analytics"],
    summary="Delete an unreferenced elasticity configuration",
)
async def delete_elasticity_config(
    config_id: uuid.UUID,
    repo: BondForgeRepository = Depends(get_repository),
) -> Response:
    await repo.delete_elasticity_config(config_id)
    return Response(status_code=204)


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
    "/market-snapshots/{snapshot_id}",
    response_model=MarketSnapshotResponse,
    responses={404: {"model": ErrorEnvelopeOut, "description": "Market snapshot not found"}},
    tags=["Market Data"],
    summary="Retrieve yield-curve market snapshot",
)
async def get_market_snapshot(
    snapshot_id: uuid.UUID,
    repo: BondForgeRepository = Depends(get_repository),
) -> MarketSnapshotResponse:
    model = await repo.get_market_snapshot(snapshot_id)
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
                tenor_years=format(Decimal(point.tenor_years), "f"),
                rate=format(Decimal(point.rate), "f"),
            )
            for point in sorted(model.points, key=lambda item: item.tenor_years)
        ],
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


def _serialize_replay_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(key): _serialize_replay_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize_replay_value(item) for item in value]
    return value


def _diff_replay_payload(
    original: dict[str, Any],
    replayed: dict[str, Any],
) -> dict[str, dict[str, str | None]]:
    ignored = {"run_id", "input_hash", "engine_version", "compute_time_ms"}
    diffs: dict[str, dict[str, str | None]] = {}
    missing = object()

    def numeric_value(value: Any) -> Decimal | None:
        if isinstance(value, bool) or value is None:
            return None
        if not isinstance(value, (str, int, float, Decimal)):
            return None
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            return None
        return number if number.is_finite() else None

    def value_string(value: Any) -> str | None:
        if value is missing:
            return "<missing>"
        return None if value is None else str(value)

    def compare(path: str, left: Any, right: Any) -> None:
        if left is missing or right is missing:
            diffs[path or "value"] = {
                "original": value_string(left),
                "replayed": value_string(right),
            }
            return
        left = _serialize_replay_value(left)
        right = _serialize_replay_value(right)
        if isinstance(left, dict) and isinstance(right, dict):
            for key in sorted(set(left) | set(right)):
                if key in ignored:
                    continue
                compare(
                    f"{path}.{key}" if path else key,
                    left.get(key, missing),
                    right.get(key, missing),
                )
            return
        if isinstance(left, list) and isinstance(right, list):
            for index, (left_item, right_item) in enumerate(zip(left, right, strict=False)):
                compare(f"{path}[{index}]" if path else f"[{index}]", left_item, right_item)
            if len(left) != len(right):
                diffs[f"{path}.length" if path else "length"] = {
                    "original": str(len(left)),
                    "replayed": str(len(right)),
                }
            return
        left_number = numeric_value(left)
        right_number = numeric_value(right)
        if left_number is not None and right_number is not None:
            absolute_error = abs(left_number - right_number)
            tolerance = max(
                REPLAY_ABSOLUTE_TOLERANCE,
                REPLAY_RELATIVE_TOLERANCE * max(abs(left_number), abs(right_number)),
            )
            if absolute_error <= tolerance:
                return
            diffs[path or "value"] = {
                "original": str(left),
                "replayed": str(right),
                "absolute_error": format(absolute_error, "f"),
                "tolerance": format(tolerance, "f"),
            }
            return
        if left != right:
            diffs[path or "value"] = {
                "original": None if left is None else str(left),
                "replayed": None if right is None else str(right),
            }

    compare("", original, replayed)
    return diffs


@router.post(
    "/valuations/{run_id}/replay",
    response_model=ReplayValuationResponse,
    responses={
        404: {"model": ErrorEnvelopeOut, "description": "Valuation run or referenced data not found"},
        422: {"model": ErrorEnvelopeOut, "description": "Audit data is invalid or unsupported"},
    },
    tags=["Audit"],
    summary="Deterministically replay a persisted calculation",
    description=(
        "Recalculates the stored request through the original pricing service and compares every "
        "result field. Numeric values use an absolute tolerance of 1e-8 and a relative tolerance "
        "of 1e-10; malformed or integrity-check-failing audit data returns 422."
    ),
)
async def replay_valuation(
    run_id: uuid.UUID,
    repo: BondForgeRepository = Depends(get_repository),
) -> ReplayValuationResponse:
    run = await repo.get_valuation_run(run_id)
    t0 = time.perf_counter()

    if not isinstance(run.input_payload, dict) or not isinstance(run.output_payload, dict):
        raise InvalidTermSheetError(
            "The audit run is missing a valid input or output payload.",
            details={"run_id": str(run.id)},
        )
    stored_input_payload = run.input_payload
    replay_context = stored_input_payload.get("_replay_context")
    replay_context_hash = stored_input_payload.get("_replay_context_hash")
    request_payload = {
        key: value
        for key, value in stored_input_payload.items()
        if key not in {"_replay_context", "_replay_context_hash"}
    }
    integrity_payload = {
        key: value for key, value in stored_input_payload.items() if key != "_replay_context_hash"
    }
    try:
        stored_input_hash = compute_input_hash(integrity_payload)
    except (TypeError, ValueError) as exc:
        raise InvalidTermSheetError(
            "The audit run input payload cannot be verified.",
            details={"run_id": str(run.id)},
        ) from exc
    if not run.input_hash or stored_input_hash != run.input_hash:
        raise InvalidTermSheetError(
            "The audit run input payload does not match its stored integrity hash.",
            details={"run_id": str(run.id)},
        )
    if replay_context is not None:
        try:
            context_hash = compute_input_hash(replay_context)
        except (TypeError, ValueError) as exc:
            raise InvalidTermSheetError(
                "The audit run replay snapshot cannot be verified.",
                details={"run_id": str(run.id)},
            ) from exc
        if not replay_context_hash or context_hash != replay_context_hash:
            raise InvalidTermSheetError(
                "The audit run replay snapshot does not match its integrity hash.",
                details={"run_id": str(run.id)},
            )

    request_models = {
        "VALUATE": ValuateRequest,
        "YIELD_SOLVE": YieldSolveRequest,
        "DURATION_CONVEXITY": DurationConvexityRequest,
        "SENSITIVITY": SensitivityRequest,
        "ELASTICITY": ElasticityRequest,
    }
    request_model = request_models.get(run.run_type)
    if request_model is None:
        raise InvalidTermSheetError(
            f"Unsupported valuation run type for replay: {run.run_type}",
            details={"run_id": str(run.id), "run_type": run.run_type},
        )
    try:
        req = request_model.model_validate(request_payload)
    except ValidationError as exc:
        raise InvalidTermSheetError(
            "The audit run input payload is invalid and cannot be replayed.",
            details={"run_id": str(run.id)},
        ) from exc

    if replay_context is not None:
        try:
            if not isinstance(replay_context, dict) or not isinstance(replay_context.get("bond"), dict):
                raise ValueError("Missing replay bond snapshot.")
            bond = bond_spec_from_replay_snapshot(replay_context["bond"])
            curve = curve_spec_from_replay_snapshot(replay_context.get("curve"))
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            raise InvalidTermSheetError(
                "The audit run contains an invalid replay snapshot.",
                details={"run_id": str(run.id)},
            ) from exc
        bond_id = req.bond_id
    else:
        # Backward compatibility for audit rows written before resolved snapshots were stored.
        bond, bond_id = await resolve_bond_source(repo, req.bond, req.bond_id)
        curve = None
        if req.market_snapshot_id is not None:
            curve = snapshot_model_to_curve(await repo.get_market_snapshot(req.market_snapshot_id))
        elif getattr(req, "inline_curve", None) is not None:
            curve = req.inline_curve.to_domain()

    service = PricingApplicationService(repo)
    common = {
        "bond": bond,
        "settlement_date": req.settlement_date,
        "allow_negative_yields": req.allow_negative_yields,
        "rounding_config": req.rounding_config.to_domain(),
        "persist": False,
        "raw_input_payload": request_payload,
        "bond_id": bond_id,
    }
    if run.run_type == "VALUATE":
        replayed_payload = await service.execute_valuation(
            **common,
            flat_yield=req.flat_yield,
            curve=curve,
            spread_bps=req.spread_bps,
            bump_bps=req.bump_bps,
            include_schedule=req.include_schedule,
            market_snapshot_id=req.market_snapshot_id,
        )
    elif run.run_type == "YIELD_SOLVE":
        replayed_payload = await service.execute_yield_solve(
            **common,
            target_price=req.target_price,
            price_basis=req.price_basis,
            tolerance=req.tolerance,
            max_iterations=req.max_iterations,
            bump_bps=req.bump_bps,
        )
    elif run.run_type == "DURATION_CONVEXITY":
        replayed_payload = await service.execute_duration_convexity(
            **common,
            flat_yield=req.flat_yield,
            curve=curve,
            spread_bps=req.spread_bps,
            bump_bps=req.bump_bps,
            market_snapshot_id=req.market_snapshot_id,
        )
    elif run.run_type == "SENSITIVITY":
        replayed_payload = await service.execute_sensitivity(
            **common,
            base_yield=req.base_yield,
            shock_bps_list=req.shock_bps,
        )
    else:
        replayed_payload = await service.execute_elasticity(
            **common,
            base_yield=req.base_yield,
            elasticity_spec=req.elasticity_spec.to_domain(),
            shock_bps_list=req.shock_bps,
        )

    diffs = _diff_replay_payload(run.output_payload, replayed_payload)
    return ReplayValuationResponse(
        run_id=str(run.id),
        run_type=run.run_type,
        matches_original=len(diffs) == 0,
        field_diffs=diffs,
        replay_compute_time_ms=f"{(time.perf_counter() - t0) * 1000:.3f}",
    )
