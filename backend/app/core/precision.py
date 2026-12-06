from __future__ import annotations

from contextlib import contextmanager
from decimal import (
    Context,
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    localcontext,
)
from enum import StrEnum
from typing import Iterator


DECIMAL_PRECISION = 28


class RoundingMode(StrEnum):
    HALF_EVEN = "ROUND_HALF_EVEN"
    HALF_UP = "ROUND_HALF_UP"


_ROUNDING_MAP: dict[RoundingMode, str] = {
    RoundingMode.HALF_EVEN: ROUND_HALF_EVEN,
    RoundingMode.HALF_UP: ROUND_HALF_UP,
}


def build_decimal_context(rounding: RoundingMode = RoundingMode.HALF_EVEN) -> Context:
    return Context(
        prec=DECIMAL_PRECISION,
        rounding=_ROUNDING_MAP[rounding],
        traps=[InvalidOperation, DivisionByZero, Overflow],
    )


@contextmanager
def financial_context(rounding: RoundingMode = RoundingMode.HALF_EVEN) -> Iterator[Context]:
    ctx = build_decimal_context(rounding)
    with localcontext(ctx) as active_ctx:
        yield active_ctx


def quantize_decimal(
    value: Decimal,
    places: int = 8,
    rounding: RoundingMode = RoundingMode.HALF_EVEN,
) -> Decimal:
    if places < 0 or places > 14:
        raise ValueError("Decimal quantization places must be between 0 and 14.")
    exponent = Decimal(10) ** (-places)
    return value.quantize(exponent, rounding=_ROUNDING_MAP[rounding])


def to_decimal(value: Decimal | int | str) -> Decimal:
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Non-finite Decimal values are not permitted.")
        return value
    if isinstance(value, bool):
        raise ValueError("Boolean is not a valid financial numeric value.")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise ValueError("Empty string cannot be converted to Decimal.")
        parsed = Decimal(stripped)
        if not parsed.is_finite():
            raise ValueError("Non-finite Decimal values are not permitted.")
        return parsed
    raise TypeError(f"Unsupported type for exact Decimal conversion: {type(value).__name__}")
