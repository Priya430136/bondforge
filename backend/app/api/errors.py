"""Global structured exception handlers for the BondForge FastAPI application."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import BondForgeError

logger = logging.getLogger(__name__)


def build_error_envelope(
    code: str,
    message: str,
    trace_id: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a consistent JSON error payload with trace correlation."""
    return {
        "error": {
            "code": code,
            "message": message,
            "trace_id": trace_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "details": details or {},
        }
    }


def register_exception_handlers(app: FastAPI) -> None:
    """Attach structured exception handlers to the FastAPI instance."""

    @app.exception_handler(BondForgeError)
    async def handle_domain_error(request: Request, exc: BondForgeError) -> JSONResponse:
        trace_id = getattr(request.state, "trace_id", "unknown")
        logger.warning(
            "Domain error: %s",
            exc.message,
            extra={
                "trace_id": trace_id,
                "error_code": exc.error_code,
                "status_code": exc.status_code,
                "path": request.url.path,
            },
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=build_error_envelope(exc.error_code, exc.message, trace_id, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        trace_id = getattr(request.state, "trace_id", "unknown")
        field_errors = [
            {
                "loc": ".".join(str(x) for x in err.get("loc", [])),
                "msg": err.get("msg", "Invalid value"),
                "type": err.get("type", "value_error"),
            }
            for err in exc.errors()
        ]
        logger.info(
            "Request validation failed with %d error(s)",
            len(field_errors),
            extra={
                "trace_id": trace_id,
                "error_code": "REQUEST_VALIDATION_ERROR",
                "status_code": 422,
                "path": request.url.path,
            },
        )
        return JSONResponse(
            status_code=422,
            content=build_error_envelope(
                "REQUEST_VALIDATION_ERROR",
                "Input payload failed schema validation.",
                trace_id,
                {"field_errors": field_errors},
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        trace_id = getattr(request.state, "trace_id", "unknown")
        code = f"HTTP_{exc.status_code}"
        detail_msg = exc.detail if isinstance(exc.detail, str) else "HTTP request error."
        return JSONResponse(
            status_code=exc.status_code,
            content=build_error_envelope(code, detail_msg, trace_id, {}),
        )

    @app.exception_handler(OperationalError)
    async def handle_db_operational_error(request: Request, exc: OperationalError) -> JSONResponse:
        trace_id = getattr(request.state, "trace_id", "unknown")
        logger.error(
            "Database operational failure",
            exc_info=exc,
            extra={
                "trace_id": trace_id,
                "error_code": "DATABASE_UNAVAILABLE",
                "status_code": 503,
                "path": request.url.path,
            },
        )
        return JSONResponse(
            status_code=503,
            content=build_error_envelope(
                "DATABASE_UNAVAILABLE",
                "Database service is temporarily unavailable.",
                trace_id,
                {},
            ),
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_sqlalchemy_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        trace_id = getattr(request.state, "trace_id", "unknown")
        logger.error(
            "Database persistence error",
            exc_info=exc,
            extra={
                "trace_id": trace_id,
                "error_code": "DATABASE_ERROR",
                "status_code": 500,
                "path": request.url.path,
            },
        )
        return JSONResponse(
            status_code=500,
            content=build_error_envelope(
                "DATABASE_ERROR",
                "A database error occurred while processing the request.",
                trace_id,
                {},
            ),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        trace_id = getattr(request.state, "trace_id", "unknown")
        logger.exception(
            "Unhandled server exception",
            exc_info=exc,
            extra={
                "trace_id": trace_id,
                "error_code": "INTERNAL_SERVER_ERROR",
                "status_code": 500,
                "path": request.url.path,
            },
        )
        return JSONResponse(
            status_code=500,
            content=build_error_envelope(
                "INTERNAL_SERVER_ERROR",
                "An unexpected internal error occurred.",
                trace_id,
                {},
            ),
        )
