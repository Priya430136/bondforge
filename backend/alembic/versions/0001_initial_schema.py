"""Initial BondForge PostgreSQL schema.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-05
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "holiday_calendars",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("code", sa.String(32), unique=True, nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("weekend_days", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "calendar_holidays",
        sa.Column("calendar_id", sa.UUID(), sa.ForeignKey("holiday_calendars.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("holiday_date", sa.Date(), primary_key=True),
        sa.Column("description", sa.String(128), nullable=True),
    )

    op.create_table(
        "bonds",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("isin", sa.String(12), unique=True, nullable=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("face_value", sa.Numeric(20, 6), nullable=False),
        sa.Column("redemption_value", sa.Numeric(20, 6), nullable=False),
        sa.Column("coupon_rate", sa.Numeric(12, 8), nullable=False),
        sa.Column("coupon_frequency", sa.SmallInteger(), nullable=False),
        sa.Column("issue_date", sa.Date(), nullable=False),
        sa.Column("dated_date", sa.Date(), nullable=False),
        sa.Column("first_coupon_date", sa.Date(), nullable=True),
        sa.Column("last_coupon_date", sa.Date(), nullable=True),
        sa.Column("maturity_date", sa.Date(), nullable=False),
        sa.Column("day_count_convention", sa.String(32), nullable=False),
        sa.Column("compounding_convention", sa.String(32), nullable=False),
        sa.Column("business_day_convention", sa.String(32), nullable=False),
        sa.Column("schedule_direction", sa.String(32), nullable=False),
        sa.Column("adjusted_accrual", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("end_of_month", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ex_dividend_days", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("calendar_id", sa.UUID(), sa.ForeignKey("holiday_calendars.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("face_value > 0", name="ck_bonds_face_value_pos"),
        sa.CheckConstraint("redemption_value > 0", name="ck_bonds_redemption_value_pos"),
        sa.CheckConstraint("coupon_rate >= 0", name="ck_bonds_coupon_rate_nonneg"),
        sa.CheckConstraint("coupon_frequency IN (0, 1, 2, 4, 12)", name="ck_bonds_frequency_valid"),
        sa.CheckConstraint("maturity_date > dated_date", name="ck_bonds_maturity_after_dated"),
        sa.CheckConstraint("ex_dividend_days >= 0", name="ck_bonds_ex_div_nonneg"),
    )
    op.create_index("idx_bonds_maturity_date", "bonds", ["maturity_date"])

    op.create_table(
        "market_snapshots",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("curve_type", sa.String(32), nullable=False),
        sa.Column("interpolation_method", sa.String(32), nullable=False),
        sa.Column("extrapolation_policy", sa.String(32), nullable=False),
        sa.Column("compounding_convention", sa.String(32), nullable=False),
        sa.Column("day_count_convention", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_market_snapshots_as_of_date", "market_snapshots", ["as_of_date"])

    op.create_table(
        "yield_curve_points",
        sa.Column("snapshot_id", sa.UUID(), sa.ForeignKey("market_snapshots.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("tenor_years", sa.Numeric(12, 6), primary_key=True),
        sa.Column("rate", sa.Numeric(12, 8), nullable=False),
        sa.CheckConstraint("tenor_years > 0", name="ck_curve_tenor_pos"),
    )

    op.create_table(
        "elasticity_configs",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("name", sa.String(128), unique=True, nullable=False),
        sa.Column("model_type", sa.String(32), nullable=False),
        sa.Column("price_basis", sa.String(16), nullable=False),
        sa.Column("base_price", sa.Numeric(20, 8), nullable=False),
        sa.Column("base_quantity", sa.Numeric(24, 6), nullable=False),
        sa.Column("elasticity_coefficient", sa.Numeric(14, 8), nullable=True),
        sa.Column("parameters_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("base_price > 0", name="ck_elast_base_price_pos"),
        sa.CheckConstraint("base_quantity >= 0", name="ck_elast_base_qty_nonneg"),
    )

    op.create_table(
        "valuation_runs",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("run_type", sa.String(32), nullable=False),
        sa.Column("bond_id", sa.UUID(), sa.ForeignKey("bonds.id"), nullable=True),
        sa.Column("market_snapshot_id", sa.UUID(), sa.ForeignKey("market_snapshots.id"), nullable=True),
        sa.Column("elasticity_config_id", sa.UUID(), sa.ForeignKey("elasticity_configs.id"), nullable=True),
        sa.Column("settlement_date", sa.Date(), nullable=False),
        sa.Column("engine_version", sa.String(32), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("input_payload", sa.JSON(), nullable=False),
        sa.Column("clean_price", sa.Numeric(20, 8), nullable=True),
        sa.Column("dirty_price", sa.Numeric(20, 8), nullable=True),
        sa.Column("accrued_interest", sa.Numeric(20, 8), nullable=True),
        sa.Column("ytm", sa.Numeric(14, 10), nullable=True),
        sa.Column("macaulay_duration", sa.Numeric(14, 8), nullable=True),
        sa.Column("modified_duration", sa.Numeric(14, 8), nullable=True),
        sa.Column("convexity", sa.Numeric(16, 8), nullable=True),
        sa.Column("dv01", sa.Numeric(20, 8), nullable=True),
        sa.Column("output_payload", sa.JSON(), nullable=False),
        sa.Column("compute_time_ms", sa.Numeric(12, 3), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_valuation_runs_created_at", "valuation_runs", ["created_at"])
    op.create_index("idx_valuation_runs_input_hash", "valuation_runs", ["input_hash"])
    op.create_index("idx_valuation_runs_bond_settlement", "valuation_runs", ["bond_id", "settlement_date"])

    op.create_table(
        "valuation_cashflows",
        sa.Column("run_id", sa.UUID(), sa.ForeignKey("valuation_runs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("sequence_no", sa.Integer(), primary_key=True),
        sa.Column("accrual_start_date", sa.Date(), nullable=False),
        sa.Column("accrual_end_date", sa.Date(), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("day_count_fraction", sa.Numeric(16, 10), nullable=False),
        sa.Column("coupon_amount", sa.Numeric(20, 8), nullable=False),
        sa.Column("principal_amount", sa.Numeric(20, 8), nullable=False),
        sa.Column("total_cashflow", sa.Numeric(20, 8), nullable=False),
        sa.Column("discount_factor", sa.Numeric(18, 12), nullable=True),
        sa.Column("present_value", sa.Numeric(20, 8), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("valuation_cashflows")
    op.drop_table("valuation_runs")
    op.drop_table("elasticity_configs")
    op.drop_table("yield_curve_points")
    op.drop_table("market_snapshots")
    op.drop_table("bonds")
    op.drop_table("calendar_holidays")
    op.drop_table("holiday_calendars")
