from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine

from fakes import FakeGateway, trading_bars, utc
from fxlab.config import DataSettings
from fxlab.infra.storage.db import create_sqlite_engine
from fxlab.infra.storage.market_repository import SqlMarketDataRepository
from fxlab.infra.storage.migrate import upgrade_to_head
from fxlab.infra.storage.parquet import ParquetBarStore, ParquetSnapshotStore
from fxlab.marketdata.bars import TIME
from fxlab.services.market_data import MarketDataError, MarketDataService

HISTORY = trading_bars(utc(2026, 11, 15, 22), utc(2026, 11, 30, 22))


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_sqlite_engine(tmp_path / "fxlab.db")
    upgrade_to_head(engine)
    yield engine
    engine.dispose()


def make_service(
    tmp_path: Path, engine: Engine, gateway: FakeGateway, clock: Clock
) -> MarketDataService:
    return MarketDataService(
        gateway=gateway,
        bars=ParquetBarStore(tmp_path),
        snapshots=ParquetSnapshotStore(tmp_path),
        repository=SqlMarketDataRepository(engine),
        settings=DataSettings(symbols=("EURUSD", "GBPUSD"), history_start=date(2026, 11, 1)),
        code_version="test",
        clock=clock,
    )


def test_update_downloads_only_closed_bars_then_increments(tmp_path: Path, engine: Engine) -> None:
    gateway = FakeGateway({"EURUSD": HISTORY, "GBPUSD": HISTORY})
    # 10:00:30 UTC: the 09:00 bar closed 30 s ago, inside the 60 s safety delay.
    clock = Clock(utc(2026, 11, 25, 10, 0, 30))
    service = make_service(tmp_path, engine, gateway, clock)

    first = service.update(["EURUSD"])[0]
    assert first.last_bar == utc(2026, 11, 25, 8)
    assert first.spec_changed
    assert gateway.bar_requests[0][1] == utc(2026, 11, 1)

    clock.now = utc(2026, 11, 25, 12, 5)
    second = service.update(["EURUSD"])[0]
    assert (second.added, second.revised, second.spec_changed) == (3, 0, False)
    assert second.last_bar == utc(2026, 11, 25, 11)
    # Re-reads overlap_hours before the last stored bar to catch broker corrections.
    assert gateway.bar_requests[1][1] == utc(2026, 11, 24, 8)
    assert service.status(["EURUSD"])[0].bars == len(
        HISTORY[HISTORY[TIME] <= utc(2026, 11, 25, 11)]
    )


def test_update_detects_revisions_and_term_changes(tmp_path: Path, engine: Engine) -> None:
    gateway = FakeGateway({"EURUSD": HISTORY})
    clock = Clock(utc(2026, 11, 26))
    service = make_service(tmp_path, engine, gateway, clock)
    service.update(["EURUSD"])

    revised = HISTORY.copy()
    revised.loc[revised[TIME] == utc(2026, 11, 25, 12), "close"] += 0.0002
    gateway.bars["EURUSD"] = revised
    gateway.specs["EURUSD"] = replace(gateway.specs["EURUSD"], swap_long=-9.0)
    result = service.update(["EURUSD"])[0]
    assert result.revised == 1
    assert result.spec_changed

    gateway.specs["EURUSD"] = replace(gateway.specs["EURUSD"], tick_value=0.9)
    assert not service.update(["EURUSD"])[0].spec_changed


def test_snapshot_is_idempotent_and_reports_quality(tmp_path: Path, engine: Engine) -> None:
    gateway = FakeGateway({"EURUSD": HISTORY, "GBPUSD": HISTORY})
    service = make_service(tmp_path, engine, gateway, Clock(utc(2026, 12, 1)))
    service.update()

    first = service.create_snapshot()
    assert first.created
    assert first.record.id > 0
    assert first.record.bars == 2 * len(HISTORY)
    assert first.record.from_utc == HISTORY[TIME].iloc[0]
    assert [r.symbol for r in first.reports] == ["EURUSD", "GBPUSD"]
    assert all(r.score == 1.0 for r in first.reports)
    assert Path(first.record.location).is_dir()

    again = service.create_snapshot()
    assert not again.created
    assert again.record == first.record

    narrower = service.create_snapshot(["EURUSD"], utc(2026, 11, 20), utc(2026, 11, 25))
    assert narrower.created
    assert narrower.record.content_hash != first.record.content_hash


def test_snapshot_errors(tmp_path: Path, engine: Engine) -> None:
    gateway = FakeGateway({"EURUSD": HISTORY, "GBPUSD": HISTORY})
    service = make_service(tmp_path, engine, gateway, Clock(utc(2026, 12, 1)))
    with pytest.raises(MarketDataError, match="no stored bars"):
        service.create_snapshot()
    ParquetBarStore(tmp_path).upsert("EURUSD", HISTORY)
    with pytest.raises(MarketDataError, match="no symbol spec"):
        service.create_snapshot(["EURUSD"])


def test_spread_sampling(tmp_path: Path, engine: Engine) -> None:
    gateway = FakeGateway({"EURUSD": HISTORY})
    service = make_service(tmp_path, engine, gateway, Clock(utc(2026, 11, 30, 10, 30)))
    [profile] = service.sample_spreads(["EURUSD"], days=3)
    assert profile.to_utc - profile.from_utc == timedelta(days=3)
    by_hour = {h.hour_utc: h for h in profile.hours}
    assert by_hour[22].median_points == 40
    assert by_hour[10].median_points == 1
    with engine.connect() as conn:
        assert conn.exec_driver_sql("select count(*) from spread_profiles").scalar() == 24


def test_spread_without_ticks_fails(tmp_path: Path, engine: Engine) -> None:
    gateway = FakeGateway({"EURUSD": HISTORY})
    gateway.ticks = lambda *_args: HISTORY.iloc[:0]  # type: ignore[method-assign]
    service = make_service(tmp_path, engine, gateway, Clock(utc(2026, 11, 30)))
    with pytest.raises(MarketDataError, match="no ticks"):
        service.sample_spreads(["EURUSD"], days=1)


def test_terminal_status_and_close(tmp_path: Path, engine: Engine) -> None:
    gateway = FakeGateway({"EURUSD": HISTORY})
    service = make_service(tmp_path, engine, gateway, Clock(utc(2026, 11, 30)))
    assert service.terminal_status().server == "Test-Demo"
    service.close()
    assert gateway.closed
