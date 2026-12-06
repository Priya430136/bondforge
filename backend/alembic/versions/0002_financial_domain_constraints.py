"""Add database checks that mirror validated financial-domain invariants.

Revision ID: 0002_financial_domain_constraints
Revises: 0001_initial_schema
"""
from __future__ import annotations

from alembic import op

revision = "0002_domain_constraints"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("bonds") as batch:
        batch.create_check_constraint("ck_bonds_zero_coupon_rate", "coupon_frequency != 0 OR coupon_rate = 0")
        batch.create_check_constraint("ck_bonds_dated_after_issue", "dated_date >= issue_date")
        batch.create_check_constraint(
            "ck_bonds_first_coupon_range",
            "first_coupon_date IS NULL OR "
            "(first_coupon_date > dated_date AND first_coupon_date <= maturity_date)",
        )
        batch.create_check_constraint(
            "ck_bonds_last_coupon_range",
            "last_coupon_date IS NULL OR "
            "(last_coupon_date > dated_date AND last_coupon_date < maturity_date)",
        )
        batch.create_check_constraint(
            "ck_bonds_coupon_date_order",
            "first_coupon_date IS NULL OR last_coupon_date IS NULL OR first_coupon_date <= last_coupon_date",
        )
        batch.create_check_constraint(
            "ck_bonds_day_count_valid",
            "day_count_convention IN "
            "('ACT_ACT_ICMA', 'ACT_ACT_ISDA', 'ACT_365_FIXED', 'ACT_360', 'THIRTY_360_US', 'THIRTY_E_360')",
        )
        batch.create_check_constraint(
            "ck_bonds_compounding_valid",
            "compounding_convention IN ('PERIODIC', 'ANNUAL', 'CONTINUOUS')",
        )
        batch.create_check_constraint(
            "ck_bonds_business_day_valid",
            "business_day_convention IN ('UNADJUSTED', 'FOLLOWING', 'MODIFIED_FOLLOWING', 'PRECEDING')",
        )
        batch.create_check_constraint(
            "ck_bonds_schedule_direction_valid",
            "schedule_direction IN ('BACKWARD_FROM_MATURITY', 'FORWARD_FROM_ISSUE')",
        )

    with op.batch_alter_table("market_snapshots") as batch:
        batch.create_check_constraint("ck_market_curve_type_valid", "curve_type IN ('ZERO_CURVE', 'PAR_CURVE')")
        batch.create_check_constraint(
            "ck_market_interpolation_valid",
            "interpolation_method IN ('LINEAR_ZERO', 'LOG_LINEAR_DF', 'CUBIC_SPLINE_ZERO')",
        )
        batch.create_check_constraint("ck_market_extrapolation_valid", "extrapolation_policy IN ('REJECT', 'FLAT')")
        batch.create_check_constraint(
            "ck_market_compounding_valid",
            "compounding_convention IN ('PERIODIC', 'ANNUAL', 'CONTINUOUS')",
        )
        batch.create_check_constraint(
            "ck_market_day_count_valid",
            "day_count_convention IN "
            "('ACT_ACT_ICMA', 'ACT_ACT_ISDA', 'ACT_365_FIXED', 'ACT_360', 'THIRTY_360_US', 'THIRTY_E_360')",
        )

    with op.batch_alter_table("valuation_runs") as batch:
        batch.create_check_constraint("ck_valuation_compute_time_nonneg", "compute_time_ms >= 0")

    with op.batch_alter_table("valuation_cashflows") as batch:
        batch.create_check_constraint("ck_cashflow_sequence_pos", "sequence_no > 0")
        batch.create_check_constraint("ck_cashflow_fraction_nonneg", "day_count_fraction >= 0")
        batch.create_check_constraint("ck_cashflow_coupon_nonneg", "coupon_amount >= 0")
        batch.create_check_constraint("ck_cashflow_principal_nonneg", "principal_amount >= 0")
        batch.create_check_constraint("ck_cashflow_total_nonneg", "total_cashflow >= 0")
        batch.create_check_constraint(
            "ck_cashflow_total_matches",
            "ABS(total_cashflow - (coupon_amount + principal_amount)) < 0.00000002",
        )
        batch.create_check_constraint(
            "ck_cashflow_discount_factor_nonneg",
            "discount_factor IS NULL OR discount_factor >= 0",
        )
        batch.create_check_constraint(
            "ck_cashflow_present_value_nonneg",
            "present_value IS NULL OR present_value >= 0",
        )


def downgrade() -> None:
    with op.batch_alter_table("valuation_cashflows") as batch:
        batch.drop_constraint("ck_cashflow_present_value_nonneg", type_="check")
        batch.drop_constraint("ck_cashflow_discount_factor_nonneg", type_="check")
        batch.drop_constraint("ck_cashflow_total_matches", type_="check")
        batch.drop_constraint("ck_cashflow_total_nonneg", type_="check")
        batch.drop_constraint("ck_cashflow_principal_nonneg", type_="check")
        batch.drop_constraint("ck_cashflow_coupon_nonneg", type_="check")
        batch.drop_constraint("ck_cashflow_fraction_nonneg", type_="check")
        batch.drop_constraint("ck_cashflow_sequence_pos", type_="check")

    with op.batch_alter_table("valuation_runs") as batch:
        batch.drop_constraint("ck_valuation_compute_time_nonneg", type_="check")

    with op.batch_alter_table("market_snapshots") as batch:
        batch.drop_constraint("ck_market_day_count_valid", type_="check")
        batch.drop_constraint("ck_market_compounding_valid", type_="check")
        batch.drop_constraint("ck_market_extrapolation_valid", type_="check")
        batch.drop_constraint("ck_market_interpolation_valid", type_="check")
        batch.drop_constraint("ck_market_curve_type_valid", type_="check")

    with op.batch_alter_table("bonds") as batch:
        batch.drop_constraint("ck_bonds_schedule_direction_valid", type_="check")
        batch.drop_constraint("ck_bonds_business_day_valid", type_="check")
        batch.drop_constraint("ck_bonds_compounding_valid", type_="check")
        batch.drop_constraint("ck_bonds_day_count_valid", type_="check")
        batch.drop_constraint("ck_bonds_coupon_date_order", type_="check")
        batch.drop_constraint("ck_bonds_last_coupon_range", type_="check")
        batch.drop_constraint("ck_bonds_first_coupon_range", type_="check")
        batch.drop_constraint("ck_bonds_dated_after_issue", type_="check")
        batch.drop_constraint("ck_bonds_zero_coupon_rate", type_="check")
