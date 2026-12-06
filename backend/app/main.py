"""FastAPI application entrypoint with Swagger UI, structured logging, and async DB lifespan."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.errors import register_exception_handlers
from app.api.v1.routes import router as v1_router
from app.core.config import get_settings
from app.core.logging import configure_logging, request_trace_id_var
from app.core.metrics import metrics_store
from app.infrastructure.db.session import dispose_engine

logger = logging.getLogger(__name__)

OPENAPI_TAGS = [
    {
        "name": "Bonds",
        "description": "Register and query fixed-rate and zero-coupon bond term sheets stored in PostgreSQL.",
    },
    {
        "name": "Pricing",
        "description": "Deterministic single-bond valuation, fault-isolated batch pricing, and cash-flow schedules.",
    },
    {
        "name": "Analytics",
        "description": "Yield to Maturity solving, Duration & Convexity, parallel rate sensitivity, and configurable PED.",
    },
    {
        "name": "Market Data",
        "description": "Holiday calendars and zero-coupon yield-curve snapshots.",
    },
    {
        "name": "Audit",
        "description": "Persisted valuation audit trail and deterministic replay verification.",
    },
    {
        "name": "System",
        "description": "Liveness, readiness, and supported convention introspection.",
    },
]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Manage startup logging and graceful async database pool shutdown."""
    settings = get_settings()
    logger.info(
        "BondForge API starting up (env=%s, version=%s)",
        settings.env,
        settings.engine_version,
    )
    try:
        yield
    finally:
        await dispose_engine()
        logger.info("BondForge API shutdown complete.")


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application instance."""
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="BondForge — High-Precision Bond Pricing and Analytics Engine",
        version=settings.engine_version,
        description=(
            "Deterministic fixed-income valuation, cash-flow schedule generation, numerical YTM "
            "solving, duration/convexity risk metrics, interest-rate sensitivity analysis, "
            "fault-isolated batch pricing, and a strictly separated configurable Price Elasticity "
            "of Demand (PED) engine."
        ),
        openapi_tags=OPENAPI_TAGS,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url=f"{settings.api_v1_prefix}/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context_and_logging_middleware(request: Request, call_next) -> Response:
        trace_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.trace_id = trace_id
        token = request_trace_id_var.set(trace_id)
        t0 = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_trace_id_var.reset(token)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        response.headers["X-Request-ID"] = trace_id
        response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.3f}"
        response.headers["X-API-Version"] = "v1"

        metrics_store.record_request(
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=elapsed_ms,
        )

        logger.info(
            "%s %s -> %d",
            request.method,
            request.url.path,
            response.status_code,
            extra={
                "trace_id": trace_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": elapsed_ms,
            },
        )
        return response

    register_exception_handlers(app)
    app.include_router(v1_router)
    return app


app = create_app()
