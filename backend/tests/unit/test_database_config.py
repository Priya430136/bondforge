from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(ValidationError, match="DATABASE_URL"):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    "database_url",
    [
        "postgresql+asyncpg://bondforge@localhost:5432/bondforge",
        "postgresql+asyncpg://:password@localhost:5432/bondforge",
        "postgresql+asyncpg://bondforge:@localhost:5432/bondforge",
    ],
)
def test_postgresql_database_url_rejects_missing_credentials(
    monkeypatch: pytest.MonkeyPatch,
    database_url: str,
) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)

    with pytest.raises(ValidationError, match="username, and password"):
        Settings(_env_file=None)


def test_postgresql_database_url_accepts_explicit_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://bondforge:secret@localhost:5432/bondforge")

    settings = Settings(_env_file=None)

    assert settings.database_url_value.endswith("@localhost:5432/bondforge")


def test_sqlite_database_url_is_restricted_to_test_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    monkeypatch.setenv("BONDFORGE_ENV", "development")

    with pytest.raises(ValidationError, match="only when BONDFORGE_ENV=test"):
        Settings(_env_file=None)
