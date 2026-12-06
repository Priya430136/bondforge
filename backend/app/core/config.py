"""Application configuration loaded exclusively from environment variables."""

from __future__ import annotations

from functools import lru_cache
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings for the BondForge FastAPI backend.

    Sensitive credentials such as ``database_url`` are stored as ``SecretStr``
    so they are automatically masked in repr/log output and never exposed in
    API responses.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="BONDFORGE_",
        extra="ignore",
    )

    env: str = Field(default="development")
    log_level: str = Field(default="INFO")
    engine_version: str = Field(default="1.0.0")
    api_v1_prefix: str = Field(default="/api/v1")

    database_url: SecretStr = Field(validation_alias="DATABASE_URL")

    cors_origins: str = Field(default="http://localhost:3000,http://localhost:5173")

    # Configurable pagination limits
    default_page_limit: int = Field(default=25, ge=1, le=500)
    max_page_limit: int = Field(default=200, ge=1, le=1000)

    # Configurable batch processing limits
    max_batch_size: int = Field(default=10000, ge=1, le=50000)
    batch_chunk_size: int = Field(default=1000, ge=1, le=5000)

    # SQLAlchemy async connection pool settings
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_max_overflow: int = Field(default=20, ge=0, le=100)
    db_pool_timeout: int = Field(default=30, ge=1, le=120)
    db_echo: bool = Field(default=False)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr, info: ValidationInfo) -> SecretStr:
        raw_url = value.get_secret_value()
        parsed = urlsplit(raw_url)
        if parsed.scheme == "postgresql+asyncpg":
            if not parsed.hostname or not parsed.username or not parsed.password:
                raise ValueError("DATABASE_URL must include a PostgreSQL host, username, and password.")
        elif parsed.scheme == "sqlite+aiosqlite":
            if not parsed.path:
                raise ValueError("DATABASE_URL must include a SQLite database path.")
            if info.data.get("env") != "test":
                raise ValueError("SQLite DATABASE_URL is permitted only when BONDFORGE_ENV=test.")
        else:
            raise ValueError("DATABASE_URL must use postgresql+asyncpg or sqlite+aiosqlite.")
        return value

    @property
    def database_url_value(self) -> str:
        """Return the raw SQLAlchemy connection URL for internal driver use only."""
        return self.database_url.get_secret_value()

    @property
    def cors_origin_list(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton settings instance."""
    return Settings()
