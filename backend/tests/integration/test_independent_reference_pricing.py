"""Independent Decimal cash-flow references checked through the HTTP API.

Reference cash flows, accruals, and payment times are specified from contractual
dates/conventions in this module; no BondForge pricing/domain helper is imported.
The expected dirty price is the direct periodic present-value sum.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from decimal import Decimal, localcontext

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.infrastructure.db.models import Base
from app.infrastructure.db.session import get_db_session
from app.main import app

D = Decimal


@pytest_asyncio.fixture
async def api_client() -> AsyncIterator[AsyncClient]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


def _bond(frequency: int, coupon: str, dated: str, maturity: str, convention: str, **extra: object) -> dict:
    return {
        "name": "Independent Decimal reference",
        "currency": "INR",
        "face_value": "1000",
        "coupon_rate": coupon,
        "coupon_frequency": frequency,
        "issue_date": dated,
        "dated_date": dated,
        "maturity_date": maturity,
        "day_count_convention": convention,
        "compounding_convention": "PERIODIC",
        **extra,
    }


# Each flow is (payment date, independently derived amount, year time, stub, ex-div excluded).
# Values are intentionally explicit so a change to BondForge's schedule generator cannot
# silently change the reference data. Values are calculated from the dates and convention.
CASES = [
    pytest.param(
        _bond(2, "0.08", "2025-01-15", "2028-01-15", "ACT_ACT_ICMA"),
        "2026-04-15", "0.06", D("19.88950276243093922651933701657458563536"), 2,
        [("2026-07-15", "40", "0.2513812154696132596685082872928176795580", "REGULAR", False),
         ("2027-01-15", "40", "0.7513812154696132596685082872928176795580", "REGULAR", False),
         ("2027-07-15", "40", "1.251381215469613259668508287292817679558", "REGULAR", False),
         ("2028-01-15", "1040", "1.751381215469613259668508287292817679558", "REGULAR", False)],
        id="semiannual-between-coupons",
    ),
    pytest.param(
        _bond(2, "0.08", "2025-01-31", "2027-01-31", "ACT_365_FIXED"),
        "2025-04-30", "0.07", D("19.50684931506849315068493150684931506849"), 2,
        [("2025-07-31", "39.67123287671232876712328767123287671233", "0.2520547945205479452054794520547945205479", "REGULAR", False),
         ("2026-01-31", "40.32876712328767123287671232876712328767", "0.7561643835616438356164383561643835616438", "REGULAR", False),
         ("2026-07-31", "39.67123287671232876712328767123287671233", "1.252054794520547945205479452054794520548", "REGULAR", False),
         ("2027-01-31", "1040.328767123287671232876712328767123288", "1.756164383561643835616438356164383561644", "REGULAR", False)],
        id="act365-nonzero-accrual",
    ),
    pytest.param(
        _bond(2, "0.08", "2025-01-15", "2028-01-15", "ACT_ACT_ICMA"),
        "2026-01-15", "0.08", D("0"), 2,
        [("2026-07-15", "40", "0.5", "REGULAR", False),
         ("2027-01-15", "40", "1", "REGULAR", False),
         ("2027-07-15", "40", "1.5", "REGULAR", False),
         ("2028-01-15", "1040", "2", "REGULAR", False)],
        id="semiannual-par-on-coupon-date",
    ),
    pytest.param(
        _bond(4, "0.08", "2025-01-15", "2027-01-15", "ACT_ACT_ICMA"),
        "2026-03-15", "0.06", D("13.11111111111111111111111111111111111111"), 4,
        [("2026-04-15", "20", "0.08611111111111111111111111111111111111111", "REGULAR", False),
         ("2026-07-15", "20", "0.3361111111111111111111111111111111111111", "REGULAR", False),
         ("2026-10-15", "20", "0.5861111111111111111111111111111111111111", "REGULAR", False),
         ("2027-01-15", "1020", "0.8361111111111111111111111111111111111111", "REGULAR", False)],
        id="quarterly-coupons",
    ),
    pytest.param(
        _bond(2, "0.08", "2023-07-15", "2027-07-15", "ACT_ACT_ISDA"),
        "2024-02-29", "0.07", D("9.836065573770491803278688524590163934426"), 2,
        [("2024-07-15", "39.78142076502732240437158469945355191257", "0.3743169398907103825136612021857923497268", "REGULAR", False),
         ("2025-01-15", "40.22696310485231672159976176219976176220", "0.8771539786856127886321581613362394876112", "REGULAR", False),
         ("2025-07-15", "39.67123287671232876712328767123287671233", "1.373044389604255254925077260837131766734", "REGULAR", False),
         ("2026-01-15", "40.32876712328767123287671232876712328767", "1.877153978685612788632158161336239487611", "REGULAR", False),
         ("2026-07-15", "39.67123287671232876712328767123287671233", "2.373044389604255254925077260837131766734", "REGULAR", False),
         ("2027-01-15", "40.32876712328767123287671232876712328767", "2.877153978685612788632158161336239487611", "REGULAR", False),
         ("2027-07-15", "1039.671232876712328767123287671232876712", "3.373044389604255254925077260837131766734", "REGULAR", False)],
        id="act-act-isda-leap-year",
    ),
    pytest.param(
        _bond(2, "0.08", "2025-01-15", "2028-01-15", "THIRTY_360_US"),
        "2026-04-15", "0.075", D("20"), 2,
        [("2026-07-15", "40", "0.25", "REGULAR", False),
         ("2027-01-15", "40", "0.75", "REGULAR", False),
         ("2027-07-15", "40", "1.25", "REGULAR", False),
         ("2028-01-15", "1040", "1.75", "REGULAR", False)],
        id="thirty-360-us",
    ),
    pytest.param(
        _bond(2, "0.08", "2025-01-15", "2028-01-15", "ACT_ACT_ICMA", ex_dividend_days=10),
        "2026-07-03", "0.06", D("-2.651933701657458563535911602209944751381"), 2,
        [("2026-07-15", "40", "0.03314917127071823204419889502762430939227", "REGULAR", True),
         ("2027-01-15", "40", "0.5331491712707182320441988950276243093923", "REGULAR", False),
         ("2027-07-15", "40", "1.033149171270718232044198895027624309392", "REGULAR", False),
         ("2028-01-15", "1040", "1.533149171270718232044198895027624309392", "REGULAR", False)],
        id="ex-dividend-accrual-and-excluded-coupon",
    ),
    pytest.param(
        _bond(2, "0.06", "2025-01-15", "2027-02-15", "ACT_ACT_ICMA", first_coupon_date="2025-05-15", last_coupon_date="2026-11-15"),
        "2025-03-15", "0.055", D("9.779005524861878453038674033149171270718"), 2,
        [("2025-05-15", "19.88950276243093922651933701657458563536", "0.1685082872928176795580110497237569060773", "SHORT_FIRST", False),
         ("2025-11-15", "30", "0.6685082872928176795580110497237569060773", "REGULAR", False),
         ("2026-05-15", "30", "1.168508287292817679558011049723756906077", "REGULAR", False),
         ("2026-11-15", "30", "1.668508287292817679558011049723756906077", "REGULAR", False),
         ("2027-02-15", "1015.248618784530386740331491712707182320", "1.922651933701657458563535911602209944751", "SHORT_LAST", False)],
        id="short-first-and-last-coupon-stubs",
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("bond,settlement,yield_rate,expected_ai,frequency,reference_flows", CASES)
async def test_pricing_matches_independent_decimal_reference(
    api_client: AsyncClient,
    bond: dict,
    settlement: str,
    yield_rate: str,
    expected_ai: Decimal,
    frequency: int,
    reference_flows: list[tuple[str, str, str, str, bool]],
) -> None:
    with localcontext() as context:
        context.prec = 40
        base = D(1) + D(yield_rate) / D(frequency)
        expected_dirty = sum(
            (D(amount) * (-(D(frequency) * D(time_years) * base.ln())).exp()
             for _, amount, time_years, _, excluded in reference_flows if not excluded),
            D(0),
        )
        expected_clean = expected_dirty - expected_ai

    response = await api_client.post(
        "/api/v1/pricing/calculate",
        json={
            "bond": bond,
            "settlement_date": settlement,
            "flat_yield": yield_rate,
            "include_schedule": True,
            "persist": False,
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    tolerance = D("0.00000005")
    assert abs(D(result["dirty_price"]) - expected_dirty) <= tolerance
    assert abs(D(result["clean_price"]) - expected_clean) <= tolerance
    assert abs(D(result["accrued_interest"]) - expected_ai) <= tolerance

    actual_flows = result["cashflows"]
    expected_future = [flow for flow in reference_flows if flow[0] > settlement and not flow[4]]
    assert len(actual_flows) == len(expected_future)
    for actual, (payment_date, amount, time_years, stub, excluded) in zip(
        actual_flows, expected_future, strict=True
    ):
        assert actual["payment_date"] == payment_date
        assert abs(D(actual["total_cashflow"]) - D(amount)) <= tolerance
        assert abs(D(actual["time_to_payment_years"]) - D(time_years)) <= D("0.0000000001")
        assert actual["stub_type"] == stub
        assert actual["is_ex_dividend_excluded"] is excluded
