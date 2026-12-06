"""Automated headless Locust load-test runner against a live local FastAPI server.

Boots a temporary Uvicorn instance on port 8001 backed by a pre-seeded async SQLite
database, executes two realistic Locust workloads (mixed concurrent API traffic and
1,000-bond heavy batch load), captures exact RPS, Avg/P50/P95/P99 latency, error rate,
and server RSS memory, and always tears down the server cleanly.

Usage:
    PYTHONPATH=backend /tmp/bf-venv/bin/python backend/benchmarks/run_locust_benchmark.py
"""

from __future__ import annotations

import asyncio
import csv
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import date
from decimal import Decimal
from pathlib import Path

import psutil
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.infrastructure.db.models import Base
from app.infrastructure.db.repositories import BondForgeRepository

PORT = 8001
HOST = f"http://127.0.0.1:{PORT}"


async def seed_load_test_db(db_path: str) -> None:
    """Create schema and seed 50 registered bonds (with holiday calendar) for load testing."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with factory() as session:
        repo = BondForgeRepository(session)
        cal = await repo.create_calendar(
            code="LOAD_IN_MUM",
            name="LoadTest Mumbai Fixed Income",
            weekend_days=[5, 6],
            holidays=[
                (date(2026, 1, 26), "Republic Day"),
                (date(2026, 8, 15), "Independence Day"),
                (date(2026, 10, 2), "Gandhi Jayanti"),
            ],
        )
        for i in range(50):
            years = 3 + (i % 12)
            await repo.create_bond(
                {
                    "name": f"LoadTest Bond {i}",
                    "isin": f"IN002026{i:04d}",
                    "currency": "INR",
                    "face_value": Decimal("1000.000000"),
                    "redemption_value": Decimal("1000.000000"),
                    "coupon_rate": Decimal(f"{0.055 + (i % 35) * 0.001:.8f}"),
                    "coupon_frequency": 2 if i % 3 != 0 else 4,
                    "issue_date": date(2025, 1, 15),
                    "dated_date": date(2025, 1, 15),
                    "maturity_date": date(2025 + years, 1, 15),
                    "day_count_convention": "ACT_ACT_ICMA",
                    "compounding_convention": "PERIODIC",
                    "business_day_convention": "MODIFIED_FOLLOWING",
                    "schedule_direction": "BACKWARD_FROM_MATURITY",
                    "adjusted_accrual": False,
                    "end_of_month": False,
                    "ex_dividend_days": 0,
                    "calendar_id": cal.id if i % 2 == 0 else None,
                }
            )
    await engine.dispose()


def wait_for_health(url: str, timeout_sec: float = 15.0) -> None:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/v1/health", timeout=2.0) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.2)
    raise RuntimeError(f"Uvicorn did not become healthy at {url} within {timeout_sec}s")


def _safe_float(val: str) -> float:
    try:
        return round(float(val), 2)
    except (TypeError, ValueError):
        return 0.0


def parse_locust_stats_csv(csv_path: Path) -> dict:
    endpoints: list[dict] = []
    aggregated: dict = {}
    with csv_path.open("r", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            req_count = int(row["Request Count"])
            fail_count = int(row["Failure Count"])
            entry = {
                "type": row["Type"],
                "name": row["Name"],
                "requests": req_count,
                "failures": fail_count,
                "error_rate_pct": round((fail_count / req_count) * 100.0, 3) if req_count else 0.0,
                "rps": _safe_float(row["Requests/s"]),
                "avg_ms": _safe_float(row["Average Response Time"]),
                "p50_ms": _safe_float(row["50%"]),
                "p95_ms": _safe_float(row["95%"]),
                "p99_ms": _safe_float(row["99%"]),
                "max_ms": _safe_float(row["Max Response Time"]),
            }
            if row["Name"] == "Aggregated":
                aggregated = entry
            else:
                endpoints.append(entry)
    return {"aggregated": aggregated, "endpoints": endpoints}


def run_locust_workload(
    *,
    locust_bin: str,
    user_class: str,
    users: int,
    spawn_rate: int,
    run_time: str,
    csv_prefix: Path,
    server_proc: psutil.Process,
    extra_env: dict[str, str] | None = None,
) -> dict:
    peak_rss_mb = server_proc.memory_info().rss / (1024 * 1024)
    stop_event = threading.Event()

    def _sample_rss() -> None:
        nonlocal peak_rss_mb
        while not stop_event.is_set():
            try:
                rss = server_proc.memory_info().rss / (1024 * 1024)
                if rss > peak_rss_mb:
                    peak_rss_mb = rss
            except psutil.Error:
                break
            stop_event.wait(0.15)

    sampler = threading.Thread(target=_sample_rss, daemon=True)
    sampler.start()

    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)

    cmd = [
        locust_bin,
        "-f",
        "backend/load_tests/locustfile.py",
        user_class,
        "--host",
        HOST,
        "--headless",
        "-u",
        str(users),
        "-r",
        str(spawn_rate),
        "-t",
        run_time,
        "--stop-timeout",
        "15",
        "--csv",
        str(csv_prefix),
        "--only-summary",
        "--loglevel",
        "ERROR",
    ]
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    stop_event.set()
    sampler.join(timeout=1.0)

    stats_csv = Path(f"{csv_prefix}_stats.csv")
    if not stats_csv.exists():
        raise RuntimeError(
            f"Locust did not produce {stats_csv}. returncode={proc.returncode}\n"
            f"stdout={proc.stdout}\nstderr={proc.stderr}"
        )

    parsed = parse_locust_stats_csv(stats_csv)
    parsed["config"] = {
        "user_class": user_class,
        "users": users,
        "spawn_rate": spawn_rate,
        "run_time": run_time,
    }
    parsed["server_peak_rss_mb"] = round(peak_rss_mb, 2)
    return parsed


def main() -> None:
    venv_bin = Path(sys.executable).parent
    uvicorn_bin = str(venv_bin / "uvicorn")
    locust_bin = str(venv_bin / "locust")

    with tempfile.TemporaryDirectory(prefix="bf_locust_") as tmpdir:
        tmp = Path(tmpdir)
        db_path = str(tmp / "loadtest.db")
        asyncio.run(seed_load_test_db(db_path))

        server_env = os.environ.copy()
        server_env["PYTHONPATH"] = "backend"
        server_env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"
        server_env["BONDFORGE_LOG_LEVEL"] = "WARNING"
        server_env["BONDFORGE_MAX_BATCH_SIZE"] = "10000"

        uvicorn_log = (tmp / "uvicorn.log").open("w", encoding="utf-8")
        server = subprocess.Popen(
            [
                uvicorn_bin,
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(PORT),
                "--log-level",
                "warning",
            ],
            env=server_env,
            stdout=subprocess.DEVNULL,
            stderr=uvicorn_log,
            text=True,
        )
        try:
            wait_for_health(HOST)
            ps_server = psutil.Process(server.pid)
            rss_idle_mb = round(ps_server.memory_info().rss / (1024 * 1024), 2)

            mixed = run_locust_workload(
                locust_bin=locust_bin,
                user_class="BondForgeApiUser",
                users=20,
                spawn_rate=10,
                run_time="15s",
                csv_prefix=tmp / "mixed",
                server_proc=ps_server,
                extra_env={"BONDFORGE_LOAD_BATCH_MODE": "VECTORIZED_NUMPY"},
            )

            heavy_batch = run_locust_workload(
                locust_bin=locust_bin,
                user_class="BondForgeHeavyBatchUser",
                users=4,
                spawn_rate=4,
                run_time="12s",
                csv_prefix=tmp / "heavy_batch",
                server_proc=ps_server,
                extra_env={"BONDFORGE_LOAD_BATCH_MODE": "VECTORIZED_NUMPY"},
            )

            output = {
                "server_idle_rss_mb": rss_idle_mb,
                "workload_mixed_20u_15s": mixed,
                "workload_heavy_batch_1000_4u_12s": heavy_batch,
            }
            print(json.dumps(output, indent=2))
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
            uvicorn_log.close()


if __name__ == "__main__":
    main()
