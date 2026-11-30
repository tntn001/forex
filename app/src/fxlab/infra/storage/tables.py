"""SQLite tables (section 7.2). Every schema change also needs a migration."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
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
