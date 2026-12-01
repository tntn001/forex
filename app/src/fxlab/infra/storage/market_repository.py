"""SQLite implementation of MarketDataRepository."""

from __future__ import annotations

from dataclasses import asdict, fields, replace
from datetime import datetime

from sqlalchemy import ColumnElement, Engine, RowMapping, insert, select

from fxlab.domain.symbols import SymbolSpec
from fxlab.infra.storage.tables import (
    data_quality_reports,
    data_snapshots,
    spread_profiles,
    symbols,
)
from fxlab.marketdata.ports import SnapshotRecord
from fxlab.marketdata.quality import QualityReport
from fxlab.marketdata.spread import SpreadHourStats

_SPEC_FIELDS = tuple(f.name for f in fields(SymbolSpec))
_QUALITY_FIELDS = tuple(f.name for f in fields(QualityReport))


def _snapshot_record(row: RowMapping) -> SnapshotRecord:
    return SnapshotRecord(
        id=row["id"],
        content_hash=row["content_hash"],
        symbols=tuple(row["symbols"]),
        from_utc=row["from_utc"],
        to_utc=row["to_utc"],
        bars=row["bars"],
        location=row["location"],
        created_at=row["created_at"],
        code_version=row["code_version"],
    )


class SqlMarketDataRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def latest_symbol_spec(self, symbol: str) -> SymbolSpec | None:
        query = (
            select(*(symbols.c[name] for name in _SPEC_FIELDS))
            .where(symbols.c.symbol == symbol)
            .order_by(symbols.c.valid_from.desc(), symbols.c.id.desc())
            .limit(1)
        )
        with self._engine.connect() as conn:
            row = conn.execute(query).mappings().first()
        return SymbolSpec(**row) if row else None

    def add_symbol_spec(self, spec: SymbolSpec, valid_from: datetime) -> None:
        with self._engine.begin() as conn:
            conn.execute(insert(symbols).values(**asdict(spec), valid_from=valid_from))

    def snapshot_by_hash(self, content_hash: str) -> SnapshotRecord | None:
        return self._snapshot(data_snapshots.c.content_hash == content_hash)

    def snapshot_by_id(self, snapshot_id: int) -> SnapshotRecord | None:
        return self._snapshot(data_snapshots.c.id == snapshot_id)

    def find_snapshot(self, hash_prefix: str | None) -> SnapshotRecord | None:
        """The newest snapshot, or the one whose content hash starts with ``hash_prefix``."""
        if hash_prefix is None:
            return self._snapshot(None)
        query = select(data_snapshots.c.content_hash).where(
            data_snapshots.c.content_hash.startswith(hash_prefix, autoescape=True)
        )
        with self._engine.connect() as conn:
            hashes = conn.execute(query.limit(2)).scalars().all()
        return self.snapshot_by_hash(hashes[0]) if len(hashes) == 1 else None

    def _snapshot(self, condition: ColumnElement[bool] | None) -> SnapshotRecord | None:
        query = select(data_snapshots).order_by(data_snapshots.c.id.desc()).limit(1)
        if condition is not None:
            query = query.where(condition)
        with self._engine.connect() as conn:
            row = conn.execute(query).mappings().first()
        return None if row is None else _snapshot_record(row)

    def snapshots(self, limit: int) -> list[SnapshotRecord]:
        """The newest ``limit`` snapshots, newest first."""
        query = select(data_snapshots).order_by(data_snapshots.c.id.desc()).limit(limit)
        with self._engine.connect() as conn:
            return [_snapshot_record(row) for row in conn.execute(query).mappings()]

    def quality_reports(self, snapshot_id: int) -> list[QualityReport]:
        query = (
            select(data_quality_reports)
            .where(data_quality_reports.c.snapshot_id == snapshot_id)
            .order_by(data_quality_reports.c.symbol)
        )
        with self._engine.connect() as conn:
            rows = conn.execute(query).mappings().all()
        return [QualityReport(**{name: row[name] for name in _QUALITY_FIELDS}) for row in rows]

    def add_snapshot(self, record: SnapshotRecord, reports: list[QualityReport]) -> SnapshotRecord:
        values = asdict(record)
        values.pop("id")
        values["symbols"] = list(record.symbols)
        with self._engine.begin() as conn:
            snapshot_id = conn.execute(insert(data_snapshots).values(**values)).inserted_primary_key
            assert snapshot_id is not None  # noqa: S101
            conn.execute(
                insert(data_quality_reports),
                [
                    {
                        "snapshot_id": snapshot_id[0],
                        "symbol": r.symbol,
                        "bars": r.bars,
                        "missing_bars": r.missing_bars,
                        "holiday_bars": r.holiday_bars,
                        "duplicate_bars": r.duplicate_bars,
                        "invalid_ohlc": r.invalid_ohlc,
                        "price_jumps": r.price_jumps,
                        "weekend_gaps": r.weekend_gaps,
                        "weekend_gap_max_pips": r.weekend_gap_max_pips,
                        "weekend_gap_p95_pips": r.weekend_gap_p95_pips,
                        "score": r.score,
                        "details": r.details,
                    }
                    for r in reports
                ],
            )
        return replace(record, id=int(snapshot_id[0]))

    def add_spread_profile(
        self,
        symbol: str,
        computed_at: datetime,
        from_utc: datetime,
        to_utc: datetime,
        hours: list[SpreadHourStats],
    ) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                insert(spread_profiles),
                [
                    {
                        "symbol": symbol,
                        "computed_at": computed_at,
                        "from_utc": from_utc,
                        "to_utc": to_utc,
                        **asdict(h),
                    }
                    for h in hours
                ],
            )

    def latest_spread_profile(self, symbol: str) -> list[SpreadHourStats]:
        """The most recent spread profile of ``symbol``, by UTC hour; empty if none."""
        latest = (
            select(spread_profiles.c.computed_at)
            .where(spread_profiles.c.symbol == symbol)
            .order_by(spread_profiles.c.computed_at.desc())
            .limit(1)
            .scalar_subquery()
        )
        names = [f.name for f in fields(SpreadHourStats)]
        query = (
            select(*(spread_profiles.c[name] for name in names))
            .where(spread_profiles.c.symbol == symbol, spread_profiles.c.computed_at == latest)
            .order_by(spread_profiles.c.hour_utc)
        )
        with self._engine.connect() as conn:
            rows = conn.execute(query).mappings().all()
        return [SpreadHourStats(**row) for row in rows]
