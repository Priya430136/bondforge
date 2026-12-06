"""Thread-safe in-memory runtime request and calculation telemetry for System Monitoring."""

from __future__ import annotations

from collections import Counter, deque
from datetime import datetime, timezone
from threading import Lock
from typing import Any


class RuntimeMetricsStore:
    """Captures real request latencies, calculation counts, and HTTP error statistics."""

    def __init__(self, max_recent: int = 200) -> None:
        self._lock = Lock()
        self._total_requests = 0
        self._total_errors = 0
        self._latencies: deque[float] = deque(maxlen=2000)
        self._recent_requests: deque[dict[str, Any]] = deque(maxlen=max_recent)
        self._calculations_by_type: Counter[str] = Counter()
        self._errors_by_status: Counter[str] = Counter()
        self._errors_by_code: Counter[str] = Counter()

    def record_request(
        self,
        *,
        method: str,
        path: str,
        status_code: int,
        duration_ms: float,
        error_code: str | None = None,
    ) -> None:
        if path.endswith("/metrics"):
            return
        with self._lock:
            self._total_requests += 1
            self._latencies.append(duration_ms)
            if status_code >= 400:
                self._total_errors += 1
                self._errors_by_status[str(status_code)] += 1
                if error_code:
                    self._errors_by_code[error_code] += 1

            calc_type = self._classify_calculation(method, path, status_code)
            if calc_type:
                self._calculations_by_type[calc_type] += 1

            self._recent_requests.appendleft(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "method": method,
                    "path": path,
                    "status_code": status_code,
                    "duration_ms": round(duration_ms, 3),
                    "error_code": error_code,
                }
            )

    @staticmethod
    def _classify_calculation(method: str, path: str, status_code: int) -> str | None:
        if method != "POST" or status_code >= 400:
            return None
        if path.endswith("/pricing/calculate") or path.endswith("/pricing/valuate"):
            return "valuation"
        if path.endswith("/pricing/batch"):
            return "batch_pricing"
        if path.endswith("/pricing/schedule"):
            return "schedule"
        if path.endswith("/analytics/yield") or path.endswith("/pricing/yield"):
            return "yield_solve"
        if path.endswith("/analytics/duration"):
            return "duration_convexity"
        if path.endswith("/analytics/sensitivity") or path.endswith("/pricing/sensitivity"):
            return "sensitivity"
        if path.endswith("/analytics/elasticity") or path.endswith("/pricing/elasticity"):
            return "elasticity"
        return None

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            lat_list = list(self._latencies)
            if lat_list:
                sorted_lats = sorted(lat_list)
                avg_ms = sum(sorted_lats) / len(sorted_lats)
                p95_idx = min(len(sorted_lats) - 1, int(len(sorted_lats) * 0.95))
                p95_ms = sorted_lats[p95_idx]
                max_ms = sorted_lats[-1]
            else:
                avg_ms = 0.0
                p95_ms = 0.0
                max_ms = 0.0

            total_calcs = sum(self._calculations_by_type.values())
            error_rate = (self._total_errors / self._total_requests) if self._total_requests > 0 else 0.0

            return {
                "total_requests": self._total_requests,
                "total_calculations": total_calcs,
                "total_errors": self._total_errors,
                "error_rate": round(error_rate, 6),
                "avg_latency_ms": round(avg_ms, 3),
                "p95_latency_ms": round(p95_ms, 3),
                "max_latency_ms": round(max_ms, 3),
                "calculations_by_type": dict(self._calculations_by_type),
                "errors_by_status": dict(self._errors_by_status),
                "errors_by_code": dict(self._errors_by_code),
                "recent_requests": list(self._recent_requests)[:40],
            }


metrics_store = RuntimeMetricsStore()
