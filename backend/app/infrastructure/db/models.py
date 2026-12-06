from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    SmallInteger,
    String,
    UUID,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class HolidayCalendarModel(Base):
    __tablename__ = "holiday_calendars"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    weekend_days: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=lambda: [5, 6])
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    holidays: Mapped[list[CalendarHolidayModel]] = relationship(
        back_populates="calendar", cascade="all, delete-orphan", lazy="selectin"
    )


class CalendarHolidayModel(Base):
    __tablename__ = "calendar_holidays"

    calendar_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("holiday_calendars.id", ondelete="CASCADE"), primary_key=True
    )
    holiday_date: Mapped[date] = mapped_column(Date, primary_key=True)
    description: Mapped[str | None] = mapped_column(String(128), nullable=True)

    calendar: Mapped[HolidayCalendarModel] = relationship(back_populates="holidays")


class BondModel(Base):
    __tablename__ = "bonds"
    __table_args__ = (
        CheckConstraint("face_value > 0", name="ck_bonds_face_value_pos"),
        CheckConstraint("redemption_value > 0", name="ck_bonds_redemption_value_pos"),
        CheckConstraint("coupon_rate >= 0", name="ck_bonds_coupon_rate_nonneg"),
        CheckConstraint("coupon_frequency IN (0, 1, 2, 4, 12)", name="ck_bonds_frequency_valid"),
        CheckConstraint("maturity_date > dated_date", name="ck_bonds_maturity_after_dated"),
        CheckConstraint("ex_dividend_days >= 0", name="ck_bonds_ex_div_nonneg"),
        Index("idx_bonds_maturity_date", "maturity_date"),
        Index("idx_bonds_created_at", "created_at"),
        Index("idx_bonds_filter_created", "currency", "day_count_convention", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    isin: Mapped[str | None] = mapped_column(String(12), unique=True, nullable=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    face_value: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    redemption_value: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    coupon_rate: Mapped[Decimal] = mapped_column(Numeric(12, 8), nullable=False)
    coupon_frequency: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    dated_date: Mapped[date] = mapped_column(Date, nullable=False)
    first_coupon_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_coupon_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    maturity_date: Mapped[date] = mapped_column(Date, nullable=False)
    day_count_convention: Mapped[str] = mapped_column(String(32), nullable=False)
    compounding_convention: Mapped[str] = mapped_column(String(32), nullable=False)
    business_day_convention: Mapped[str] = mapped_column(String(32), nullable=False)
    schedule_direction: Mapped[str] = mapped_column(String(32), nullable=False)
    adjusted_accrual: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    end_of_month: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ex_dividend_days: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    calendar_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("holiday_calendars.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    calendar: Mapped[HolidayCalendarModel | None] = relationship("HolidayCalendarModel", lazy="noload")


class MarketSnapshotModel(Base):
    __tablename__ = "market_snapshots"
    __table_args__ = (Index("idx_market_snapshots_as_of_date", "as_of_date"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    curve_type: Mapped[str] = mapped_column(String(32), nullable=False, default="ZERO_CURVE")
    interpolation_method: Mapped[str] = mapped_column(String(32), nullable=False)
    extrapolation_policy: Mapped[str] = mapped_column(String(32), nullable=False, default="REJECT")
    compounding_convention: Mapped[str] = mapped_column(String(32), nullable=False)
    day_count_convention: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    points: Mapped[list[YieldCurvePointModel]] = relationship(
        back_populates="snapshot", cascade="all, delete-orphan", lazy="selectin"
    )


class YieldCurvePointModel(Base):
    __tablename__ = "yield_curve_points"
    __table_args__ = (CheckConstraint("tenor_years > 0", name="ck_curve_tenor_pos"),)

    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("market_snapshots.id", ondelete="CASCADE"), primary_key=True
    )
    tenor_years: Mapped[Decimal] = mapped_column(Numeric(12, 6), primary_key=True)
    rate: Mapped[Decimal] = mapped_column(Numeric(12, 8), nullable=False)

    snapshot: Mapped[MarketSnapshotModel] = relationship(back_populates="points")


class ElasticityConfigModel(Base):
    __tablename__ = "elasticity_configs"
    __table_args__ = (
        CheckConstraint("base_price > 0", name="ck_elast_base_price_pos"),
        CheckConstraint("base_quantity >= 0", name="ck_elast_base_qty_nonneg"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    model_type: Mapped[str] = mapped_column(String(32), nullable=False)
    price_basis: Mapped[str] = mapped_column(String(16), nullable=False)
    base_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    base_quantity: Mapped[Decimal] = mapped_column(Numeric(24, 6), nullable=False)
    elasticity_coefficient: Mapped[Decimal | None] = mapped_column(Numeric(14, 8), nullable=True)
    parameters_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ValuationRunModel(Base):
    __tablename__ = "valuation_runs"
    __table_args__ = (
        Index("idx_valuation_runs_created_at", "created_at"),
        Index("idx_valuation_runs_input_hash", "input_hash"),
        Index("idx_valuation_runs_bond_settlement", "bond_id", "settlement_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_type: Mapped[str] = mapped_column(String(32), nullable=False)
    bond_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("bonds.id"), nullable=True)
    market_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("market_snapshots.id"), nullable=True
    )
    elasticity_config_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("elasticity_configs.id"), nullable=True
    )
    settlement_date: Mapped[date] = mapped_column(Date, nullable=False)
    engine_version: Mapped[str] = mapped_column(String(32), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    input_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    clean_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    dirty_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    accrued_interest: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    ytm: Mapped[Decimal | None] = mapped_column(Numeric(14, 10), nullable=True)
    macaulay_duration: Mapped[Decimal | None] = mapped_column(Numeric(14, 8), nullable=True)
    modified_duration: Mapped[Decimal | None] = mapped_column(Numeric(14, 8), nullable=True)
    convexity: Mapped[Decimal | None] = mapped_column(Numeric(16, 8), nullable=True)
    dv01: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    output_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    compute_time_ms: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    cashflows: Mapped[list[ValuationCashflowModel]] = relationship(
        back_populates="run", cascade="all, delete-orphan", lazy="selectin"
    )


class ValuationCashflowModel(Base):
    __tablename__ = "valuation_cashflows"

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("valuation_runs.id", ondelete="CASCADE"), primary_key=True
    )
    sequence_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    accrual_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    accrual_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    day_count_fraction: Mapped[Decimal] = mapped_column(Numeric(16, 10), nullable=False)
    coupon_amount: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    principal_amount: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    total_cashflow: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    discount_factor: Mapped[Decimal | None] = mapped_column(Numeric(18, 12), nullable=True)
    present_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)

    run: Mapped[ValuationRunModel] = relationship(back_populates="cashflows")
