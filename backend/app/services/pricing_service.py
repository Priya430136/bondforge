"""Application service orchestrating non-blocking financial computations and DB persistence."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from app.api.v1.schemas import BatchItemIn
from app.core.config import get_settings
from app.core.exceptions import BatchLimitExceededError, BondForgeError
from app.core.hashing import compute_input_hash
from app.domain.cashflows import generate_cashflows
from app.domain.clean_dirty import valuate_bond
from app.domain.convexity import calculate_convexity
from app.domain.duration import calculate_duration
from app.domain.engine.vectorized import price_batch_vectorized
from app.domain.models import (
    BondSpec,
    BusinessDayConvention,
    CompoundingConvention,
    CouponFrequency,
    DayCountConvention,
    ElasticitySpec,
    ExtrapolationPolicy,
    HolidayCalendarSpec,
    InterpolationMethod,
    PriceBasis,
    RoundingConfig,
    ScheduleDirection,
    YieldCurvePoint,
    YieldCurveSpec,
)
from app.domain.price_elasticity import compute_elasticity_analysis
from app.domain.sensitivity import compute_rate_sensitivity
from app.domain.validation import validate_bond_term_sheet, validate_settlement_date, validate_yield_domain
from app.domain.yield_to_maturity import solve_ytm
from app.infrastructure.db.models import BondModel, HolidayCalendarModel, MarketSnapshotModel
from app.infrastructure.db.repositories import BondForgeRepository

logger = logging.getLogger(__name__)


def _serialize_decimals(obj: Any) -> Any:
    """Recursively convert Decimal and date/Enum values to deterministic JSON primitives."""
    if isinstance(obj, Decimal):
        return format(obj, "f")
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _serialize_decimals(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_serialize_decimals(v) for v in obj]
    return obj


def calendar_model_to_spec(model: HolidayCalendarModel) -> HolidayCalendarSpec:
    return HolidayCalendarSpec(
        code=model.code,
        weekend_days=frozenset(model.weekend_days or [5, 6]),
        holidays=frozenset(h.holiday_date for h in model.holidays),
    )


def bond_model_to_spec(model: BondModel, calendar: HolidayCalendarSpec | None = None) -> BondSpec:
    return BondSpec(
        face_value=Decimal(model.face_value),
        redemption_value=Decimal(model.redemption_value),
        coupon_rate=Decimal(model.coupon_rate),
        coupon_frequency=CouponFrequency(model.coupon_frequency),
        issue_date=model.issue_date,
        dated_date=model.dated_date,
        maturity_date=model.maturity_date,
        day_count_convention=DayCountConvention(model.day_count_convention),
        compounding_convention=CompoundingConvention(model.compounding_convention),
        business_day_convention=BusinessDayConvention(model.business_day_convention),
        schedule_direction=ScheduleDirection(model.schedule_direction),
        adjusted_accrual=model.adjusted_accrual,
        end_of_month=model.end_of_month,
        first_coupon_date=model.first_coupon_date,
        last_coupon_date=model.last_coupon_date,
        ex_dividend_days=model.ex_dividend_days,
        currency=model.currency,
        isin=model.isin,
        name=model.name,
        calendar=calendar,
    )


def bond_model_to_dict(model: BondModel) -> dict[str, Any]:
    """Serialize a persisted BondModel into the API BondResponse shape."""
    return {
        "id": model.id,
        "name": model.name,
        "isin": model.isin,
        "currency": model.currency,
        "face_value": format(Decimal(model.face_value), "f"),
        "redemption_value": format(Decimal(model.redemption_value), "f"),
        "coupon_rate": format(Decimal(model.coupon_rate), "f"),
        "coupon_frequency": model.coupon_frequency,
        "issue_date": model.issue_date,
        "dated_date": model.dated_date,
        "first_coupon_date": model.first_coupon_date,
        "last_coupon_date": model.last_coupon_date,
        "maturity_date": model.maturity_date,
        "day_count_convention": model.day_count_convention,
        "compounding_convention": model.compounding_convention,
        "business_day_convention": model.business_day_convention,
        "schedule_direction": model.schedule_direction,
        "adjusted_accrual": model.adjusted_accrual,
        "end_of_month": model.end_of_month,
        "ex_dividend_days": model.ex_dividend_days,
        "calendar_id": model.calendar_id,
        "created_at": model.created_at,
        "updated_at": model.updated_at,
    }


def snapshot_model_to_curve(model: MarketSnapshotModel) -> YieldCurveSpec:
    return YieldCurveSpec(
        as_of_date=model.as_of_date,
        points=tuple(
            YieldCurvePoint(tenor_years=Decimal(p.tenor_years), rate=Decimal(p.rate))
            for p in sorted(model.points, key=lambda x: x.tenor_years)
        ),
        interpolation_method=InterpolationMethod(model.interpolation_method),
        extrapolation_policy=ExtrapolationPolicy(model.extrapolation_policy),
        compounding_convention=CompoundingConvention(model.compounding_convention),
        day_count_convention=DayCountConvention(model.day_count_convention),
    )


def _extract_item_id(raw: Any, index: int) -> str:
    if isinstance(raw, dict):
        candidate = raw.get("item_id")
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()[:128]
    return f"item-{index}"


def _format_pydantic_errors(exc: ValidationError) -> list[dict[str, str]]:
    return [
        {
            "loc": ".".join(str(x) for x in err.get("loc", [])),
            "msg": str(err.get("msg", "Invalid value")),
            "type": str(err.get("type", "value_error")),
        }
        for err in exc.errors()
    ]


class PricingApplicationService:
    """Async application facade executing deterministic financial logic off the event loop."""

    def __init__(self, repo: BondForgeRepository) -> None:
        self.repo = repo
        self.settings = get_settings()

    async def execute_valuation(
        self,
        *,
        bond: BondSpec,
        settlement_date: date,
        flat_yield: Decimal | None,
        curve: YieldCurveSpec | None,
        spread_bps: Decimal,
        bump_bps: Decimal,
        allow_negative_yields: bool,
        rounding_config: RoundingConfig,
        include_schedule: bool,
        persist: bool,
        raw_input_payload: dict[str, Any],
        bond_id: uuid.UUID | None = None,
        market_snapshot_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        result = await asyncio.to_thread(
            valuate_bond,
            bond,
            settlement_date,
            flat_yield=flat_yield,
            curve=curve,
            spread_bps=spread_bps,
            bump_bps=bump_bps,
            allow_negative_yields=allow_negative_yields,
            rounding_config=rounding_config,
            include_cashflows=include_schedule or persist,
        )
        elapsed_ms = Decimal(f"{(time.perf_counter() - t0) * 1000:.3f}")
        input_hash = compute_input_hash(raw_input_payload)

        serialized_output = _serialize_decimals(asdict(result))
        if not include_schedule:
            serialized_output["cashflows"] = []

        run_id: str | None = None
        if persist:
            cf_rows = [
                {
                    "sequence_no": cf.sequence_no,
                    "accrual_start_date": cf.accrual_start_date,
                    "accrual_end_date": cf.accrual_end_date,
                    "payment_date": cf.payment_date,
                    "day_count_fraction": cf.day_count_fraction,
                    "coupon_amount": cf.coupon_amount,
                    "principal_amount": cf.principal_amount,
                    "total_cashflow": cf.total_cashflow,
                    "discount_factor": cf.discount_factor,
                    "present_value": cf.present_value,
                }
                for cf in result.cashflows
            ]
            saved = await self.repo.save_valuation_run(
                {
                    "run_type": "VALUATE",
                    "bond_id": bond_id,
                    "market_snapshot_id": market_snapshot_id,
                    "settlement_date": settlement_date,
                    "engine_version": self.settings.engine_version,
                    "input_hash": input_hash,
                    "input_payload": _serialize_decimals(raw_input_payload),
                    "clean_price": result.clean_price,
                    "dirty_price": result.dirty_price,
                    "accrued_interest": result.accrued_interest,
                    "ytm": result.ytm,
                    "macaulay_duration": result.risk_metrics.macaulay_duration,
                    "modified_duration": result.risk_metrics.modified_duration,
                    "convexity": result.risk_metrics.convexity,
                    "dv01": result.risk_metrics.dv01,
                    "output_payload": serialized_output,
                    "compute_time_ms": elapsed_ms,
                },
                cashflows=cf_rows,
            )
            run_id = str(saved.id)

        serialized_output["run_id"] = run_id
        serialized_output["input_hash"] = input_hash
        serialized_output["engine_version"] = self.settings.engine_version
        serialized_output["compute_time_ms"] = format(elapsed_ms, "f")
        return serialized_output

    async def execute_yield_solve(
        self,
        *,
        bond: BondSpec,
        settlement_date: date,
        target_price: Decimal,
        price_basis: PriceBasis,
        tolerance: Decimal,
        max_iterations: int,
        allow_negative_yields: bool,
        bump_bps: Decimal,
        rounding_config: RoundingConfig,
        persist: bool,
        raw_input_payload: dict[str, Any],
        bond_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        result = await asyncio.to_thread(
            solve_ytm,
            bond,
            settlement_date,
            target_price,
            price_basis=price_basis,
            tolerance=tolerance,
            max_iterations=max_iterations,
            allow_negative_yields=allow_negative_yields,
            bump_bps=bump_bps,
            rounding_config=rounding_config,
        )
        elapsed_ms = Decimal(f"{(time.perf_counter() - t0) * 1000:.3f}")
        input_hash = compute_input_hash(raw_input_payload)
        serialized_output = _serialize_decimals(asdict(result))

        run_id: str | None = None
        if persist:
            saved = await self.repo.save_valuation_run(
                {
                    "run_type": "YIELD_SOLVE",
                    "bond_id": bond_id,
                    "settlement_date": settlement_date,
                    "engine_version": self.settings.engine_version,
                    "input_hash": input_hash,
                    "input_payload": _serialize_decimals(raw_input_payload),
                    "clean_price": result.implied_clean_price,
                    "dirty_price": result.implied_dirty_price,
                    "accrued_interest": result.accrued_interest,
                    "ytm": result.ytm,
                    "macaulay_duration": result.risk_metrics.macaulay_duration,
                    "modified_duration": result.risk_metrics.modified_duration,
                    "convexity": result.risk_metrics.convexity,
                    "dv01": result.risk_metrics.dv01,
                    "output_payload": serialized_output,
                    "compute_time_ms": elapsed_ms,
                }
            )
            run_id = str(saved.id)

        serialized_output["run_id"] = run_id
        serialized_output["input_hash"] = input_hash
        serialized_output["engine_version"] = self.settings.engine_version
        serialized_output["compute_time_ms"] = format(elapsed_ms, "f")
        return serialized_output

    async def execute_duration_convexity(
        self,
        *,
        bond: BondSpec,
        settlement_date: date,
        flat_yield: Decimal | None,
        curve: YieldCurveSpec | None,
        spread_bps: Decimal,
        bump_bps: Decimal,
        allow_negative_yields: bool,
        rounding_config: RoundingConfig,
        persist: bool,
        raw_input_payload: dict[str, Any],
        bond_id: uuid.UUID | None = None,
        market_snapshot_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """Calculate complete analytical and bump-and-reprice duration and convexity metrics."""
        t0 = time.perf_counter()

        valuation = await asyncio.to_thread(
            valuate_bond,
            bond,
            settlement_date,
            flat_yield=flat_yield,
            curve=curve,
            spread_bps=spread_bps,
            bump_bps=bump_bps,
            allow_negative_yields=allow_negative_yields,
            rounding_config=rounding_config,
            include_cashflows=False,
        )
        risk = valuation.risk_metrics

        elapsed_ms = Decimal(f"{(time.perf_counter() - t0) * 1000:.3f}")
        input_hash = compute_input_hash(raw_input_payload)

        serialized_output: dict[str, Any] = {
            "settlement_date": settlement_date.isoformat(),
            "ytm": format(valuation.ytm, "f"),
            "clean_price": format(valuation.clean_price, "f"),
            "dirty_price": format(valuation.dirty_price, "f"),
            "accrued_interest": format(valuation.accrued_interest, "f"),
            "macaulay_duration": format(risk.macaulay_duration, "f"),
            "modified_duration": format(risk.modified_duration, "f"),
            "effective_duration": format(risk.effective_duration, "f"),
            "dollar_duration": format(risk.dollar_duration or Decimal("0"), "f"),
            "dv01": format(risk.dv01, "f"),
            "convexity": format(risk.convexity, "f"),
            "effective_convexity": format(risk.effective_convexity, "f"),
            "dollar_convexity": format(risk.dollar_convexity or Decimal("0"), "f"),
            "bump_bps": format(bump_bps, "f"),
        }

        run_id: str | None = None
        if persist:
            saved = await self.repo.save_valuation_run(
                {
                    "run_type": "DURATION_CONVEXITY",
                    "bond_id": bond_id,
                    "market_snapshot_id": market_snapshot_id,
                    "settlement_date": settlement_date,
                    "engine_version": self.settings.engine_version,
                    "input_hash": input_hash,
                    "input_payload": _serialize_decimals(raw_input_payload),
                    "clean_price": valuation.clean_price,
                    "dirty_price": valuation.dirty_price,
                    "accrued_interest": valuation.accrued_interest,
                    "ytm": valuation.ytm,
                    "macaulay_duration": risk.macaulay_duration,
                    "modified_duration": risk.modified_duration,
                    "convexity": risk.convexity,
                    "dv01": risk.dv01,
                    "output_payload": serialized_output,
                    "compute_time_ms": elapsed_ms,
                }
            )
            run_id = str(saved.id)

        serialized_output["run_id"] = run_id
        serialized_output["input_hash"] = input_hash
        serialized_output["engine_version"] = self.settings.engine_version
        serialized_output["compute_time_ms"] = format(elapsed_ms, "f")
        return serialized_output

    async def execute_sensitivity(
        self,
        *,
        bond: BondSpec,
        settlement_date: date,
        base_yield: Decimal,
        shock_bps_list: list[Decimal],
        allow_negative_yields: bool,
        rounding_config: RoundingConfig,
        persist: bool,
        raw_input_payload: dict[str, Any],
        bond_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        base_val, scenarios = await asyncio.to_thread(
            compute_rate_sensitivity,
            bond,
            settlement_date,
            base_yield,
            shock_bps_list,
            allow_negative_yields=allow_negative_yields,
            rounding_config=rounding_config,
        )
        elapsed_ms = Decimal(f"{(time.perf_counter() - t0) * 1000:.3f}")
        input_hash = compute_input_hash(raw_input_payload)

        serialized_output = {
            "base_valuation": _serialize_decimals(asdict(base_val)),
            "scenarios": [_serialize_decimals(asdict(s)) for s in scenarios],
        }
        run_id: str | None = None
        if persist:
            saved = await self.repo.save_valuation_run(
                {
                    "run_type": "SENSITIVITY",
                    "bond_id": bond_id,
                    "settlement_date": settlement_date,
                    "engine_version": self.settings.engine_version,
                    "input_hash": input_hash,
                    "input_payload": _serialize_decimals(raw_input_payload),
                    "clean_price": base_val.clean_price,
                    "dirty_price": base_val.dirty_price,
                    "accrued_interest": base_val.accrued_interest,
                    "ytm": base_val.ytm,
                    "macaulay_duration": base_val.risk_metrics.macaulay_duration,
                    "modified_duration": base_val.risk_metrics.modified_duration,
                    "convexity": base_val.risk_metrics.convexity,
                    "dv01": base_val.risk_metrics.dv01,
                    "output_payload": serialized_output,
                    "compute_time_ms": elapsed_ms,
                }
            )
            run_id = str(saved.id)

        serialized_output["run_id"] = run_id
        serialized_output["input_hash"] = input_hash
        serialized_output["engine_version"] = self.settings.engine_version
        serialized_output["compute_time_ms"] = format(elapsed_ms, "f")
        return serialized_output

    async def execute_elasticity(
        self,
        *,
        bond: BondSpec,
        settlement_date: date,
        base_yield: Decimal,
        elasticity_spec: ElasticitySpec,
        shock_bps_list: list[Decimal],
        allow_negative_yields: bool,
        rounding_config: RoundingConfig,
        persist: bool,
        raw_input_payload: dict[str, Any],
        bond_id: uuid.UUID | None = None,
        elasticity_config_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        base_val, points = await asyncio.to_thread(
            compute_elasticity_analysis,
            bond,
            settlement_date,
            base_yield,
            elasticity_spec,
            shock_bps_list,
            allow_negative_yields=allow_negative_yields,
            rounding_config=rounding_config,
        )
        elapsed_ms = Decimal(f"{(time.perf_counter() - t0) * 1000:.3f}")
        input_hash = compute_input_hash(raw_input_payload)

        serialized_output: dict[str, Any] = {
            "base_valuation": _serialize_decimals(asdict(base_val)),
            "elasticity_spec": _serialize_decimals(asdict(elasticity_spec)),
            "scenarios": [_serialize_decimals(asdict(p)) for p in points],
            "is_calibrated_market_data": elasticity_spec.is_calibrated_market_data,
            "model_disclaimer": elasticity_spec.calibration_note,
        }
        run_id: str | None = None
        if persist:
            saved = await self.repo.save_valuation_run(
                {
                    "run_type": "ELASTICITY",
                    "bond_id": bond_id,
                    "elasticity_config_id": elasticity_config_id,
                    "settlement_date": settlement_date,
                    "engine_version": self.settings.engine_version,
                    "input_hash": input_hash,
                    "input_payload": _serialize_decimals(raw_input_payload),
                    "clean_price": base_val.clean_price,
                    "dirty_price": base_val.dirty_price,
                    "accrued_interest": base_val.accrued_interest,
                    "ytm": base_val.ytm,
                    "macaulay_duration": base_val.risk_metrics.macaulay_duration,
                    "modified_duration": base_val.risk_metrics.modified_duration,
                    "convexity": base_val.risk_metrics.convexity,
                    "dv01": base_val.risk_metrics.dv01,
                    "output_payload": serialized_output,
                    "compute_time_ms": elapsed_ms,
                }
            )
            run_id = str(saved.id)

        serialized_output["run_id"] = run_id
        serialized_output["input_hash"] = input_hash
        serialized_output["engine_version"] = self.settings.engine_version
        serialized_output["compute_time_ms"] = format(elapsed_ms, "f")
        return serialized_output

    async def execute_batch(
        self,
        raw_items: list[Any],
        *,
        execution_mode: str = "EXACT_DECIMAL",
    ) -> dict[str, Any]:
        """Validate and price a batch of bonds independently with full fault isolation.

        Guarantees:
        - Enforces configurable ``settings.max_batch_size``.
        - Validates each item independently against ``BatchItemIn`` and domain rules.
        - Resolves registered ``bond_id`` references in a single batched database query.
        - Isolates invalid inputs and calculation failures without aborting valid items.
        - Preserves caller ``item_id`` correlation and input ordering.
        - Executes CPU-heavy valuation off the asyncio event loop via ``asyncio.to_thread``.
        """
        if len(raw_items) > self.settings.max_batch_size:
            raise BatchLimitExceededError(
                f"Batch size ({len(raw_items)}) exceeds configured maximum ({self.settings.max_batch_size}).",
                details={
                    "batch_size": len(raw_items),
                    "max_batch_size": self.settings.max_batch_size,
                },
            )

        t0 = time.perf_counter()
        results_by_index: list[dict[str, Any] | None] = [None] * len(raw_items)
        parsed_items: list[tuple[int, str, BatchItemIn]] = []
        referenced_bond_ids: set[uuid.UUID] = set()
        referenced_calendar_ids: set[uuid.UUID] = set()

        invalid_inputs = 0
        calculation_errors = 0
        succeeded = 0

        # Phase 1: Independent per-item Pydantic schema validation
        for idx, raw in enumerate(raw_items):
            item_id = _extract_item_id(raw, idx)
            try:
                parsed = BatchItemIn.model_validate(raw)
                resolved_item_id = parsed.item_id or item_id
                parsed_items.append((idx, resolved_item_id, parsed))
                if parsed.bond_id is not None:
                    referenced_bond_ids.add(parsed.bond_id)
                elif parsed.bond is not None and parsed.bond.calendar_id is not None:
                    referenced_calendar_ids.add(parsed.bond.calendar_id)
            except ValidationError as exc:
                invalid_inputs += 1
                results_by_index[idx] = {
                    "item_id": item_id,
                    "index": idx,
                    "bond_id": None,
                    "status": "INVALID_INPUT",
                    "error": {
                        "code": "REQUEST_VALIDATION_ERROR",
                        "message": "Batch item failed schema validation.",
                        "field_errors": _format_pydantic_errors(exc),
                    },
                }

        # Phase 2: Batched database lookups for referenced registered bonds & calendars
        bond_models_map: dict[uuid.UUID, BondModel] = {}
        if referenced_bond_ids:
            bond_models_map = await self.repo.get_bonds_by_ids(referenced_bond_ids)
            for b_model in bond_models_map.values():
                if b_model.calendar_id is not None:
                    referenced_calendar_ids.add(b_model.calendar_id)

        calendar_models_map: dict[uuid.UUID, HolidayCalendarModel] = {}
        if referenced_calendar_ids:
            calendar_models_map = await self.repo.get_calendars_by_ids(referenced_calendar_ids)

        # Phase 3: Resolve BondSpecs and perform independent domain validation
        # Tuple layout: (idx, item_id, bond_id_str, BondSpec, settlement_date, flat_yield, allow_neg)
        valid_work: list[tuple[int, str, str | None, BondSpec, date, Decimal, bool]] = []
        for idx, item_id, parsed in parsed_items:
            bond_id_str = str(parsed.bond_id) if parsed.bond_id is not None else None
            if parsed.bond_id is not None:
                model = bond_models_map.get(parsed.bond_id)
                if model is None:
                    invalid_inputs += 1
                    results_by_index[idx] = {
                        "item_id": item_id,
                        "index": idx,
                        "bond_id": bond_id_str,
                        "status": "INVALID_INPUT",
                        "error": {
                            "code": "RESOURCE_NOT_FOUND",
                            "message": f"Registered bond '{bond_id_str}' was not found.",
                            "field_errors": [],
                        },
                    }
                    continue
                cal_model = calendar_models_map.get(model.calendar_id) if model.calendar_id else None
                spec = bond_model_to_spec(model, calendar_model_to_spec(cal_model) if cal_model else None)
            else:
                assert parsed.bond is not None
                cal_spec: HolidayCalendarSpec | None = None
                if parsed.bond.calendar_id is not None:
                    cal_model = calendar_models_map.get(parsed.bond.calendar_id)
                    if cal_model is None:
                        invalid_inputs += 1
                        results_by_index[idx] = {
                            "item_id": item_id,
                            "index": idx,
                            "bond_id": None,
                            "status": "INVALID_INPUT",
                            "error": {
                                "code": "RESOURCE_NOT_FOUND",
                                "message": f"Holiday calendar '{parsed.bond.calendar_id}' was not found.",
                                "field_errors": [],
                            },
                        }
                        continue
                    cal_spec = calendar_model_to_spec(cal_model)
                spec = parsed.bond.to_domain(cal_spec)

            try:
                validate_bond_term_sheet(spec)
                validate_settlement_date(spec, parsed.settlement_date)
                validate_yield_domain(
                    parsed.flat_yield,
                    spec.compounding_convention,
                    spec.coupon_frequency,
                    allow_negative_yields=parsed.allow_negative_yields,
                )
            except BondForgeError as exc:
                invalid_inputs += 1
                results_by_index[idx] = {
                    "item_id": item_id,
                    "index": idx,
                    "bond_id": bond_id_str,
                    "status": "INVALID_INPUT",
                    "error": {
                        "code": exc.error_code,
                        "message": exc.message,
                        "field_errors": [],
                    },
                }
                continue

            valid_work.append(
                (
                    idx,
                    item_id,
                    bond_id_str,
                    spec,
                    parsed.settlement_date,
                    parsed.flat_yield,
                    parsed.allow_negative_yields,
                )
            )

        # Phase 4: Execute CPU-intensive pricing off the event loop in chunks
        def _price_single(
            idx: int,
            item_id: str,
            bond_id_str: str | None,
            spec: BondSpec,
            settle_dt: date,
            yld: Decimal,
            allow_neg: bool,
        ) -> tuple[bool, dict[str, Any]]:
            try:
                val = valuate_bond(
                    spec,
                    settle_dt,
                    flat_yield=yld,
                    allow_negative_yields=allow_neg,
                    include_cashflows=False,
                    _validated=True,
                )
                return True, {
                    "item_id": item_id,
                    "index": idx,
                    "bond_id": bond_id_str,
                    "status": "OK",
                    "clean_price": format(val.clean_price, "f"),
                    "dirty_price": format(val.dirty_price, "f"),
                    "accrued_interest": format(val.accrued_interest, "f"),
                    "macaulay_duration": format(val.risk_metrics.macaulay_duration, "f"),
                    "modified_duration": format(val.risk_metrics.modified_duration, "f"),
                    "convexity": format(val.risk_metrics.convexity, "f"),
                    "dv01": format(val.risk_metrics.dv01, "f"),
                    "error": None,
                }
            except BondForgeError as exc:
                return False, {
                    "item_id": item_id,
                    "index": idx,
                    "bond_id": bond_id_str,
                    "status": "CALCULATION_ERROR",
                    "error": {
                        "code": exc.error_code,
                        "message": exc.message,
                        "field_errors": [],
                    },
                }
            except Exception:
                return False, {
                    "item_id": item_id,
                    "index": idx,
                    "bond_id": bond_id_str,
                    "status": "CALCULATION_ERROR",
                    "error": {
                        "code": "CALCULATION_ERROR",
                        "message": "Unexpected error while pricing bond record.",
                        "field_errors": [],
                    },
                }

        def _run_work_sync() -> tuple[list[tuple[int, dict[str, Any]]], int, int]:
            computed_entries: list[tuple[int, dict[str, Any]]] = []
            ok_count = 0
            calc_err_count = 0
            chunk_size = self.settings.batch_chunk_size

            for start in range(0, len(valid_work), chunk_size):
                chunk = valid_work[start : start + chunk_size]
                if execution_mode == "VECTORIZED_NUMPY":
                    try:
                        vec_input = [(w[3], w[4], w[5]) for w in chunk]
                        vec_out = price_batch_vectorized(vec_input, _validated=True)
                        for w, r in zip(chunk, vec_out, strict=True):
                            ok_count += 1
                            computed_entries.append(
                                (
                                    w[0],
                                    {
                                        "item_id": w[1],
                                        "index": w[0],
                                        "bond_id": w[2],
                                        "status": "OK",
                                        "clean_price": f"{r.clean_price:.8f}",
                                        "dirty_price": f"{r.dirty_price:.8f}",
                                        "accrued_interest": f"{r.accrued_interest:.8f}",
                                        "macaulay_duration": f"{r.macaulay_duration:.8f}",
                                        "modified_duration": f"{r.modified_duration:.8f}",
                                        "convexity": f"{r.convexity:.8f}",
                                        "dv01": f"{r.dv01:.8f}",
                                        "error": None,
                                    },
                                )
                            )
                        continue
                    except Exception:
                        # Isolate individual failures in this chunk without aborting valid items
                        pass

                for w in chunk:
                    is_ok, entry = _price_single(*w)
                    if is_ok:
                        ok_count += 1
                    else:
                        calc_err_count += 1
                    computed_entries.append((w[0], entry))

            return computed_entries, ok_count, calc_err_count

        if valid_work:
            computed_entries, ok_count, calc_err_count = await asyncio.to_thread(_run_work_sync)
            succeeded += ok_count
            calculation_errors += calc_err_count
            for idx, entry in computed_entries:
                results_by_index[idx] = entry

        final_results = [entry for entry in results_by_index if entry is not None]
        failed = invalid_inputs + calculation_errors
        elapsed_ms = f"{(time.perf_counter() - t0) * 1000:.3f}"

        logger.info(
            "Batch pricing completed",
            extra={
                "batch_total": len(raw_items),
                "batch_succeeded": succeeded,
                "batch_failed": failed,
                "duration_ms": elapsed_ms,
            },
        )

        return {
            "execution_mode": execution_mode,
            "engine_version": self.settings.engine_version,
            "summary": {
                "total": len(raw_items),
                "succeeded": succeeded,
                "failed": failed,
                "invalid_inputs": invalid_inputs,
                "calculation_errors": calculation_errors,
                "compute_time_ms": elapsed_ms,
            },
            "results": final_results,
        }

    async def generate_schedule_response(
        self,
        bond: BondSpec,
        settlement_date: date | None,
    ) -> dict[str, Any]:
        sched = await asyncio.to_thread(generate_cashflows, bond, settlement_date)
        return {
            "bond_name": bond.name,
            "settlement_date": settlement_date.isoformat() if settlement_date else None,
            "total_periods": len(sched),
            "cashflows": [_serialize_decimals(asdict(cf)) for cf in sched],
        }
