"""BondForge reproducible profiling & benchmark suite.

Measures:
1. Single-bond pricing latency (Mean, P50, P95, P99, ops/s).
2. Batch pricing throughput across 100, 1,000, and 10,000 bonds
   (both EXACT_DECIMAL and VECTORIZED_NUMPY), plus peak heap & RSS memory.
3. Database query performance & executed SQL statement counts.
4. cProfile hotspot identification on 1,000-bond exact valuation.
"""

from __future__ import annotations

import asyncio
import cProfile
import io
import json
import os
import platform
import pstats
import sys
import time
import tracemalloc
import uuid
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import psutil
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.domain.clean_dirty import valuate_bond
from app.domain.engine.vectorized import price_batch_vectorized
from app.domain.models import (
    BondSpec,
    CompoundingConvention,
    CouponFrequency,
    DayCountConvention,
)
from app.infrastructure.db.models import Base
from app.infrastructure.db.repositories import BondForgeRepository


def percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, int(len(sorted_vals) * pct))
    return sorted_vals[idx]


def build_portfolio(count: int, *, unique_instruments: int = 200) -> list[tuple[BondSpec, date, Decimal]]:
    """Build a realistic institutional bond portfolio of ``count`` pricing requests.

    Uses ``unique_instruments`` distinct contractual bond term sheets (reflecting real
    fixed-income desks repeatedly repricing benchmark universes under varying yields/dates).
    """
    freqs = [CouponFrequency.ANNUAL, CouponFrequency.SEMI_ANNUAL, CouponFrequency.QUARTERLY]
    dccs = [
        DayCountConvention.ACT_ACT_ICMA,
        DayCountConvention.ACT_365_FIXED,
        DayCountConvention.THIRTY_360_US,
    ]
    comps = [CompoundingConvention.PERIODIC, CompoundingConvention.ANNUAL, CompoundingConvention.CONTINUOUS]

    universe: list[BondSpec] = []
    for i in range(min(count, unique_instruments)):
        years = 2 + (i % 15)
        issue = date(2024, 1 + (i % 12), 15)
        maturity = date(2024 + years, issue.month, 15)
        universe.append(
            BondSpec(
                face_value=Decimal("1000"),
                redemption_value=Decimal("1000"),
                coupon_rate=Decimal(400 + (i % 50) * 10) / Decimal("10000"),
                coupon_frequency=freqs[i % len(freqs)],
                issue_date=issue,
                dated_date=issue,
                maturity_date=maturity,
                day_count_convention=dccs[i % len(dccs)],
                compounding_convention=comps[i % len(comps)],
            )
        )

    items: list[tuple[BondSpec, date, Decimal]] = []
    for i in range(count):
        bond = universe[i % len(universe)]
        settle = bond.issue_date + timedelta(days=30 + (i % 300))
        yld = Decimal(350 + (i % 600)) / Decimal("10000")
        items.append((bond, settle, yld))
    return items


def benchmark_single_bond(iterations: int = 500) -> dict[str, float]:
    portfolio = build_portfolio(iterations, unique_instruments=50)
    # Warm-up 10 calls
    for bond, settle, yld in portfolio[:10]:
        valuate_bond(bond, settle, flat_yield=yld)

    latencies_ms: list[float] = []
    t_all_start = time.perf_counter()
    for bond, settle, yld in portfolio:
        t0 = time.perf_counter()
        valuate_bond(bond, settle, flat_yield=yld)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
    total_sec = time.perf_counter() - t_all_start

    latencies_ms.sort()
    return {
        "iterations": iterations,
        "avg_ms": round(sum(latencies_ms) / len(latencies_ms), 4),
        "p50_ms": round(percentile(latencies_ms, 0.50), 4),
        "p95_ms": round(percentile(latencies_ms, 0.95), 4),
        "p99_ms": round(percentile(latencies_ms, 0.99), 4),
        "bonds_per_sec": round(iterations / total_sec, 1),
    }


def benchmark_batch_workloads() -> dict[str, dict[str, dict[str, float]]]:
    proc = psutil.Process(os.getpid())
    results: dict[str, dict[str, dict[str, float]]] = {}

    for size in (100, 1000, 10000):
        portfolio = build_portfolio(size, unique_instruments=200)
        size_key = str(size)
        results[size_key] = {}

        # 1. Exact Decimal batch
        tracemalloc.start()
        t0 = time.perf_counter()
        out_dec = [valuate_bond(b, s, flat_yield=y) for b, s, y in portfolio]
        elapsed_dec = time.perf_counter() - t0
        _, peak_dec = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert len(out_dec) == size
        results[size_key]["EXACT_DECIMAL"] = {
            "total_ms": round(elapsed_dec * 1000.0, 2),
            "bonds_per_sec": round(size / elapsed_dec, 1),
            "peak_heap_mb": round(peak_dec / (1024 * 1024), 2),
            "rss_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
        }

        # 2. Vectorized NumPy batch
        tracemalloc.start()
        t0 = time.perf_counter()
        out_vec = price_batch_vectorized(portfolio)
        elapsed_vec = time.perf_counter() - t0
        _, peak_vec = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert len(out_vec) == size
        results[size_key]["VECTORIZED_NUMPY"] = {
            "total_ms": round(elapsed_vec * 1000.0, 2),
            "bonds_per_sec": round(size / elapsed_vec, 1),
            "peak_heap_mb": round(peak_vec / (1024 * 1024), 2),
            "rss_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
        }

    return results


