from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine

from fakes import EURUSD, trading_bars, utc
from fxlab.infra.storage.db import create_sqlite_engine, metadata
from fxlab.infra.storage.market_repository import SqlMarketDataRepository
from fxlab.infra.storage.migrate import upgrade_to_head
from fxlab.infra.storage.parquet import ParquetBarStore, ParquetSnapshotStore
from fxlab.marketdata.bars import TIME
from fxlab.marketdata.ports import SnapshotRecord
from fxlab.marketdata.quality import assess
from fxlab.marketdata.spread import SpreadHourStats

# Spans a year boundary: server Mon 2025-12-29 .. Fri 2026-01-09.
BARS = trading_bars(utc(2025, 12, 28, 22), utc(2026, 1, 9, 22))


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_sqlite_engine(tmp_path / "fxlab.db")
    upgrade_to_head(engine)
    yield engine
    engine.dispose()


# ---------------------------------------------------------------------- parquet


def test_bar_store_partitions_by_year(tmp_path: Path) -> None:
    store = ParquetBarStore(tmp_path)
    stats = store.upsert("EURUSD", BARS)
    assert (stats.added, stats.revised) == (len(BARS), 0)
    files = sorted(p.name for p in (tmp_path / "bars" / "H1" / "EURUSD").iterdir())
    assert files == ["2025.parquet", "2026.parquet"]
    pd.testing.assert_frame_equal(store.read("EURUSD"), BARS)
    assert store.last_time("EURUSD") == BARS[TIME].iloc[-1]


def test_bar_store_read_range_and_upsert_again(tmp_path: Path) -> None:
    store = ParquetBarStore(tmp_path)
    store.upsert("EURUSD", BARS.iloc[:50])
    stats = store.upsert("EURUSD", BARS.iloc[40:])
    assert (stats.added, stats.revised) == (len(BARS) - 50, 0)
    start, end = utc(2026, 1, 5), utc(2026, 1, 6)
    part = store.read("EURUSD", start, end)
    assert part[TIME].min() >= start
    assert part[TIME].max() < end
    assert len(part) == 24


def test_bar_store_empty(tmp_path: Path) -> None:
    store = ParquetBarStore(tmp_path)
    assert store.read("EURUSD").empty
    assert store.last_time("EURUSD") is None
    assert store.upsert("EURUSD", BARS.iloc[:0]).added == 0


def test_snapshot_store_writes_once(tmp_path: Path) -> None:
    store = ParquetSnapshotStore(tmp_path)
    location = store.write("abc", {"EURUSD": BARS})
    assert Path(location).is_dir()
    assert store.write("abc", {"EURUSD": BARS.iloc[:1]}) == location  # unchanged
    pd.testing.assert_frame_equal(store.read("abc", "EURUSD"), BARS)
    assert not list((tmp_path / "snapshots").glob(".*"))  # no temp leftovers


# ---------------------------------------------------------------------- sqlite


def test_migrations_match_table_definitions(engine: Engine) -> None:
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), metadata)
    assert diff == []


def test_symbol_spec_history(engine: Engine) -> None:
    repo = SqlMarketDataRepository(engine)
    assert repo.latest_symbol_spec("EURUSD") is None
    repo.add_symbol_spec(EURUSD, utc(2026, 1, 1))
    repo.add_symbol_spec(replace(EURUSD, swap_long=-8.5), utc(2026, 2, 1))
    latest = repo.latest_symbol_spec("EURUSD")
    assert latest == replace(EURUSD, swap_long=-8.5)


def test_snapshot_and_reports(engine: Engine) -> None:
    repo = SqlMarketDataRepository(engine)
    record = SnapshotRecord(
        id=0,
        content_hash="f" * 64,
        symbols=("EURUSD",),
        from_utc=utc(2025, 12, 28, 22),
        to_utc=utc(2026, 1, 9, 21),
        bars=len(BARS),
        location="somewhere",
        created_at=utc(2026, 1, 10),
        code_version="0.1.0",
    )
    stored = repo.add_snapshot(record, [assess("EURUSD", BARS, EURUSD.pip_size)])
    assert stored.id > 0
    assert repo.snapshot_by_hash("f" * 64) == stored
    assert repo.snapshot_by_hash("0" * 64) is None


def test_spread_profile_rows(engine: Engine) -> None:
    repo = SqlMarketDataRepository(engine)
    hours = [SpreadHourStats(h, 10, 1.0, 1.0, 1.0, 2.0, 3) for h in range(24)]
    repo.add_spread_profile("EURUSD", utc(2026, 1, 2), utc(2026, 1, 1), utc(2026, 1, 2), hours)
    with engine.connect() as conn:
        assert conn.exec_driver_sql("select count(*) from spread_profiles").scalar() == 24
    newer = [replace(h, mean_points=2.0) for h in hours]
    repo.add_spread_profile("EURUSD", utc(2026, 2, 2), utc(2026, 2, 1), utc(2026, 2, 2), newer)
    assert repo.latest_spread_profile("EURUSD") == newer
    assert repo.latest_spread_profile("GBPUSD") == []


def test_naive_datetime_rejected(engine: Engine) -> None:
    repo = SqlMarketDataRepository(engine)
    with pytest.raises(Exception, match="naive datetime"):
        repo.add_symbol_spec(EURUSD, utc(2026, 1, 1).replace(tzinfo=None))
