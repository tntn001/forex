"""Research and screening services on real storage, and their CLI commands."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from fakes import EURUSD, FakeGateway, trading_bars, utc
from fxlab import bootstrap
from fxlab.cli.main import main
from fxlab.config import DataSettings
from fxlab.infra.storage.market_repository import SqlMarketDataRepository
from fxlab.infra.storage.parquet import ParquetBarStore, ParquetSnapshotStore
from fxlab.infra.storage.research_repository import ParquetResearchArtifacts, SqlResearchRepository
from fxlab.marketdata.spread import SpreadHourStats
from fxlab.research.optimize import ResearchCancelled
from fxlab.research.walkforward import WalkForwardConfig
from fxlab.services.market_data import MarketDataService
from fxlab.services.market_terms import ResearchInputError
from fxlab.services.research import ResearchError, ResearchService, SearchSpec, candidate_hash

BARS = trading_bars(utc(2015, 1, 4, 22), utc(2018, 1, 1), seed=11)
SHORT = WalkForwardConfig(is_months=6, oos_months=3, min_is_trades=3)
SEARCH = SearchSpec(method="random", count=4, seed=3)


@pytest.fixture
def ctx(config_file: Path) -> Iterator[bootstrap.AppContext]:
    """App context with stored EURUSD terms, a spread profile and a snapshot of BARS."""
    context = bootstrap.start(config_file)
    root = context.settings.paths.market_data_dir
    repo = SqlMarketDataRepository(context.engine)
    ParquetBarStore(root).upsert("EURUSD", BARS)
    repo.add_symbol_spec(EURUSD, utc(2015, 1, 1))
    repo.add_spread_profile(
        "EURUSD",
        utc(2018, 1, 1),
        utc(2017, 12, 1),
        utc(2018, 1, 1),
        [SpreadHourStats(h, 100, 1.0, 1.0, 2.0, 5.0, 9) for h in range(24)],
    )
    MarketDataService(
        gateway=FakeGateway({"EURUSD": BARS}),
        bars=ParquetBarStore(root),
        snapshots=ParquetSnapshotStore(root),
        repository=repo,
        settings=DataSettings(symbols=("EURUSD",), history_start=date(2015, 1, 1)),
        code_version="test",
    ).create_snapshot()
    yield context
    context.close()


def _service(context: bootstrap.AppContext) -> ResearchService:
    return ResearchService(
        catalog=SqlMarketDataRepository(context.engine),
        bars=ParquetSnapshotStore(context.settings.paths.market_data_dir),
        store=SqlResearchRepository(context.engine),
        artifacts=ParquetResearchArtifacts(context.settings.paths.research_dir),
        code_version="test",
        clock=lambda: utc(2026, 12, 1),
    )


def test_study_is_stored_and_the_holdout_runs_once(ctx: bootstrap.AppContext) -> None:
    service = _service(ctx)
    report = service.run_study("EURUSD", walk_forward=SHORT, search=SEARCH)
    study, windows = service.study(report.study_id)
    assert study.status == "completed"
    assert study.n_trials == 4
    assert study.search["space"]["fast"] == [8, 13, 21, 34]
    assert study.final_params == report.outcome.final_params
    assert study.oos_metrics is not None
    assert study.oos_metrics["trades"] == len(report.outcome.oos.trades)
    assert len(windows) == len(report.outcome.windows)
    assert windows[0]["oos_metrics"]["trades"] >= 0
    folder = ctx.settings.paths.research_dir / f"study_{report.study_id}"
    trades = pd.read_parquet(folder / "oos_trades.parquet")
    assert len(trades) == len(report.outcome.oos.trades)
    assert list(pd.read_parquet(folder / "oos_equity.parquet").columns) == ["time_utc", "equity"]

    holdout = service.run_holdout(report.study_id)
    assert holdout.candidate_hash == candidate_hash(
        "trend", "EURUSD", study.final_params or {}, report.snapshot_hash
    )
    assert (holdout.result.trades["entry_time"] >= study.holdout_from).all()
    with pytest.raises(ResearchError, match="already run on 2026-12-01"):
        service.run_holdout(report.study_id)
    # the same candidate from another study is the same candidate
    again = service.run_study("EURUSD", walk_forward=SHORT, search=SEARCH)
    with pytest.raises(ResearchError, match="FR-44"):
        service.run_holdout(again.study_id)


def test_cancelled_and_failed_studies_are_recorded(ctx: bootstrap.AppContext) -> None:
    service = _service(ctx)
    with pytest.raises(ResearchCancelled):
        service.run_study("EURUSD", walk_forward=SHORT, search=SEARCH, should_stop=lambda: True)
    with pytest.raises(ValueError, match="window"):
        service.run_study("EURUSD", walk_forward=WalkForwardConfig(is_months=60), search=SEARCH)
    store = SqlResearchRepository(ctx.engine)
    first, second = store.study(1), store.study(2)
    assert first is not None
    assert first.status == "cancelled"
    assert second is not None
    assert second.status == "failed"
    assert "window" in (second.error or "")
    with pytest.raises(ResearchError, match="is cancelled"):
        service.run_holdout(1)
    with pytest.raises(ResearchError, match="no study 99"):
        service.study(99)


def test_missing_inputs(ctx: bootstrap.AppContext) -> None:
    service = _service(ctx)
    with pytest.raises(ResearchInputError, match="has no GBPUSD"):
        service.run_study("GBPUSD", search=SEARCH)
    with pytest.raises(ResearchInputError, match="matching 'zz'"):
        service.run_study("EURUSD", snapshot="zz", search=SEARCH)
    with pytest.raises(ResearchError, match="unknown strategy family"):
        service.run_study("EURUSD", family="grid", search=SEARCH)
    with pytest.raises(ValueError, match="positive count"):
        SearchSpec(method="random")


def run(config_file: Path, *args: str) -> int:
    return main(["--config", str(config_file), *args])


def test_cli_screen_and_research(
    ctx: bootstrap.AppContext, config_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ctx.close()
    assert run(config_file, "screen") == 0
    out = capsys.readouterr().out
    assert "pair screening #1" in out
    assert "EURUSD" in out

    args = ("research", "run", "-s", "EURUSD", "--random", "4", "--seed", "3", "--workers", "1")
    window_args = ("--is-months", "6", "--oos-months", "3", "--min-trades", "3")
    assert run(config_file, *args, *window_args) == 0
    out = capsys.readouterr().out
    assert "study #1  EURUSD  trend  completed" in out
    assert re.search(r"parameter sets tried +4$", out, re.MULTILINE)

    assert run(config_file, "research", "show", "1") == 0
    assert "OOS joined (100 USD)" in capsys.readouterr().out

    assert run(config_file, "research", "holdout", "1") == 2
    assert "--confirm" in capsys.readouterr().err
    assert run(config_file, "research", "holdout", "1", "--confirm") == 0
    assert "run once, now locked" in capsys.readouterr().out
    assert run(config_file, "research", "holdout", "1", "--confirm") == 1
    assert "FR-44" in capsys.readouterr().err

    assert run(config_file, "research", "run", "-s", "EURUSD", "--is-months", "90") == 1
    assert "no walk-forward window" in capsys.readouterr().err