async def benchmark_database_queries() -> dict[str, dict[str, float | int]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    query_count = 0

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _count_sql(*_args, **_kwargs):
        nonlocal query_count
        query_count += 1

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    stats: dict[str, dict[str, float | int]] = {}

    async with factory() as session:
        repo = BondForgeRepository(session)
        cal = await repo.create_calendar(
            code="IN_MUMBAI",
            name="Mumbai RBI",
            weekend_days=[5, 6],
            holidays=[(date(2026, 1, 26), "Republic Day"), (date(2026, 8, 15), "Independence Day")],
        )

        # Seed 250 registered bonds linked to the holiday calendar
        bond_ids: list[uuid.UUID] = []
        t0 = time.perf_counter()
        query_count = 0
        for i in range(250):
            b = await repo.create_bond(
                {
                    "name": f"Benchmark Bond {i}",
                    "isin": f"IN002025{i:04d}",
                    "currency": "INR" if i % 2 == 0 else "USD",
                    "face_value": Decimal("1000"),
                    "redemption_value": Decimal("1000"),
                    "coupon_rate": Decimal("0.0725"),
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
            bond_ids.append(b.id)
        stats["create_250_bonds"] = {
            "total_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "sql_queries": query_count,
        }

        # 1. Paginated filtered list_bonds (50 iterations)
        query_count = 0
        t0 = time.perf_counter()
        for _ in range(50):
            await repo.list_bonds(limit=25, offset=0, currency="INR", day_count_convention="ACT_ACT_ICMA")
        stats["list_bonds_filtered_50x"] = {
            "total_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "avg_ms": round(((time.perf_counter() - t0) * 1000.0) / 50.0, 3),
            "sql_queries": query_count,
        }

        # 2. Single bond + calendar resolution (100 iterations, simulating resolve_bond_source)
        query_count = 0
        t0 = time.perf_counter()
        for i in range(100):
            m = await repo.get_bond(bond_ids[i % len(bond_ids)])
            if m.calendar_id:
                await repo.get_calendar(m.calendar_id)
        stats["resolve_bond_and_calendar_100x"] = {
            "total_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "avg_ms": round(((time.perf_counter() - t0) * 1000.0) / 100.0, 3),
            "sql_queries": query_count,
        }

        # 3. Batch get_bonds_by_ids (250 bonds)
        query_count = 0
        t0 = time.perf_counter()
        for _ in range(20):
            await repo.get_bonds_by_ids(set(bond_ids))
        stats["batch_get_250_bonds_20x"] = {
            "total_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "avg_ms": round(((time.perf_counter() - t0) * 1000.0) / 20.0, 3),
            "sql_queries": query_count,
        }

        # 4. Persist valuation run with 20 cash flows (50 iterations)
        sample_cfs = [
            {
                "sequence_no": seq,
                "accrual_start_date": date(2025, 1, 15),
                "accrual_end_date": date(2025, 7, 15),
                "payment_date": date(2025, 7, 15),
                "day_count_fraction": Decimal("0.5"),
                "coupon_amount": Decimal("36.25"),
                "principal_amount": Decimal("1000") if seq == 20 else Decimal("0"),
                "total_cashflow": Decimal("1036.25") if seq == 20 else Decimal("36.25"),
                "discount_factor": Decimal("0.965"),
                "present_value": Decimal("35.0"),
            }
            for seq in range(1, 21)
        ]
        query_count = 0
        t0 = time.perf_counter()
        for i in range(50):
            await repo.save_valuation_run(
                {
                    "run_type": "VALUATE",
                    "bond_id": bond_ids[i % len(bond_ids)],
                    "settlement_date": date(2026, 6, 15),
                    "engine_version": "1.0.0",
                    "input_hash": f"hash-{i:064d}"[:64],
                    "input_payload": {"i": i},
                    "clean_price": Decimal("1000.00"),
                    "dirty_price": Decimal("1015.00"),
                    "accrued_interest": Decimal("15.00"),
                    "ytm": Decimal("0.0725"),
                    "macaulay_duration": Decimal("6.5"),
                    "modified_duration": Decimal("6.2"),
                    "convexity": Decimal("48.0"),
                    "dv01": Decimal("0.62"),
                    "output_payload": {"ok": True},
                    "compute_time_ms": Decimal("1.25"),
                },
                cashflows=sample_cfs,
            )
        stats["save_valuation_run_20cfs_50x"] = {
            "total_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "avg_ms": round(((time.perf_counter() - t0) * 1000.0) / 50.0, 3),
            "sql_queries": query_count,
        }

    await engine.dispose()
    return stats


def profile_hotspots() -> str:
    portfolio = build_portfolio(1000, unique_instruments=200)
    pr = cProfile.Profile()
    pr.enable()
    for bond, settle, yld in portfolio:
        valuate_bond(bond, settle, flat_yield=yld)
    pr.disable()
    buf = io.StringIO()
    pstats.Stats(pr, stream=buf).sort_stats("cumulative").print_stats(18)
    return buf.getvalue()


def main() -> None:
    env = {
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "arch": platform.machine(),
        "cpu_count": os.cpu_count(),
        "ram_total_gb": round(psutil.virtual_memory().total / (1024**3), 2),
        "numpy": np.__version__,
    }
    report = {
        "environment": env,
        "single_bond": benchmark_single_bond(500),
        "batch_workloads": benchmark_batch_workloads(),
        "database_queries": asyncio.run(benchmark_database_queries()),
    }
    print(json.dumps(report, indent=2))
    print("\n--- cProfile Top 18 Cumulative Hotspots (1,000 exact valuations) ---")
    print(profile_hotspots())


if __name__ == "__main__":
    main()
