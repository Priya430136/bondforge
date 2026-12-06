from __future__ import annotations

from locust import HttpUser, between, task


SAMPLE_BOND = {
    "name": "7.25% Corporate Bullet 2032",
    "currency": "INR",
    "face_value": "1000",
    "redemption_value": "1000",
    "coupon_rate": "0.0725",
    "coupon_frequency": 2,
    "issue_date": "2025-01-15",
    "dated_date": "2025-01-15",
    "maturity_date": "2032-01-15",
    "day_count_convention": "ACT_ACT_ICMA",
    "compounding_convention": "PERIODIC",
    "business_day_convention": "MODIFIED_FOLLOWING",
    "schedule_direction": "BACKWARD_FROM_MATURITY",
}


class BondForgeLoadUser(HttpUser):
    wait_time = between(0.1, 0.5)

    @task(4)
    def valuate_single_bond(self) -> None:
        self.client.post(
            "/api/v1/pricing/valuate",
            json={
                "bond": SAMPLE_BOND,
                "settlement_date": "2026-06-15",
                "flat_yield": "0.0765",
                "include_schedule": True,
                "persist": False,
            },
            name="/api/v1/pricing/valuate",
        )

    @task(2)
    def solve_ytm(self) -> None:
        self.client.post(
            "/api/v1/pricing/yield",
            json={
                "bond": SAMPLE_BOND,
                "settlement_date": "2026-06-15",
                "target_price": "982.45",
                "price_basis": "CLEAN",
                "persist": False,
            },
            name="/api/v1/pricing/yield",
        )

    @task(2)
    def rate_sensitivity_grid(self) -> None:
        self.client.post(
            "/api/v1/pricing/sensitivity",
            json={
                "bond": SAMPLE_BOND,
                "settlement_date": "2026-06-15",
                "base_yield": "0.0765",
                "shock_bps": ["-200", "-100", "-50", "-25", "0", "25", "50", "100", "200"],
                "persist": False,
            },
            name="/api/v1/pricing/sensitivity",
        )

    @task(1)
    def batch_vectorized_100(self) -> None:
        items = [
            {
                "bond": SAMPLE_BOND,
                "settlement_date": "2026-06-15",
                "flat_yield": f"{0.05 + (i * 0.0005):.4f}",
            }
            for i in range(100)
        ]
        self.client.post(
            "/api/v1/pricing/batch",
            json={"items": items, "execution_mode": "VECTORIZED_NUMPY"},
            name="/api/v1/pricing/batch[100-vectorized]",
        )
