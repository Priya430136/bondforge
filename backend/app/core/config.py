"""Application configuration loaded exclusively from environment variables."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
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

    database_url: SecretStr = Field(
        default=SecretStr("postgresql+asyncpg://bondforge_user@localhost:5432/bondforge"),
        validation_alias="DATABASE_URL",
    )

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
