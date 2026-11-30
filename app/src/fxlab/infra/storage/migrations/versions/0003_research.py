"""Research: pair screenings, walk-forward studies and the holdout access log (M5).

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pair_screenings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_at", sa.DateTime(), nullable=False),
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("window_from", sa.DateTime(), nullable=False),
        sa.Column("window_to", sa.DateTime(), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("code_version", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["data_snapshots.id"],
            name="fk_pair_screenings_snapshot_id_data_snapshots",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_pair_screenings"),
    )
    op.create_table(
        "pair_screening_results",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("screening_id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("rejections", sa.JSON(), nullable=False),
        sa.Column("components", sa.JSON(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["screening_id"],
            ["pair_screenings.id"],
            name="fk_pair_screening_results_screening_id_pair_screenings",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_pair_screening_results"),
        sa.UniqueConstraint(
            "screening_id", "symbol", name="uq_pair_screening_results_screening_id"
        ),
    )
    op.create_table(
        "studies",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("strategy_family", sa.String(32), nullable=False),
        sa.Column("wf_config", sa.JSON(), nullable=False),
        sa.Column("search", sa.JSON(), nullable=False),
        sa.Column("backtest_config", sa.JSON(), nullable=False),
        sa.Column("n_trials", sa.Integer(), nullable=True),
        sa.Column("code_version", sa.String(64), nullable=False),
        sa.Column("holdout_from", sa.DateTime(), nullable=True),
        sa.Column("holdout_to", sa.DateTime(), nullable=True),
        sa.Column("final_params", sa.JSON(), nullable=True),
        sa.Column("final_score", sa.Float(), nullable=True),
        sa.Column("oos_metrics", sa.JSON(), nullable=True),
        sa.Column("summary", sa.JSON(), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ["snapshot_id"], ["data_snapshots.id"], name="fk_studies_snapshot_id_data_snapshots"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_studies"),
    )
    op.create_table(
        "wf_windows",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("study_id", sa.Integer(), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("is_from", sa.DateTime(), nullable=False),
        sa.Column("is_to", sa.DateTime(), nullable=False),
        sa.Column("oos_from", sa.DateTime(), nullable=False),
        sa.Column("oos_to", sa.DateTime(), nullable=False),
        sa.Column("best_params", sa.JSON(), nullable=True),
        sa.Column("is_score", sa.Float(), nullable=True),
        sa.Column("is_metrics", sa.JSON(), nullable=True),
        sa.Column("oos_metrics", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["study_id"], ["studies.id"], name="fk_wf_windows_study_id_studies"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_wf_windows"),
        sa.UniqueConstraint("study_id", "idx", name="uq_wf_windows_study_id"),
    )
    op.create_table(
        "holdout_access",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("candidate_hash", sa.String(64), nullable=False),
        sa.Column("study_id", sa.Integer(), nullable=False),
        sa.Column("accessed_at", sa.DateTime(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(
            ["study_id"], ["studies.id"], name="fk_holdout_access_study_id_studies"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_holdout_access"),
        sa.UniqueConstraint("candidate_hash", name="uq_holdout_access_candidate_hash"),
    )


def downgrade() -> None:
    op.drop_table("holdout_access")
    op.drop_table("wf_windows")
    op.drop_table("studies")
    op.drop_table("pair_screening_results")
    op.drop_table("pair_screenings")
