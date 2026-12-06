"""Structured JSON logging with request trace correlation and secret redaction."""

from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

# Context variable populated per HTTP request by the FastAPI middleware.
request_trace_id_var: ContextVar[str | None] = ContextVar("request_trace_id", default=None)

# Redacts credentials embedded in connection URIs (e.g. postgresql+asyncpg://user:pass@host).
_URI_CREDENTIAL_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:/@\s]+:)([^@\s]+)(@)")


def redact_secrets(text: str) -> str:
    """Mask any embedded credentials inside URI strings before emitting logs."""
    return _URI_CREDENTIAL_RE.sub(r"\1***\3", text)


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with trace IDs and safe redaction."""

    _RESERVED_EXTRA_KEYS = (
        "method",
        "path",
        "status_code",
        "duration_ms",
        "error_code",
        "batch_total",
        "batch_succeeded",
        "batch_failed",
    )

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
        }

        trace_id = getattr(record, "trace_id", None) or request_trace_id_var.get()
        if trace_id:
            payload["trace_id"] = trace_id

        for key in self._RESERVED_EXTRA_KEYS:
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value

        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))

        return json.dumps(payload, ensure_ascii=True, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root and Uvicorn loggers to emit structured JSON."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())

    # Prevent SQLAlchemy or driver debug logs from leaking raw connection strings
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    logging.getLogger("asyncpg").setLevel(logging.WARNING)
