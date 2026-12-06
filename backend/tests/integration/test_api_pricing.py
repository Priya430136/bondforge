"""Category 5: Comprehensive FastAPI integration tests for all BondForge v1 endpoints.

Covers:
- Valid CRUD, pricing, batch, schedule, analytics, replay, health, readiness, and metrics flows
- Batch-vs-individual API equivalence in EXACT_DECIMAL and VECTORIZED_NUMPY modes
- Deterministic valuation audit replay verification
- Invalid requests: missing fields, malformed dates, domain errors, 404, 409, 422
- Database outage resilience (SQLAlchemy OperationalError -> 503 structured envelope, degraded health/ready)
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.endpoints import system as system_endpoint
from app.core.config import get_settings
from app.infrastructure.db.models import Base
from app.infrastructure.db.session import get_db_session
from app.main import app


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """Provide an AsyncClient wired to an isolated in-memory async SQLite database."""
    test_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async def _override_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_session
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.clear()
        await test_engine.dispose()


def _sample_bond_payload(isin: str | None = "IN0020250011") -> dict:
    return {
        "name": "7.50% Sovereign 2030",
        "isin": isin,
        "currency": "INR",
        "face_value": "1000",
        "coupon_rate": "0.075",
        "coupon_frequency": 2,
        "issue_date": "2025-01-15",
        "dated_date": "2025-01-15",
        "maturity_date": "2030-01-15",
        "day_count_convention": "ACT_ACT_ICMA",
        "compounding_convention": "PERIODIC",
    }


@pytest.mark.asyncio
async def test_health_conventions_and_metrics_endpoints(client: AsyncClient):
    res_health = await client.get("/api/v1/health")
    assert res_health.status_code == 200
    body = res_health.json()
    assert body["service"] == "bondforge-api"
    assert body["api_version"] == "v1"
    assert res_health.headers["X-API-Version"] == "v1"
    assert "X-Request-ID" in res_health.headers

    res_conv = await client.get("/api/v1/conventions")
    assert res_conv.status_code == 200
    assert "ACT_ACT_ICMA" in res_conv.json()["supported"]["day_count_conventions"]

    res_metrics = await client.get("/api/v1/metrics")
    assert res_metrics.status_code == 200
    m = res_metrics.json()
    assert "total_requests" in m
    assert "total_calculations" in m
    assert "avg_latency_ms" in m


@pytest.mark.asyncio
async def test_bond_registration_pagination_filtering_and_details(client: AsyncClient):
    res1 = await client.post("/api/v1/bonds", json=_sample_bond_payload("IN0020250011"))
    assert res1.status_code == 201
    bond1 = res1.json()
    assert bond1["isin"] == "IN0020250011"

    usd_payload = {**_sample_bond_payload("US912828YV68"), "currency": "USD", "day_count_convention": "THIRTY_360_US"}
    res2 = await client.post("/api/v1/bonds", json=usd_payload)
    assert res2.status_code == 201

    # Duplicate ISIN -> 409 Conflict
    dup = await client.post("/api/v1/bonds", json=_sample_bond_payload("IN0020250011"))
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "RESOURCE_CONFLICT"

    # Paginated list
    page1 = await client.get("/api/v1/bonds?limit=1&offset=0")
    assert page1.status_code == 200
    p1_data = page1.json()
    assert p1_data["pagination"]["total"] == 2
    assert p1_data["pagination"]["returned"] == 1
    assert p1_data["pagination"]["has_more"] is True

    # Currency & day-count filter
    filtered = await client.get("/api/v1/bonds?currency=USD&day_count_convention=THIRTY_360_US")
    assert filtered.status_code == 200
    assert filtered.json()["pagination"]["total"] == 1
    assert filtered.json()["items"][0]["isin"] == "US912828YV68"

    # Get by ID
    detail = await client.get(f"/api/v1/bonds/{bond1['id']}")
    assert detail.status_code == 200
    assert detail.json()["id"] == bond1["id"]

    # Missing ID -> 404
    missing = await client.get(f"/api/v1/bonds/{uuid.uuid4()}")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "RESOURCE_NOT_FOUND"

    # Invalid UUID path -> 422
    bad_uuid = await client.get("/api/v1/bonds/not-a-valid-uuid")
    assert bad_uuid.status_code == 422


@pytest.mark.asyncio
async def test_pricing_analytics_schedule_and_deterministic_replay(client: AsyncClient):
    bond_res = await client.post("/api/v1/bonds", json=_sample_bond_payload("IN0020250033"))
    bond_id = bond_res.json()["id"]

    # 1. POST /api/v1/pricing/calculate with audit persistence
    calc_res = await client.post(
        "/api/v1/pricing/calculate",
        json={
            "bond_id": bond_id,
            "settlement_date": "2026-01-15",
            "flat_yield": "0.075",
            "persist": True,
        },
    )
    assert calc_res.status_code == 200
    calc_data = calc_res.json()
    assert calc_data["clean_price"] == "1000.00000000"
    assert calc_data["accrued_interest"] == "0.00000000"
    assert calc_data["run_id"] is not None

    # Audit replay verifies deterministic reproduction
    replay_res = await client.post(f"/api/v1/valuations/{calc_data['run_id']}/replay")
    assert replay_res.status_code == 200
    replay_data = replay_res.json()
    assert replay_data["matches_original"] is True
    assert replay_data["field_diffs"] == {}

    # Valuations listing returns the persisted run
    runs_res = await client.get("/api/v1/valuations?limit=10&offset=0")
    assert runs_res.status_code == 200
    assert runs_res.json()["pagination"]["total"] >= 1

    # Schedule endpoint
    sched_res = await client.post(
        "/api/v1/pricing/schedule",
        json={"bond_id": bond_id, "settlement_date": "2026-01-15"},
    )
    assert sched_res.status_code == 200
    assert sched_res.json()["total_periods"] == 10

    # 2. POST /api/v1/analytics/yield
    ytm_res = await client.post(
        "/api/v1/analytics/yield",
        json={
            "bond_id": bond_id,
            "settlement_date": "2026-04-15",
            "target_price": "1015.50",
            "price_basis": "CLEAN",
        },
    )
    assert ytm_res.status_code == 200
    assert float(ytm_res.json()["ytm"]) < 0.075

    # 3. POST /api/v1/analytics/duration matches /pricing/calculate exactly
    calc_mid = await client.post(
        "/api/v1/pricing/calculate",
        json={"bond_id": bond_id, "settlement_date": "2026-04-15", "flat_yield": "0.070"},
    )
    dur_res = await client.post(
        "/api/v1/analytics/duration",
        json={"bond_id": bond_id, "settlement_date": "2026-04-15", "flat_yield": "0.070"},
    )
    assert dur_res.status_code == 200
    dur_data = dur_res.json()
    assert dur_data["modified_duration"] == calc_mid.json()["risk_metrics"]["modified_duration"]
    assert dur_data["convexity"] == calc_mid.json()["risk_metrics"]["convexity"]
    assert float(dur_data["macaulay_duration"]) > float(dur_data["modified_duration"]) > 0
    assert float(dur_data["dv01"]) > 0

    # 4. POST /api/v1/analytics/sensitivity
    sens_res = await client.post(
        "/api/v1/analytics/sensitivity",
        json={
            "bond_id": bond_id,
            "settlement_date": "2026-04-15",
            "base_yield": "0.070",
            "shock_bps": ["-100", "0", "100"],
        },
    )
    assert sens_res.status_code == 200
    assert len(sens_res.json()["scenarios"]) == 3

    # 5. POST /api/v1/analytics/elasticity
    elast_res = await client.post(
        "/api/v1/analytics/elasticity",
        json={
            "bond_id": bond_id,
            "settlement_date": "2026-04-15",
            "base_yield": "0.070",
            "shock_bps": ["-50", "0", "50"],
            "elasticity_spec": {
                "model_type": "CONSTANT_ELASTICITY",
                "price_basis": "CLEAN",
                "base_price": "1000",
                "base_quantity": "10000",
                "elasticity_coefficient": "-1.5",
            },
        },
    )
    assert elast_res.status_code == 200
    elast_data = elast_res.json()
    assert elast_data["is_calibrated_market_data"] is False
    assert len(elast_data["scenarios"]) == 3


@pytest.mark.asyncio
async def test_batch_pricing_parity_and_independent_fault_isolation(client: AsyncClient):
    bond_res = await client.post("/api/v1/bonds", json=_sample_bond_payload("IN0020250044"))
    registered_id = bond_res.json()["id"]

    # Price individually first
    indiv1 = (
        await client.post(
            "/api/v1/pricing/calculate",
            json={"bond_id": registered_id, "settlement_date": "2026-01-15", "flat_yield": "0.075"},
        )
    ).json()
    inline_bond = _sample_bond_payload("IN0020250066")
    indiv2 = (
        await client.post(
            "/api/v1/pricing/calculate",
            json={"bond": inline_bond, "settlement_date": "2026-04-15", "flat_yield": "0.068"},
        )
    ).json()

    batch_items = [
        {"item_id": "valid-registered", "bond_id": registered_id, "settlement_date": "2026-01-15", "flat_yield": "0.075"},
        {
            "item_id": "bad-schema-negative-face",
            "bond": {**_sample_bond_payload("IN0020250055"), "face_value": "-500"},
            "settlement_date": "2026-01-15",
            "flat_yield": "0.075",
        },
        {"item_id": "bad-matured-settlement", "bond_id": registered_id, "settlement_date": "2030-01-15", "flat_yield": "0.075"},
        {"item_id": "bad-missing-bond-id", "bond_id": str(uuid.uuid4()), "settlement_date": "2026-01-15", "flat_yield": "0.075"},
        {"item_id": "valid-inline", "bond": inline_bond, "settlement_date": "2026-04-15", "flat_yield": "0.068"},
    ]

    # Exact Decimal batch matches individual API calls bit-for-bit
    res_dec = await client.post(
        "/api/v1/pricing/batch",
        json={"execution_mode": "EXACT_DECIMAL", "items": batch_items},
    )
    assert res_dec.status_code == 200
    data_dec = res_dec.json()
    assert data_dec["summary"]["total"] == 5
    assert data_dec["summary"]["succeeded"] == 2
    assert data_dec["summary"]["failed"] == 3
    assert data_dec["results"][0]["clean_price"] == indiv1["clean_price"]
    assert data_dec["results"][0]["dirty_price"] == indiv1["dirty_price"]
    assert data_dec["results"][4]["clean_price"] == indiv2["clean_price"]
    assert data_dec["results"][4]["modified_duration"] == indiv2["risk_metrics"]["modified_duration"]
    assert data_dec["results"][1]["status"] == "INVALID_INPUT"
    assert data_dec["results"][2]["error"]["code"] == "INVALID_SETTLEMENT_DATE"
    assert data_dec["results"][3]["error"]["code"] == "RESOURCE_NOT_FOUND"

    # Vectorized NumPy batch matches individual API calls within tight float64 tolerance
    res_vec = await client.post(
        "/api/v1/pricing/batch",
        json={"execution_mode": "VECTORIZED_NUMPY", "items": batch_items},
    )
    assert res_vec.status_code == 200
    data_vec = res_vec.json()
    assert data_vec["summary"]["succeeded"] == 2
    assert abs(Decimal(data_vec["results"][4]["dirty_price"]) - Decimal(indiv2["dirty_price"])) < Decimal("1e-6")


@pytest.mark.asyncio
async def test_api_invalid_requests_missing_fields_dates_and_limits(client: AsyncClient):
    # 1. Missing required fields on bond registration -> 422
    r_missing = await client.post("/api/v1/bonds", json={"name": "Incomplete"})
    assert r_missing.status_code == 422
    assert r_missing.json()["error"]["code"] == "REQUEST_VALIDATION_ERROR"

    # 2. Invalid date format -> 422
    r_bad_date = await client.post(
        "/api/v1/bonds",
        json={**_sample_bond_payload(None), "maturity_date": "2030-02-30"},
    )
    assert r_bad_date.status_code == 422

    # 3. Maturity before dated_date -> 422
    r_rev_date = await client.post(
        "/api/v1/bonds",
        json={**_sample_bond_payload(None), "dated_date": "2030-01-15", "maturity_date": "2025-01-15"},
    )
    assert r_rev_date.status_code == 422

    # 4. Unsupported day-count convention -> 422
    r_bad_conv = await client.post(
        "/api/v1/bonds",
        json={**_sample_bond_payload(None), "day_count_convention": "BUS_252"},
    )
    assert r_bad_conv.status_code == 422

    # 5. Pricing request supplying neither bond nor bond_id -> 422
    r_no_bond = await client.post(
        "/api/v1/pricing/calculate",
        json={"settlement_date": "2026-01-15", "flat_yield": "0.07"},
    )
    assert r_no_bond.status_code == 422

    # 6. Pricing request supplying both bond and bond_id -> 422
    r_both = await client.post(
        "/api/v1/pricing/calculate",
        json={
            "bond": _sample_bond_payload(None),
            "bond_id": str(uuid.uuid4()),
            "settlement_date": "2026-01-15",
            "flat_yield": "0.07",
        },
    )
    assert r_both.status_code == 422

    # 7. Matured settlement date -> 422 INVALID_SETTLEMENT_DATE
    r_matured = await client.post(
        "/api/v1/pricing/calculate",
        json={
            "bond": _sample_bond_payload(None),
            "settlement_date": "2030-01-15",
            "flat_yield": "0.07",
        },
    )
    assert r_matured.status_code == 422
    assert r_matured.json()["error"]["code"] == "INVALID_SETTLEMENT_DATE"

    # 8. Negative yield when allow_negative_yields=False -> 422
    r_neg = await client.post(
        "/api/v1/pricing/calculate",
        json={
            "bond": _sample_bond_payload(None),
            "settlement_date": "2026-01-15",
            "flat_yield": "-0.01",
            "allow_negative_yields": False,
        },
    )
    assert r_neg.status_code == 422

    # 9. Malformed inline curve (duplicate tenors) -> 422
    r_curve = await client.post(
        "/api/v1/pricing/calculate",
        json={
            "bond": _sample_bond_payload(None),
            "settlement_date": "2026-01-15",
            "inline_curve": {
                "as_of_date": "2026-01-15",
                "points": [
                    {"tenor_years": "1.0", "rate": "0.05"},
                    {"tenor_years": "1.0", "rate": "0.06"},
                ],
            },
        },
    )
    assert r_curve.status_code == 422

    # 10. Batch exceeding configured max_batch_size -> 422 BATCH_LIMIT_EXCEEDED
    settings = get_settings()
    orig_max = settings.max_batch_size
    settings.max_batch_size = 2
    try:
        r_limit = await client.post(
            "/api/v1/pricing/batch",
            json={"items": [{"item_id": "1"}, {"item_id": "2"}, {"item_id": "3"}]},
        )
        assert r_limit.status_code == 422
        assert r_limit.json()["error"]["code"] == "BATCH_LIMIT_EXCEEDED"
    finally:
        settings.max_batch_size = orig_max


@pytest.mark.asyncio
async def test_database_failure_returns_503_without_leaking_credentials(monkeypatch: pytest.MonkeyPatch):
    """Simulate PostgreSQL outage in both request sessions and health/readiness probes."""

    class _BrokenSession:
        async def execute(self, *args, **kwargs):
            raise OperationalError(
                "SELECT 1",
                {},
                Exception("connection refused to postgres://secret_user:secret_pass@db:5432/bondforge"),
            )

        async def rollback(self):
            return None

    async def _broken_db_session():
        yield _BrokenSession()

    app.dependency_overrides[get_db_session] = _broken_db_session
    monkeypatch.setattr(system_endpoint, "check_database_health", AsyncMock(return_value=False))

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            # 1. GET /api/v1/bonds fails gracefully with 503 DATABASE_UNAVAILABLE and zero secret leakage
            res_bonds = await ac.get("/api/v1/bonds")
            assert res_bonds.status_code == 503
            err_body = res_bonds.json()
            assert err_body["error"]["code"] == "DATABASE_UNAVAILABLE"
            assert "secret_pass" not in res_bonds.text
            assert "secret_user" not in res_bonds.text

            # 2. GET /api/v1/health reports degraded status
            res_health = await ac.get("/api/v1/health")
            assert res_health.status_code == 200
            assert res_health.json()["status"] == "degraded"
            assert res_health.json()["database"] == "unavailable"

            # 3. GET /api/v1/ready returns 503 when DB is unavailable
            res_ready = await ac.get("/api/v1/ready")
            assert res_ready.status_code == 503
    finally:
        app.dependency_overrides.clear()
