"""Async SQLAlchemy 2.0 engine, session lifecycle, and health checks for PostgreSQL."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def _build_engine() -> AsyncEngine:
    """Create the async SQLAlchemy engine configured from environment variables."""
    settings = get_settings()
    url = settings.database_url_value

    kwargs: dict[str, object] = {
        "echo": settings.db_echo,
        "pool_pre_ping": True,
    }
    # SQLite (e.g. unit/integration tests with aiosqlite) does not accept pool_size/max_overflow
    if not url.startswith("sqlite"):
        kwargs["pool_size"] = settings.db_pool_size
        kwargs["max_overflow"] = settings.db_max_overflow
        kwargs["pool_timeout"] = settings.db_pool_timeout

    return create_async_engine(url, **kwargs)


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    """Return the lazily initialized async SQLAlchemy engine."""
    global _engine
    if _engine is None:
        _engine = _build_engine()
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the lazily initialized async SQLAlchemy session factory."""
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """Yield an async database session and roll back uncommitted work on error."""
    async with get_session_factory()() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def check_database_health() -> bool:
    """Execute a lightweight connectivity probe against PostgreSQL.

    Returns ``True`` if the database answers ``SELECT 1`` and ``False`` otherwise,
    never exposing connection URLs or credentials.
    """
    try:
        async with get_session_factory()() as session:
            await session.execute(text("SELECT 1"))
        return True
    except (SQLAlchemyError, OSError, ImportError, RuntimeError) as exc:
        logger.warning("Database health probe failed: %s", exc.__class__.__name__)
        return False


async def dispose_engine() -> None:
    """Gracefully close all pooled database connections on application shutdown."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
        logger.info("Async SQLAlchemy engine pool disposed.")
