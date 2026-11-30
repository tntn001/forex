"""Market data: symbol terms history, snapshots, quality reports, spread profiles (M1).

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "symbols",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("valid_from", sa.DateTime(), nullable=False),
        sa.Column("digits", sa.Integer(), nullable=False),
        sa.Column("point", sa.Float(), nullable=False),
        sa.Column("contract_size", sa.Float(), nullable=False),
        sa.Column("tick_value", sa.Float(), nullable=False),
        sa.Column("tick_size", sa.Float(), nullable=False),
        sa.Column("volume_min", sa.Float(), nullable=False),
        sa.Column("volume_max", sa.Float(), nullable=False),
        sa.Column("volume_step", sa.Float(), nullable=False),
        sa.Column("stops_level", sa.Integer(), nullable=False),
        sa.Column("freeze_level", sa.Integer(), nullable=False),
        sa.Column("swap_long", sa.Float(), nullable=False),
        sa.Column("swap_short", sa.Float(), nullable=False),
        sa.Column("swap_mode", sa.Integer(), nullable=False),
        sa.Column("swap_rollover3days", sa.Integer(), nullable=False),
        sa.Column("currency_base", sa.String(8), nullable=False),
        sa.Column("currency_profit", sa.String(8), nullable=False),
        sa.Column("currency_margin", sa.String(8), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_symbols"),
    )
    op.create_index("ix_symbols_symbol_valid_from", "symbols", ["symbol", "valid_from"])

    op.create_table(
        "data_snapshots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("symbols", sa.JSON(), nullable=False),
        sa.Column("from_utc", sa.DateTime(), nullable=False),
        sa.Column("to_utc", sa.DateTime(), nullable=False),
        sa.Column("bars", sa.Integer(), nullable=False),
        sa.Column("location", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("code_version", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_data_snapshots"),
        sa.UniqueConstraint("content_hash", name="uq_data_snapshots_content_hash"),
    )

    op.create_table(
        "data_quality_reports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("bars", sa.Integer(), nullable=False),
        sa.Column("missing_bars", sa.Integer(), nullable=False),
        sa.Column("holiday_bars", sa.Integer(), nullable=False),
        sa.Column("duplicate_bars", sa.Integer(), nullable=False),
        sa.Column("invalid_ohlc", sa.Integer(), nullable=False),
        sa.Column("price_jumps", sa.Integer(), nullable=False),
        sa.Column("weekend_gaps", sa.Integer(), nullable=False),
        sa.Column("weekend_gap_max_pips", sa.Float(), nullable=False),
        sa.Column("weekend_gap_p95_pips", sa.Float(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["data_snapshots.id"],
            name="fk_data_quality_reports_snapshot_id_data_snapshots",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_data_quality_reports"),
        sa.UniqueConstraint("snapshot_id", "symbol", name="uq_data_quality_reports_snapshot_id"),
    )

    op.create_table(
        "spread_profiles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("computed_at", sa.DateTime(), nullable=False),
        sa.Column("from_utc", sa.DateTime(), nullable=False),
        sa.Column("to_utc", sa.DateTime(), nullable=False),
        sa.Column("hour_utc", sa.Integer(), nullable=False),
        sa.Column("ticks", sa.Integer(), nullable=False),
        sa.Column("mean_points", sa.Float(), nullable=False),
        sa.Column("median_points", sa.Float(), nullable=False),
        sa.Column("p90_points", sa.Float(), nullable=False),
        sa.Column("p99_points", sa.Float(), nullable=False),
        sa.Column("max_points", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_spread_profiles"),
    )
    op.create_index(
        "ix_spread_profiles_symbol_computed_at", "spread_profiles", ["symbol", "computed_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_spread_profiles_symbol_computed_at", table_name="spread_profiles")
    op.drop_table("spread_profiles")
    op.drop_table("data_quality_reports")
    op.drop_table("data_snapshots")
    op.drop_index("ix_symbols_symbol_valid_from", table_name="symbols")
    op.drop_table("symbols")
