from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import InvalidTermSheetError
from app.domain.day_count import year_fraction
from app.domain.models import CouponFrequency, DayCountConvention


def test_act_365_fixed():
    days, dcf = year_fraction(date(2026, 1, 1), date(2026, 7, 2), DayCountConvention.ACT_365_FIXED)
    assert days == 182
    assert dcf == Decimal(182) / Decimal(365)


def test_act_360():
    days, dcf = year_fraction(date(2026, 1, 1), date(2026, 7, 1), DayCountConvention.ACT_360)
    assert days == 181
    assert dcf == Decimal(181) / Decimal(360)


def test_act_act_isda_across_leap_year():
    days, dcf = year_fraction(date(2024, 7, 1), date(2025, 7, 1), DayCountConvention.ACT_ACT_ISDA)
    expected = Decimal(184) / Decimal(366) + Decimal(181) / Decimal(365)
    assert days == 365
    assert abs(dcf - expected) < Decimal("1e-24")


def test_act_act_icma_full_period_equals_inverse_frequency():
    days, dcf = year_fraction(
        date(2026, 1, 15),
        date(2026, 7, 15),
        DayCountConvention.ACT_ACT_ICMA,
        frequency=CouponFrequency.SEMI_ANNUAL,
        ref_start=date(2026, 1, 15),
        ref_end=date(2026, 7, 15),
    )
    assert days == 181
    assert dcf == Decimal("0.5")


def test_thirty_360_us_vs_eurobond():
    d_us, dcf_us = year_fraction(date(2026, 1, 30), date(2026, 3, 31), DayCountConvention.THIRTY_360_US)
    d_eu, dcf_eu = year_fraction(date(2026, 1, 30), date(2026, 3, 31), DayCountConvention.THIRTY_E_360)
    assert d_us == 60
    assert d_eu == 60
    assert dcf_us == Decimal("60") / Decimal("360")
    assert dcf_eu == Decimal("60") / Decimal("360")

    d_us2, _ = year_fraction(date(2026, 1, 29), date(2026, 3, 31), DayCountConvention.THIRTY_360_US)
    d_eu2, _ = year_fraction(date(2026, 1, 29), date(2026, 3, 31), DayCountConvention.THIRTY_E_360)
    assert d_us2 == 62
    assert d_eu2 == 61


def test_end_before_start_raises():
    with pytest.raises(InvalidTermSheetError):
        year_fraction(date(2026, 6, 1), date(2026, 5, 1), DayCountConvention.ACT_365_FIXED)
