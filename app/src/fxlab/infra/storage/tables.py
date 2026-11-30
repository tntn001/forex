"""SQLite tables (section 7.2). Every schema change also needs a migration."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Dialect,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    TypeDecorator,
    UniqueConstraint,
)

from fxlab.infra.storage.db import metadata


class UtcDateTime(TypeDecorator[datetime]):
    """Stores aware datetimes as naive UTC; returns them as aware UTC (NFR-11)."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError(f"naive datetime {value!r} cannot be stored; use UTC")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: Any, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        assert isinstance(value, datetime)  # noqa: S101
        return value.replace(tzinfo=UTC)


symbols = Table(
    "symbols",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("symbol", String(32), nullable=False),
    Column("valid_from", UtcDateTime, nullable=False),
    Column("digits", Integer, nullable=False),
    Column("point", Float, nullable=False),
    Column("contract_size", Float, nullable=False),
    Column("tick_value", Float, nullable=False),
    Column("tick_size", Float, nullable=False),
    Column("volume_min", Float, nullable=False),
    Column("volume_max", Float, nullable=False),
    Column("volume_step", Float, nullable=False),
    Column("stops_level", Integer, nullable=False),
    Column("freeze_level", Integer, nullable=False),
    Column("swap_long", Float, nullable=False),
    Column("swap_short", Float, nullable=False),
    Column("swap_mode", Integer, nullable=False),
    Column("swap_rollover3days", Integer, nullable=False),
    Column("currency_base", String(8), nullable=False),
    Column("currency_profit", String(8), nullable=False),
    Column("currency_margin", String(8), nullable=False),
    Index("ix_symbols_symbol_valid_from", "symbol", "valid_from"),
)

data_snapshots = Table(
    "data_snapshots",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("content_hash", String(64), nullable=False, unique=True),
    Column("symbols", JSON, nullable=False),
    Column("from_utc", UtcDateTime, nullable=False),
    Column("to_utc", UtcDateTime, nullable=False),
    Column("bars", Integer, nullable=False),
    Column("location", String, nullable=False),
    Column("created_at", UtcDateTime, nullable=False),
    Column("code_version", String(64), nullable=False),
)

data_quality_reports = Table(
    "data_quality_reports",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("snapshot_id", Integer, ForeignKey("data_snapshots.id"), nullable=False),
    Column("symbol", String(32), nullable=False),
    Column("bars", Integer, nullable=False),
    Column("missing_bars", Integer, nullable=False),
    Column("holiday_bars", Integer, nullable=False),
    Column("duplicate_bars", Integer, nullable=False),
    Column("invalid_ohlc", Integer, nullable=False),
    Column("price_jumps", Integer, nullable=False),
    Column("weekend_gaps", Integer, nullable=False),
    Column("weekend_gap_max_pips", Float, nullable=False),
    Column("weekend_gap_p95_pips", Float, nullable=False),
    Column("score", Float, nullable=False),
    Column("details", JSON, nullable=False),
    UniqueConstraint("snapshot_id", "symbol"),
)

spread_profiles = Table(
    "spread_profiles",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("symbol", String(32), nullable=False),
    Column("computed_at", UtcDateTime, nullable=False),
    Column("from_utc", UtcDateTime, nullable=False),
    Column("to_utc", UtcDateTime, nullable=False),
    Column("hour_utc", Integer, nullable=False),
    Column("ticks", Integer, nullable=False),
    Column("mean_points", Float, nullable=False),
    Column("median_points", Float, nullable=False),
    Column("p90_points", Float, nullable=False),
    Column("p99_points", Float, nullable=False),
    Column("max_points", Integer, nullable=False),
    Index("ix_spread_profiles_symbol_computed_at", "symbol", "computed_at"),
)

pair_screenings = Table(
    "pair_screenings",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("run_at", UtcDateTime, nullable=False),
    Column("snapshot_id", Integer, ForeignKey("data_snapshots.id"), nullable=False),
    Column("window_from", UtcDateTime, nullable=False),
    Column("window_to", UtcDateTime, nullable=False),
    Column("config", JSON, nullable=False),
    Column("code_version", String(64), nullable=False),
)

pair_screening_results = Table(
    "pair_screening_results",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("screening_id", Integer, ForeignKey("pair_screenings.id"), nullable=False),
    Column("symbol", String(32), nullable=False),
    Column("rank", Integer, nullable=False),
    Column("score", Float, nullable=False),
    Column("passed", Boolean, nullable=False),
    Column("rejections", JSON, nullable=False),
    Column("components", JSON, nullable=False),
    Column("metrics", JSON, nullable=False),
    UniqueConstraint("screening_id", "symbol"),
)

studies = Table(
    "studies",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("created_at", UtcDateTime, nullable=False),
    Column("finished_at", UtcDateTime),
    Column("status", String(16), nullable=False),  # running, completed, cancelled, failed
    Column("snapshot_id", Integer, ForeignKey("data_snapshots.id"), nullable=False),
    Column("symbol", String(32), nullable=False),
    Column("strategy_family", String(32), nullable=False),
    Column("wf_config", JSON, nullable=False),
    Column("search", JSON, nullable=False),
    Column("backtest_config", JSON, nullable=False),
    Column("n_trials", Integer),
    Column("code_version", String(64), nullable=False),
    Column("holdout_from", UtcDateTime),
    Column("holdout_to", UtcDateTime),
    Column("final_params", JSON),
    Column("final_score", Float),
    Column("oos_metrics", JSON),
    Column("summary", JSON),
    Column("error", String),
)

