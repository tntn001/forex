from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

import fxlab
from fakes import FakeGateway, trading_bars, utc
from fxlab import bootstrap
from fxlab.cli.main import main
from fxlab.config import DataSettings
from fxlab.infra.storage.market_repository import SqlMarketDataRepository
from fxlab.infra.storage.migrate import head_revision
from fxlab.infra.storage.parquet import ParquetBarStore, ParquetSnapshotStore
from fxlab.services.market_data import MarketDataService


def test_info_creates_database_and_reports_revision(
    config_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--config", str(config_file), "info"]) == 0
    out = capsys.readouterr().out
    data_dir = (config_file.parent / "data").resolve()
    assert str(data_dir) in out
    assert f"schema revision  {head_revision()}" in out
    assert (data_dir / "fxlab.db").is_file()
    assert (data_dir / "logs" / "fxlab.log").is_file()


def test_bad_config_exits_with_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--config", str(tmp_path / "missing.toml"), "info"]) == 2
    assert "Settings file not found" in capsys.readouterr().err


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert fxlab.__version__ in capsys.readouterr().out


def test_command_required() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main([])
    assert exit_info.value.code == 2


# ---------------------------------------------------------------------- market data commands


@pytest.fixture
def fake_market(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeGateway:
    history = trading_bars(utc(2026, 11, 15, 22), utc(2026, 11, 27, 22))
    gateway = FakeGateway({"EURUSD": history, "GBPUSD": history})

    def build(ctx: bootstrap.AppContext) -> MarketDataService:
        root = ctx.settings.paths.market_data_dir
        return MarketDataService(
            gateway=gateway,
            bars=ParquetBarStore(root),
            snapshots=ParquetSnapshotStore(root),
            repository=SqlMarketDataRepository(ctx.engine),
            settings=DataSettings(symbols=("EURUSD", "GBPUSD"), history_start=date(2026, 11, 1)),
            code_version="test",
            clock=lambda: utc(2026, 11, 30, 12),
        )

    monkeypatch.setattr(bootstrap, "market_data_service", build)
    return gateway


def run(config_file: Path, *args: str) -> int:
    return main(["--config", str(config_file), *args])


def test_mt5_status(
    config_file: Path, fake_market: FakeGateway, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(config_file, "mt5", "status") == 0
    out = capsys.readouterr().out
    assert "Test-Demo" in out
    assert "algo trading       disabled" in out
    assert fake_market.closed


def test_data_workflow(
    config_file: Path, fake_market: FakeGateway, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(config_file, "data", "update") == 0
    assert "2026-11-27 21:00 Z" in capsys.readouterr().out

    assert run(config_file, "data", "status", "-s", "EURUSD") == 0
    assert "EURUSD" in capsys.readouterr().out

    assert run(config_file, "data", "snapshot", "--from", "2026-11-16") == 0
    out = capsys.readouterr().out
    assert "content hash" in out
    assert "1.0000" in out

    assert run(config_file, "data", "spread", "-s", "EURUSD", "--days", "2") == 0
    assert "hour UTC" in capsys.readouterr().out


def test_data_error_exit_code(
    config_file: Path, fake_market: FakeGateway, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(config_file, "data", "snapshot") == 1
    assert "no stored bars" in capsys.readouterr().err
