"""Tracking: paper trades, imported EA journals, alerts and tracking runs (M8).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_VERSION_FK = ["strategy_versions.id"]


def upgrade() -> None:
    op.create_table(
        "tracking",
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("journal_stem", sa.String(96), nullable=False),
        sa.Column("added_by", sa.String(64), nullable=False),
        sa.Column("reason", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ["version_id"], _VERSION_FK, name="fk_tracking_version_id_strategy_versions"
        ),
        sa.PrimaryKeyConstraint("version_id", name="pk_tracking"),
    )
    op.create_table(
        "paper_trades",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("signal_time", sa.DateTime(), nullable=False),
        sa.Column("entry_time", sa.DateTime(), nullable=False),
        sa.Column("exit_time", sa.DateTime(), nullable=False),
        sa.Column("direction", sa.Integer(), nullable=False),
        sa.Column("lots", sa.Float(), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("exit_price", sa.Float(), nullable=False),
        sa.Column("sl", sa.Float(), nullable=False),
        sa.Column("tp", sa.Float(), nullable=True),
        sa.Column("exit_reason", sa.String(16), nullable=False),
        sa.Column("commission", sa.Float(), nullable=False),
        sa.Column("execution_cost", sa.Float(), nullable=False),
        sa.Column("swap", sa.Float(), nullable=False),
        sa.Column("net_pnl", sa.Float(), nullable=False),
        sa.Column("r_multiple", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(
            ["version_id"], _VERSION_FK, name="fk_paper_trades_version_id_strategy_versions"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_paper_trades"),
    )
    op.create_index("ix_paper_trades_version_id", "paper_trades", ["version_id"])
    op.create_table(
        "ea_journal",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("journal_stem", sa.String(96), nullable=False),
        sa.Column("line", sa.Integer(), nullable=False),
        sa.Column("time", sa.DateTime(), nullable=False),
        sa.Column("event", sa.String(32), nullable=False),
        sa.Column("direction", sa.Integer(), nullable=False),
        sa.Column("ticket", sa.Integer(), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("volume", sa.Float(), nullable=False),
        sa.Column("sl", sa.Float(), nullable=False),
        sa.Column("tp", sa.Float(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("detail", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_ea_journal"),
        sa.UniqueConstraint("journal_stem", "line", name="uq_ea_journal_journal_stem"),
    )
    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(8), nullable=False),
        sa.Column("key", sa.String(160), nullable=False),
        sa.Column("message", sa.String(), nullable=False),
        sa.Column("suggestion", sa.String(), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(), nullable=True),
        sa.Column("acknowledged_by", sa.String(64), nullable=True),
        sa.ForeignKeyConstraint(
            ["version_id"], _VERSION_FK, name="fk_alerts_version_id_strategy_versions"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_alerts"),
        sa.UniqueConstraint("key", name="uq_alerts_key"),
    )
    op.create_table(
        "tracking_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_tracking_runs"),
    )


def downgrade() -> None:
    op.drop_table("tracking_runs")
    op.drop_table("alerts")
    op.drop_table("ea_journal")
    op.drop_index("ix_paper_trades_version_id", table_name="paper_trades")
    op.drop_table("paper_trades")
    op.drop_table("tracking")
