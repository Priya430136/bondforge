"""Locust load-testing suite for BondForge FastAPI endpoints.

Workloads:
- Single-bond pricing (POST /api/v1/pricing/calculate)
- Duration & convexity analytics (POST /api/v1/analytics/duration)
- Yield-to-maturity solver (POST /api/v1/analytics/yield)
- 100-bond and 1,000-bond batch pricing (POST /api/v1/pricing/batch)
- Paginated bond registry reads (GET /api/v1/bonds)

Run headless locally:
    locust -f backend/load_tests/locustfile.py --host http://127.0.0.1:8000 \
      --headless -u 25 -r 5 -t 20s --only-summary
"""

from __future__ import annotations

import os
import random

from locust import HttpUser, between, task


def _make_bond(idx: int) -> dict:
    years = 3 + (idx % 12)
    return {
        "name": f"LoadTest Bond {idx}",
        "currency": "INR",
        "face_value": "1000",
        "coupon_rate": f"{0.05 + (idx % 40) * 0.001:.4f}",
        "coupon_frequency": 2 if idx % 3 != 0 else 4,
        "issue_date": "2025-01-15",
        "dated_date": "2025-01-15",
        "maturity_date": f"{2025 + years}-01-15",
        "day_count_convention": "ACT_ACT_ICMA",
        "compounding_convention": "PERIODIC",
    }


BATCH_100_PAYLOAD = {
    "execution_mode": os.getenv("BONDFORGE_LOAD_BATCH_MODE", "VECTORIZED_NUMPY"),
    "items": [
        {
            "item_id": f"B100-{i}",
            "bond": _make_bond(i),
            "settlement_date": "2026-06-15",
            "flat_yield": f"{0.055 + (i % 35) * 0.001:.4f}",
        }
        for i in range(100)
    ],
}

BATCH_1000_PAYLOAD = {
    "execution_mode": os.getenv("BONDFORGE_LOAD_BATCH_MODE", "VECTORIZED_NUMPY"),
    "items": [
        {
            "item_id": f"B1000-{i}",
            "bond": _make_bond(i % 100),
            "settlement_date": "2026-06-15",
            "flat_yield": f"{0.055 + (i % 50) * 0.0008:.4f}",
        }
        for i in range(1000)
    ],
}


class BondForgeApiUser(HttpUser):
    """Simulates concurrent institutional fixed-income desk traffic."""

    wait_time = between(0.05, 0.2)

    def on_start(self) -> None:
        self.bond_ids: list[str] = []
        resp = self.client.get("/api/v1/bonds?limit=50&offset=0", name="GET /api/v1/bonds")
        if resp.status_code == 200:
            self.bond_ids = [b["id"] for b in resp.json().get("items", [])]

    @task(6)
    def price_single_bond(self) -> None:
        if self.bond_ids:
            payload = {
                "bond_id": random.choice(self.bond_ids),
                "settlement_date": "2026-06-15",
                "flat_yield": f"{0.055 + random.randint(0, 40) * 0.001:.4f}",
                "include_schedule": False,
                "persist": False,
            }
        else:
            payload = {
                "bond": _make_bond(random.randint(0, 49)),
                "settlement_date": "2026-06-15",
                "flat_yield": "0.0715",
                "include_schedule": False,
                "persist": False,
            }
        self.client.post("/api/v1/pricing/calculate", json=payload, name="POST /api/v1/pricing/calculate")

    @task(2)
    def calculate_duration(self) -> None:
        payload = {
            "bond": _make_bond(random.randint(0, 29)),
            "settlement_date": "2026-06-15",
            "flat_yield": "0.0700",
        }
        self.client.post("/api/v1/analytics/duration", json=payload, name="POST /api/v1/analytics/duration")

    @task(2)
    def solve_yield_to_maturity(self) -> None:
        payload = {
            "bond": _make_bond(random.randint(0, 29)),
            "settlement_date": "2026-06-15",
            "target_price": "1012.50",
            "price_basis": "CLEAN",
        }
        self.client.post("/api/v1/analytics/yield", json=payload, name="POST /api/v1/analytics/yield")

    @task(2)
    def list_registered_bonds(self) -> None:
        self.client.get("/api/v1/bonds?limit=25&offset=0", name="GET /api/v1/bonds")

    @task(1)
    def batch_price_100(self) -> None:
        self.client.post(
            "/api/v1/pricing/batch",
            json=BATCH_100_PAYLOAD,
            name="POST /api/v1/pricing/batch (100)",
        )


class BondForgeHeavyBatchUser(HttpUser):
    """Dedicated high-volume batch user testing 1,000-bond batch pricing under load."""

    wait_time = between(0.2, 0.5)

    @task(1)
    def batch_price_1000(self) -> None:
        self.client.post(
            "/api/v1/pricing/batch",
            json=BATCH_1000_PAYLOAD,
            name="POST /api/v1/pricing/batch (1000)",
        )
