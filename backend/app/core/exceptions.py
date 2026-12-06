"""Structured domain and application exception hierarchy for BondForge."""

from __future__ import annotations

from typing import Any


class BondForgeError(Exception):
    """Base exception mapped to a deterministic JSON error envelope."""

    status_code: int = 400
    error_code: str = "BONDFORGE_ERROR"

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class InvalidTermSheetError(BondForgeError):
    status_code = 422
    error_code = "INVALID_TERM_SHEET"


class UnsupportedConventionError(BondForgeError):
    status_code = 422
    error_code = "UNSUPPORTED_CONVENTION"


class SettlementDateError(BondForgeError):
    status_code = 422
    error_code = "INVALID_SETTLEMENT_DATE"


class CurveExtrapolationError(BondForgeError):
    status_code = 422
    error_code = "CURVE_EXTRAPOLATION_ERROR"


class ElasticityDomainError(BondForgeError):
    status_code = 422
    error_code = "ELASTICITY_DOMAIN_ERROR"


class YieldConvergenceError(BondForgeError):
    status_code = 422
    error_code = "YIELD_CONVERGENCE_ERROR"


class BatchLimitExceededError(BondForgeError):
    status_code = 422
    error_code = "BATCH_LIMIT_EXCEEDED"


class PaginationError(BondForgeError):
    status_code = 422
    error_code = "INVALID_PAGINATION_PARAMETERS"


class ResourceNotFoundError(BondForgeError):
    status_code = 404
    error_code = "RESOURCE_NOT_FOUND"


class ConflictError(BondForgeError):
    status_code = 409
    error_code = "RESOURCE_CONFLICT"


class DatabaseUnavailableError(BondForgeError):
    status_code = 503
    error_code = "DATABASE_UNAVAILABLE"
