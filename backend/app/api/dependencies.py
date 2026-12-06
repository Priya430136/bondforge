"""Shared FastAPI dependencies for pagination, repositories, and application services."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import PaginationError
from app.infrastructure.db.repositories import BondForgeRepository
from app.infrastructure.db.session import get_db_session


@dataclass(frozen=True, slots=True)
class PaginationParams:
    """Validated offset/limit pagination parameters enforced against server config."""

    limit: int
    offset: int


def get_pagination_params(
    limit: int | None = Query(
        default=None,
        ge=1,
        description="Maximum number of records to return (bounded by BONDFORGE_MAX_PAGE_LIMIT).",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Zero-based record offset for pagination.",
    ),
    settings: Settings = Depends(get_settings),
) -> PaginationParams:
    """Resolve and validate pagination limits against configurable Settings ceilings."""
    resolved_limit = settings.default_page_limit if limit is None else limit
    if resolved_limit > settings.max_page_limit:
        raise PaginationError(
            f"Requested page limit ({resolved_limit}) exceeds configured maximum ({settings.max_page_limit}).",
            details={
                "requested_limit": resolved_limit,
                "max_page_limit": settings.max_page_limit,
            },
        )
    return PaginationParams(limit=resolved_limit, offset=offset)


def get_repository(
    session: AsyncSession = Depends(get_db_session),
) -> BondForgeRepository:
    """Provide a request-scoped transactional repository."""
    return BondForgeRepository(session)