wf_windows = Table(
    "wf_windows",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("study_id", Integer, ForeignKey("studies.id"), nullable=False),
    Column("idx", Integer, nullable=False),
    Column("is_from", UtcDateTime, nullable=False),
    Column("is_to", UtcDateTime, nullable=False),
    Column("oos_from", UtcDateTime, nullable=False),
    Column("oos_to", UtcDateTime, nullable=False),
    Column("best_params", JSON),
    Column("is_score", Float),
    Column("is_metrics", JSON),
    Column("oos_metrics", JSON, nullable=False),
    UniqueConstraint("study_id", "idx"),
)

holdout_access = Table(
    "holdout_access",
    metadata,
    Column("id", Integer, primary_key=True),
    # FR-44: one holdout run per candidate (family, symbol, parameters, snapshot)
    Column("candidate_hash", String(64), nullable=False, unique=True),
    Column("study_id", Integer, ForeignKey("studies.id"), nullable=False),
    Column("accessed_at", UtcDateTime, nullable=False),
    Column("params", JSON, nullable=False),
    Column("metrics", JSON),
)

strategy_versions = Table(
    "strategy_versions",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("family", String(32), nullable=False),
    Column("symbol", String(32), nullable=False),
    Column("semver", String(16), nullable=False),
    Column("params", JSON, nullable=False),
    Column("config_hash", String(64), nullable=False, unique=True),
    Column("snapshot_id", Integer, ForeignKey("data_snapshots.id"), nullable=False),
    Column("study_id", Integer, ForeignKey("studies.id"), nullable=False),
    Column("code_version", String(64), nullable=False),
    Column("ea_min_version", String(16), nullable=False),
    Column("state", String(16), nullable=False),  # the only column that changes (FR-70)
    Column("created_at", UtcDateTime, nullable=False),
    UniqueConstraint("family", "symbol", "semver"),
)

gate_results = Table(
    "gate_results",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("version_id", Integer, ForeignKey("strategy_versions.id"), nullable=False),
    Column("gate", String(8), nullable=False),
    Column("passed", Boolean, nullable=False),
    Column("checks", JSON, nullable=False),
    Column("thresholds", JSON, nullable=False),
    Column("details", JSON, nullable=False),
    Column("evaluated_at", UtcDateTime, nullable=False),
    Column("actor", String(64), nullable=False),
    Column("override_reason", String),  # set when a person accepted a failed result
    Index("ix_gate_results_version_id_gate", "version_id", "gate"),
)

audit_log = Table(
    "audit_log",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("at", UtcDateTime, nullable=False),
    Column("actor", String(64), nullable=False),
    Column("channel", String(8), nullable=False),
    Column("action", String(32), nullable=False),
    Column("version_id", Integer, ForeignKey("strategy_versions.id")),
    Column("reason", String),
    Column("details", JSON, nullable=False),
)

# ---------------------------------------------------------------------- tracking (M8)

tracking = Table(
    "tracking",
    metadata,
    Column("version_id", Integer, ForeignKey("strategy_versions.id"), primary_key=True),
    Column("started_at", UtcDateTime, nullable=False),  # paper signals from this bar on
    Column("journal_stem", String(96), nullable=False),  # fxapp/journal/<stem>.csv of its EA
    Column("added_by", String(64), nullable=False),
    Column("reason", String),  # set when a person added a version outside the tracked states
)

paper_trades = Table(
    "paper_trades",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("version_id", Integer, ForeignKey("strategy_versions.id"), nullable=False),
    Column("signal_time", UtcDateTime, nullable=False),
    Column("entry_time", UtcDateTime, nullable=False),
    Column("exit_time", UtcDateTime, nullable=False),
    Column("direction", Integer, nullable=False),
    Column("lots", Float, nullable=False),
    Column("entry_price", Float, nullable=False),
    Column("exit_price", Float, nullable=False),
    Column("sl", Float, nullable=False),
    Column("tp", Float),
    Column("exit_reason", String(16), nullable=False),
    Column("commission", Float, nullable=False),
    Column("execution_cost", Float, nullable=False),
    Column("swap", Float, nullable=False),
    Column("net_pnl", Float, nullable=False),
    Column("r_multiple", Float, nullable=False),
    Index("ix_paper_trades_version_id", "version_id"),
)

ea_journal = Table(
    "ea_journal",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("journal_stem", String(96), nullable=False),
    Column("line", Integer, nullable=False),  # data line number in the CSV, from 1
    Column("time", UtcDateTime, nullable=False),
    Column("event", String(32), nullable=False),
    Column("direction", Integer, nullable=False),
    Column("ticket", Integer, nullable=False),
    Column("price", Float, nullable=False),
    Column("volume", Float, nullable=False),
    Column("sl", Float, nullable=False),
    Column("tp", Float, nullable=False),
    Column("reason", String, nullable=False),
    Column("detail", String, nullable=False),
    UniqueConstraint("journal_stem", "line"),
)

alerts = Table(
    "alerts",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("created_at", UtcDateTime, nullable=False),
    Column("version_id", Integer, ForeignKey("strategy_versions.id")),
    Column("kind", String(32), nullable=False),
    Column("severity", String(8), nullable=False),
    Column("key", String(160), nullable=False, unique=True),  # one alert per condition
    Column("message", String, nullable=False),
    Column("suggestion", String, nullable=False),
    Column("acknowledged_at", UtcDateTime),
    Column("acknowledged_by", String(64)),
)

tracking_runs = Table(
    "tracking_runs",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("started_at", UtcDateTime, nullable=False),
    Column("finished_at", UtcDateTime),
    Column("status", String(16), nullable=False),  # running | ok | failed
    Column("error", String),
    Column("details", JSON, nullable=False),
)
