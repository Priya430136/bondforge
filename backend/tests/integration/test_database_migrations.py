from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from app.core.config import get_settings


def test_alembic_upgrade_from_empty_database_applies_schema_and_constraints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_path = tmp_path / "empty_database.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    get_settings.cache_clear()
    backend_root = Path(__file__).resolve().parents[2]
    alembic_config = Config(str(backend_root / "alembic.ini"))

    try:
        command.upgrade(alembic_config, "head")
    finally:
        get_settings.cache_clear()

    with sqlite3.connect(database_path) as connection:
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        assert revision == "0002_domain_constraints"

        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {
            "holiday_calendars",
            "calendar_holidays",
            "bonds",
            "market_snapshots",
            "yield_curve_points",
            "elasticity_configs",
            "valuation_runs",
            "valuation_cashflows",
        } <= tables

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO market_snapshots
                    (id, name, as_of_date, curve_type, interpolation_method, extrapolation_policy,
                     compounding_convention, day_count_convention, created_at)
                VALUES (?, 'Invalid curve', '2026-01-01', 'ZERO_CURVE', 'INVALID',
                        'REJECT', 'ANNUAL', 'ACT_365_FIXED', '2026-01-01T00:00:00')
                """,
                (str(uuid.uuid4()),),
            )
