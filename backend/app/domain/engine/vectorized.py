from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache

import numpy as np

from app.domain.accrued_interest import compute_accrued_interest
from app.domain.cashflows import compute_remaining_cashflow_times
from app.domain.models import BondSpec, CompoundingConvention
from app.domain.validation import (
    compounding_frequency_divisor,
    validate_bond_term_sheet,
    validate_settlement_date,
    validate_yield_domain,
)

_DEFAULT_CHUNK_SIZE = 1024

# Batch-service parity limits: abs(error) <= max(1e-7, 1e-10 * max(abs(reference), abs(candidate))).
VECTOR_PARITY_ABSOLUTE_TOLERANCE = Decimal("1e-7")
VECTOR_PARITY_RELATIVE_TOLERANCE = Decimal("1e-10")


@dataclass(frozen=True, slots=True)
class VectorizedValuationItem:
    index: int
    dirty_price: float
    clean_price: float
    accrued_interest: float
    macaulay_duration: float
    modified_duration: float
    convexity: float
    dv01: float


@lru_cache(maxsize=4096)
def _extract_vectorized_bond_arrays(
    bond: BondSpec,
    settlement_date: date,
) -> tuple[np.ndarray, np.ndarray, float, float, bool]:
    """Extract read-only float64 cash-flow & time arrays for an immutable (BondSpec, date)."""
    accrued = float(compute_accrued_interest(bond, settlement_date))
    cf_times = compute_remaining_cashflow_times(bond, settlement_date)
    cfs = np.fromiter((float(cf.total_cashflow) for cf, _ in cf_times), dtype=np.float64, count=len(cf_times))
    times = np.fromiter((float(t) for _, t in cf_times), dtype=np.float64, count=len(cf_times))
    cfs.setflags(write=False)
    times.setflags(write=False)
    is_cont = bond.compounding_convention == CompoundingConvention.CONTINUOUS
    freq = float(compounding_frequency_divisor(bond.coupon_frequency, bond.compounding_convention) or 1)
    return cfs, times, accrued, freq, is_cont


def _price_chunk_vectorized(
    chunk: list[tuple[BondSpec, date, Decimal]],
    *,
    start_index: int,
    validated: bool,
) -> list[VectorizedValuationItem]:
    n_bonds = len(chunk)
    extracted: list[tuple[np.ndarray, np.ndarray, float, float, bool]] = []
    max_cfs = 0

    for bond, settlement_date, yld in chunk:
        if not validated:
            validate_bond_term_sheet(bond)
            validate_settlement_date(bond, settlement_date)
            validate_yield_domain(yld, bond.compounding_convention, bond.coupon_frequency)
        data = _extract_vectorized_bond_arrays(bond, settlement_date)
        k = data[0].shape[0]
        if k > max_cfs:
            max_cfs = k
        extracted.append(data)

    cf_mat = np.zeros((n_bonds, max_cfs), dtype=np.float64)
    t_mat = np.zeros((n_bonds, max_cfs), dtype=np.float64)
    mask = np.zeros((n_bonds, max_cfs), dtype=np.float64)
    yields = np.fromiter((float(y) for _, _, y in chunk), dtype=np.float64, count=n_bonds)[:, None]
    accrued_arr = np.empty(n_bonds, dtype=np.float64)
    freq_arr = np.empty((n_bonds, 1), dtype=np.float64)
    cont_mask = np.empty((n_bonds, 1), dtype=bool)

    for i, (cfs, times, accrued, freq, is_cont) in enumerate(extracted):
        k = cfs.shape[0]
        cf_mat[i, :k] = cfs
        t_mat[i, :k] = times
        mask[i, :k] = 1.0
        accrued_arr[i] = accrued
        freq_arr[i, 0] = freq
        cont_mask[i, 0] = is_cont

    has_cont = bool(np.any(cont_mask))
    all_cont = bool(np.all(cont_mask))

    if all_cont:
        df = np.exp(-yields * t_mat) * mask
        d1 = -t_mat * df
        d2 = (t_mat * t_mat) * df
    elif not has_cont:
        base = 1.0 + yields / freq_arr
        inv_base = 1.0 / base
        df = np.exp((-freq_arr * np.log(base)) * t_mat) * mask
        d1 = -t_mat * df * inv_base
        d2 = t_mat * (t_mat + 1.0 / freq_arr) * df * (inv_base * inv_base)
    else:
        df_cont = np.exp(-yields * t_mat) * mask
        d1_cont = -t_mat * df_cont
        d2_cont = (t_mat * t_mat) * df_cont

        safe_base = np.where(cont_mask, 1.0, 1.0 + yields / freq_arr)
        inv_base = 1.0 / safe_base
        df_per = np.exp((-freq_arr * np.log(safe_base)) * t_mat) * mask
        d1_per = -t_mat * df_per * inv_base
        d2_per = t_mat * (t_mat + 1.0 / freq_arr) * df_per * (inv_base * inv_base)

        df = np.where(cont_mask, df_cont, df_per)
        d1 = np.where(cont_mask, d1_cont, d1_per)
        d2 = np.where(cont_mask, d2_cont, d2_per)

    pv_mat = cf_mat * df
    dirty = np.sum(pv_mat, axis=1)
    clean = dirty - accrued_arr
    dp_dy = np.sum(cf_mat * d1, axis=1)
    d2p_dy2 = np.sum(cf_mat * d2, axis=1)

    macaulay = np.sum(t_mat * pv_mat, axis=1) / dirty
    modified = -dp_dy / dirty
    convexity = d2p_dy2 / dirty
    dv01 = -dp_dy * 1e-4

    return [
        VectorizedValuationItem(
            index=start_index + i,
            dirty_price=float(dirty[i]),
            clean_price=float(clean[i]),
            accrued_interest=float(accrued_arr[i]),
            macaulay_duration=float(macaulay[i]),
            modified_duration=float(modified[i]),
            convexity=float(convexity[i]),
            dv01=float(dv01[i]),
        )
        for i in range(n_bonds)
    ]


def price_batch_vectorized(
    items: list[tuple[BondSpec, date, Decimal]],
    *,
    chunk_size: int = _DEFAULT_CHUNK_SIZE,
    _validated: bool = False,
) -> list[VectorizedValuationItem]:
    """
    High-throughput NumPy float64 vectorized bond pricer for homogeneous/padded
    cash-flow matrices. Processes large batches in memory-bounded chunks to keep
    peak heap usage low. Its float64 outputs are approximate and must be checked
    against the authoritative Decimal engine before use in financial responses.
    """
    if not items:
        return []

    if len(items) <= chunk_size:
        return _price_chunk_vectorized(items, start_index=0, validated=_validated)

    results: list[VectorizedValuationItem] = []
    for start in range(0, len(items), chunk_size):
        results.extend(
            _price_chunk_vectorized(
                items[start : start + chunk_size],
                start_index=start,
                validated=_validated,
            )
        )
    return results


def clear_vectorized_cache() -> None:
    """Clear the bounded vectorized bond-array LRU cache."""
    _extract_vectorized_bond_arrays.cache_clear()
