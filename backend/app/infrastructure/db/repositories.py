"""Transactional SQLAlchemy repository layer for BondForge PostgreSQL persistence."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.exceptions import ConflictError, ResourceNotFoundError
from app.infrastructure.db.models import (
    BondModel,
    CalendarHolidayModel,
    ElasticityConfigModel,
    HolidayCalendarModel,
    MarketSnapshotModel,
    ValuationCashflowModel,
    ValuationRunModel,
    YieldCurvePointModel,
    _utcnow,
)

_IN_CLAUSE_CHUNK = 500


class BondForgeRepository:
    """Parameterized, transaction-safe data access layer over PostgreSQL."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Holiday Calendars
    # ------------------------------------------------------------------

    async def create_calendar(
        self,
        code: str,
        name: str,
        weekend_days: list[int],
        holidays: list[tuple[date, str | None]],
    ) -> HolidayCalendarModel:
        now = _utcnow()
        model = HolidayCalendarModel(
            id=uuid.uuid4(),
            code=code,
            name=name,
            weekend_days=weekend_days,
            created_at=now,
            holidays=[],
        )
        for h_date, desc in holidays:
            model.holidays.append(CalendarHolidayModel(holiday_date=h_date, description=desc))
        self.session.add(model)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError(f"Holiday calendar with code '{code}' already exists.") from exc
        return model

    async def list_calendars(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[HolidayCalendarModel], int]:
        total_stmt = select(func.count()).select_from(HolidayCalendarModel)
        total = int((await self.session.execute(total_stmt)).scalar_one())

        rows_stmt = (
            select(HolidayCalendarModel)
            .order_by(HolidayCalendarModel.code.asc())
            .offset(offset)
            .limit(limit)
        )
        rows = list((await self.session.execute(rows_stmt)).scalars().all())
        return rows, total

    async def get_calendar(self, calendar_id: uuid.UUID) -> HolidayCalendarModel:
        model = await self.session.get(HolidayCalendarModel, calendar_id)
        if not model:
            raise ResourceNotFoundError(
                "Holiday calendar not found.",
                details={"calendar_id": str(calendar_id)},
            )
        return model

    # ------------------------------------------------------------------
    # Market Snapshots (Yield Curves)
    # ------------------------------------------------------------------

    async def create_market_snapshot(
        self,
        *,
        name: str,
        as_of_date: date,
        curve_type: str,
        interpolation_method: str,
        extrapolation_policy: str,
        compounding_convention: str,
        day_count_convention: str,
        points: list[tuple[Decimal, Decimal]],
    ) -> MarketSnapshotModel:
        model = MarketSnapshotModel(
            id=uuid.uuid4(),
            name=name,
            as_of_date=as_of_date,
            curve_type=curve_type,
            interpolation_method=interpolation_method,
            extrapolation_policy=extrapolation_policy,
            compounding_convention=compounding_convention,
            day_count_convention=day_count_convention,
            created_at=_utcnow(),
        )
        for tenor, rate in points:
            model.points.append(YieldCurvePointModel(tenor_years=tenor, rate=rate))
        self.session.add(model)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError("Duplicate tenor detected in market snapshot yield curve.") from exc
        return model

    async def list_market_snapshots(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[MarketSnapshotModel], int]:
        total_stmt = select(func.count()).select_from(MarketSnapshotModel)
        total = int((await self.session.execute(total_stmt)).scalar_one())

        rows_stmt = (
            select(MarketSnapshotModel)
            .order_by(MarketSnapshotModel.as_of_date.desc(), MarketSnapshotModel.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        rows = list((await self.session.execute(rows_stmt)).scalars().all())
        return rows, total

    async def get_market_snapshot(self, snapshot_id: uuid.UUID) -> MarketSnapshotModel:
        model = await self.session.get(MarketSnapshotModel, snapshot_id)
        if not model:
            raise ResourceNotFoundError(
                "Market snapshot not found.",
                details={"market_snapshot_id": str(snapshot_id)},
            )
        return model

    # ------------------------------------------------------------------
    # Registered Bond Instruments
    # ------------------------------------------------------------------

    async def create_bond(self, data: dict[str, Any]) -> BondModel:
        """Persist a validated bond instrument inside an atomic transaction."""
        calendar_id = data.get("calendar_id")
        if calendar_id is not None:
            await self.get_calendar(calendar_id)

        now = _utcnow()
        payload = dict(data)
        payload.setdefault("id", uuid.uuid4())
        payload.setdefault("created_at", now)
        payload.setdefault("updated_at", now)

        model = BondModel(**payload)
        self.session.add(model)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError("Bond with duplicate ISIN or conflicting constraint already exists.") from exc
        return model

    async def list_bonds(
        self,
        *,
        limit: int = 25,
        offset: int = 0,
        currency: str | None = None,
        isin: str | None = None,
        day_count_convention: str | None = None,
    ) -> tuple[list[BondModel], int]:
        """Return a paginated, optionally filtered page of registered bonds in a single SQL query."""
        filters = []
        if currency:
            filters.append(BondModel.currency == currency.upper())
        if isin:
            filters.append(BondModel.isin == isin.upper())
        if day_count_convention:
            filters.append(BondModel.day_count_convention == day_count_convention)

        stmt = select(BondModel, func.count().over().label("total_count"))
        for clause in filters:
            stmt = stmt.where(clause)
        stmt = (
            stmt.order_by(BondModel.created_at.desc(), BondModel.id.desc())
            .offset(offset)
            .limit(limit)
        )
        result_rows = (await self.session.execute(stmt)).all()
        if result_rows:
            rows = [row[0] for row in result_rows]
            total = int(result_rows[0][1])
            return rows, total

        if offset == 0:
            return [], 0

        count_stmt = select(func.count()).select_from(BondModel)
        for clause in filters:
            count_stmt = count_stmt.where(clause)
        total = int((await self.session.execute(count_stmt)).scalar_one())
        return [], total

    async def get_bond(self, bond_id: uuid.UUID) -> BondModel:
        model = await self.session.get(BondModel, bond_id)
        if not model:
            raise ResourceNotFoundError(
                "Bond instrument not found.",
                details={"bond_id": str(bond_id)},
            )
        return model

    async def update_bond(self, bond_id: uuid.UUID, data: dict[str, Any]) -> BondModel:
        model = await self.get_bond(bond_id)
        calendar_id = data.get("calendar_id")
        if calendar_id is not None:
            await self.get_calendar(calendar_id)

        for key, value in data.items():
            setattr(model, key, value)
        model.updated_at = _utcnow()
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError("Updated bond conflicts with an existing bond or database constraint.") from exc
        return model

    async def delete_bond(self, bond_id: uuid.UUID) -> None:
        model = await self.get_bond(bond_id)
        await self.session.delete(model)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError(
                "Bond cannot be deleted while persisted valuation runs reference it."
            ) from exc

    async def get_bond_with_calendar(self, bond_id: uuid.UUID) -> BondModel:
        """Fetch a registered bond together with its holiday calendar & holidays in one SQL query."""
        stmt = (
            select(BondModel)
            .options(joinedload(BondModel.calendar).joinedload(HolidayCalendarModel.holidays))
            .where(BondModel.id == bond_id)
        )
        model = (await self.session.execute(stmt)).unique().scalar_one_or_none()
        if not model:
            raise ResourceNotFoundError(
                "Bond instrument not found.",
                details={"bond_id": str(bond_id)},
            )
        return model

    async def get_bonds_by_ids(self, bond_ids: set[uuid.UUID]) -> dict[uuid.UUID, BondModel]:
        """Batch-load multiple registered bonds in chunked parameterized SQL queries."""
        if not bond_ids:
            return {}
        id_list = list(bond_ids)
        result: dict[uuid.UUID, BondModel] = {}
        for i in range(0, len(id_list), _IN_CLAUSE_CHUNK):
            chunk = id_list[i : i + _IN_CLAUSE_CHUNK]
            stmt = select(BondModel).where(BondModel.id.in_(chunk))
            for row in (await self.session.execute(stmt)).scalars().all():
                result[row.id] = row
        return result

    async def get_calendars_by_ids(
        self, calendar_ids: set[uuid.UUID]
    ) -> dict[uuid.UUID, HolidayCalendarModel]:
        """Batch-load multiple holiday calendars in chunked parameterized SQL queries."""
        if not calendar_ids:
            return {}
        id_list = list(calendar_ids)
        result: dict[uuid.UUID, HolidayCalendarModel] = {}
        for i in range(0, len(id_list), _IN_CLAUSE_CHUNK):
            chunk = id_list[i : i + _IN_CLAUSE_CHUNK]
            stmt = select(HolidayCalendarModel).where(HolidayCalendarModel.id.in_(chunk))
            for row in (await self.session.execute(stmt)).scalars().all():
                result[row.id] = row
        return result

    # ------------------------------------------------------------------
    # Elasticity Configurations
    # ------------------------------------------------------------------

    async def create_elasticity_config(self, data: dict[str, Any]) -> ElasticityConfigModel:
        payload = dict(data)
        payload.setdefault("id", uuid.uuid4())
        payload.setdefault("created_at", _utcnow())
        model = ElasticityConfigModel(**payload)
        self.session.add(model)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError(f"Elasticity config '{data.get('name')}' already exists.") from exc
        return model

    async def list_elasticity_configs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ElasticityConfigModel], int]:
        total = int((await self.session.execute(select(func.count()).select_from(ElasticityConfigModel))).scalar_one())
        stmt = (
            select(ElasticityConfigModel)
            .order_by(ElasticityConfigModel.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        rows = list((await self.session.execute(stmt)).scalars().all())
        return rows, total

    async def get_elasticity_config(self, config_id: uuid.UUID) -> ElasticityConfigModel:
        model = await self.session.get(ElasticityConfigModel, config_id)
        if not model:
            raise ResourceNotFoundError(
                "Elasticity config not found.",
                details={"elasticity_config_id": str(config_id)},
            )
        return model

    async def update_elasticity_config(
        self,
        config_id: uuid.UUID,
        data: dict[str, Any],
    ) -> ElasticityConfigModel:
        model = await self.get_elasticity_config(config_id)
        for key, value in data.items():
            setattr(model, key, value)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError(
                f"Elasticity config '{data.get('name')}' conflicts with an existing configuration."
            ) from exc
        return model

    async def delete_elasticity_config(self, config_id: uuid.UUID) -> None:
        model = await self.get_elasticity_config(config_id)
        await self.session.delete(model)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError(
                "Elasticity config cannot be deleted while persisted valuation runs reference it."
            ) from exc

    # ------------------------------------------------------------------
    # Valuation Audit Runs & Cash Flows
    # ------------------------------------------------------------------

    async def save_valuation_run(
        self,
        run_data: dict[str, Any],
        cashflows: list[dict[str, Any]] | None = None,
    ) -> ValuationRunModel:
        """Atomically persist a valuation audit run together with its cash-flow schedule."""
        payload = dict(run_data)
        run_id = payload.setdefault("id", uuid.uuid4())
        payload.setdefault("created_at", _utcnow())
        model = ValuationRunModel(**payload)
        for cf in cashflows or []:
            model.cashflows.append(ValuationCashflowModel(run_id=run_id, **cf))
        self.session.add(model)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError("Failed to persist valuation run due to integrity constraint.") from exc
        return model

    async def list_valuation_runs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ValuationRunModel], int]:
        total = int((await self.session.execute(select(func.count()).select_from(ValuationRunModel))).scalar_one())
        stmt = (
            select(ValuationRunModel)
            .order_by(ValuationRunModel.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        rows = list((await self.session.execute(stmt)).scalars().all())
        return rows, total

    async def get_valuation_run(self, run_id: uuid.UUID) -> ValuationRunModel:
        model = await self.session.get(ValuationRunModel, run_id)
        if not model:
            raise ResourceNotFoundError(
                "Valuation run not found.",
                details={"run_id": str(run_id)},
            )
        return model
