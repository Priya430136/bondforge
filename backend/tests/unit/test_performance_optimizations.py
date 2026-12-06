"""Regression tests verifying mathematical parity, caching safety, and SQL query counts."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.domain.cashflows import clear_cashflow_caches
from app.domain.clean_dirty import valuate_bond
from app.domain.coupon_schedule import clear_schedule_cache
from app.domain.engine.vectorized import clear_vectorized_cache, price_batch_vectorized
from app.domain.models import (
    BondSpec,
    CompoundingConvention,
    CouponFrequency,
    DayCountConvention,
)
from app.infrastructure.db.models import Base
from app.infrastructure.db.repositories import BondForgeRepository


def test_valuate_bond_include_cashflows_flag_bit_exact_parity() -> None:
    bond = BondSpec(
        face_value=Decimal("1000"),
        redemption_value=Decimal("1000"),
        coupon_rate=Decimal("0.0725"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2035, 1, 15),
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        compounding_convention=CompoundingConvention.PERIODIC,
    )
    settle = date(2026, 6, 15)
    yld = Decimal("0.0685")

    clear_schedule_cache()
    clear_cashflow_caches()

    full = valuate_bond(bond, settle, flat_yield=yld, include_cashflows=True)
    compact = valuate_bond(bond, settle, flat_yield=yld, include_cashflows=False)

    assert compact.cashflows == ()
    assert len(full.cashflows) > 0
    assert full.clean_price == compact.clean_price
    assert full.dirty_price == compact.dirty_price
    assert full.accrued_interest == compact.accrued_interest
    assert full.risk_metrics == compact.risk_metrics


def test_vectorized_chunked_parity_across_chunk_boundary() -> None:
    clear_vectorized_cache()
    base_bonds = [
        BondSpec(
            face_value=Decimal("1000"),
            redemption_value=Decimal("1000"),
            coupon_rate=Decimal("0.065"),
            coupon_frequency=CouponFrequency.SEMI_ANNUAL,
            issue_date=date(2024, 3, 15),
            dated_date=date(2024, 3, 15),
            maturity_date=date(2034, 3, 15),
            day_count_convention=DayCountConvention.ACT_ACT_ICMA,
            compounding_convention=CompoundingConvention.PERIODIC,
        ),
        BondSpec(
            face_value=Decimal("1000"),
            redemption_value=Decimal("1000"),
            coupon_rate=Decimal("0.0525"),
            coupon_frequency=CouponFrequency.QUARTERLY,
            issue_date=date(2024, 3, 15),
            dated_date=date(2024, 3, 15),
            maturity_date=date(2031, 3, 15),
            day_count_convention=DayCountConvention.ACT_365_FIXED,
            compounding_convention=CompoundingConvention.CONTINUOUS,
        ),
        BondSpec(
            face_value=Decimal("1000"),
            redemption_value=Decimal("1000"),
            coupon_rate=Decimal("0.080"),
            coupon_frequency=CouponFrequency.ANNUAL,
            issue_date=date(2024, 3, 15),
            dated_date=date(2024, 3, 15),
            maturity_date=date(2029, 3, 15),
            day_count_convention=DayCountConvention.THIRTY_360_US,
            compounding_convention=CompoundingConvention.ANNUAL,
        ),
    ]
    # 1,200 items crosses the 1,024-item chunk boundary
    items = [
        (
            base_bonds[i % len(base_bonds)],
            date(2025, 6, 1) + timedelta(days=i % 45),
            Decimal(400 + (i % 400)) / Decimal("10000"),
        )
        for i in range(1200)
    ]
    vec_results = price_batch_vectorized(items)
    assert len(vec_results) == 1200

    # Spot-check across chunk 1 and chunk 2 against exact Decimal
    for idx in (0, 1, 2, 511, 1023, 1024, 1199):
        bond, settle, yld = items[idx]
        exact = valuate_bond(bond, settle, flat_yield=yld, include_cashflows=False)
        vec = vec_results[idx]
        assert vec.index == idx
        assert abs(vec.dirty_price - float(exact.dirty_price)) < 1e-6
        assert abs(vec.clean_price - float(exact.clean_price)) < 1e-6
        assert abs(vec.modified_duration - float(exact.risk_metrics.modified_duration)) < 1e-6
        assert abs(vec.convexity - float(exact.risk_metrics.convexity)) < 1e-5


@pytest.mark.asyncio
async def test_repository_single_query_bond_calendar_and_list_bonds() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    sql_count = 0

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _count(*_args, **_kwargs) -> None:
        nonlocal sql_count
        sql_count += 1

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)

    async with factory() as session:
        repo = BondForgeRepository(session)
        cal = await repo.create_calendar(
            code="OPT_TEST_CAL",
            name="Optimization Test Calendar",
            weekend_days=[5, 6],
            holidays=[(date(2026, 1, 26), "Republic Day")],
        )
        bond = await repo.create_bond(
            {
                "name": "Optimized DB Bond",
                "isin": "IN00OPT00001",
                "currency": "INR",
                "face_value": Decimal("1000"),
                "redemption_value": Decimal("1000"),
                "coupon_rate": Decimal("0.0700"),
                "coupon_frequency": 2,
                "issue_date": date(2025, 1, 15),
                "dated_date": date(2025, 1, 15),
                "maturity_date": date(2035, 1, 15),
                "day_count_convention": "ACT_ACT_ICMA",
                "compounding_convention": "PERIODIC",
                "business_day_convention": "MODIFIED_FOLLOWING",
                "schedule_direction": "BACKWARD_FROM_MATURITY",
                "adjusted_accrual": False,
                "end_of_month": False,
                "ex_dividend_days": 0,
                "calendar_id": cal.id,
            }
        )
        bond_id = bond.id

    # Use a brand-new session (empty identity map, matching real HTTP requests)
    async with factory() as fresh_session:
        fresh_repo = BondForgeRepository(fresh_session)

        sql_count = 0
        loaded = await fresh_repo.get_bond_with_calendar(bond_id)
        assert sql_count == 1
        assert loaded.calendar is not None
        assert loaded.calendar.code == "OPT_TEST_CAL"
        assert len(loaded.calendar.holidays) == 1

        sql_count = 0
        rows, total = await fresh_repo.list_bonds(limit=25, offset=0, currency="INR")
        assert sql_count == 1
        assert total == 1
        assert len(rows) == 1

    await engine.dispose()
