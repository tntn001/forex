"""Composition root: the only place where settings, logging and infrastructure are wired."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy import Engine

from fxlab.config import Settings, load_settings
from fxlab.infra.code_version import CodeVersion, get_code_version
from fxlab.infra.logs import configure_logging
from fxlab.infra.mt5.ea_files import EaJournals, TesterEaFiles
from fxlab.infra.mt5.exports import IndicatorExportReader, StrategyExportReader
from fxlab.infra.storage.db import create_sqlite_engine
from fxlab.infra.storage.market_repository import SqlMarketDataRepository
from fxlab.infra.storage.migrate import current_revision, upgrade_to_head
from fxlab.infra.storage.parquet import ParquetBarStore, ParquetSnapshotStore
from fxlab.infra.storage.registry_repository import SqlRegistryRepository
from fxlab.infra.storage.research_repository import ParquetResearchArtifacts, SqlResearchRepository
from fxlab.infra.storage.tracking_repository import SqlTrackingRepository
from fxlab.registry.versions import StrategyVersion
from fxlab.rules.families import trend_params
from fxlab.services.catalog import CatalogService
from fxlab.services.ea_tests import EaTestService
from fxlab.services.indicator_parity import IndicatorParityService
from fxlab.services.market_data import MarketDataService
from fxlab.services.registry import RegistryService
from fxlab.services.research import ResearchService
from fxlab.services.screening import ScreeningService
from fxlab.services.settings import SettingsService
from fxlab.services.strategy_parity import (
    StrategyParityResult,
    StrategyParityService,
    StrategyTesterPort,
)
from fxlab.services.tracking import TrackingService

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AppContext:
    settings: Settings
    engine: Engine
    code_version: CodeVersion

    def schema_revision(self) -> str | None:
        return current_revision(self.engine)

    def close(self) -> None:
        self.engine.dispose()


def start(config_path: Path | None = None) -> AppContext:
    """Load settings, set up logging, open the database and bring its schema up to date."""
    settings = load_settings(config_path)
    settings.paths.data_dir.mkdir(parents=True, exist_ok=True)
    configure_logging(settings.logging, settings.paths.log_dir)

    code_version = get_code_version()
    engine = create_sqlite_engine(settings.paths.database_file)
    upgrade_to_head(engine)

    log.info(
        "fxlab started",
        extra={
            "code_version": str(code_version),
            "config_file": str(settings.source_file) if settings.source_file else None,
            "data_dir": str(settings.paths.data_dir),
            "schema_revision": current_revision(engine),
        },
    )
    return AppContext(settings=settings, engine=engine, code_version=code_version)


def market_data_service(ctx: AppContext) -> MarketDataService:
    """Wire the market data use cases. MT5 is imported here, only when needed (Windows)."""
    from fxlab.infra.mt5.gateway import Mt5Gateway  # noqa: PLC0415

    root = ctx.settings.paths.market_data_dir
    return MarketDataService(
        gateway=Mt5Gateway(ctx.settings.mt5),
        bars=ParquetBarStore(root),
        snapshots=ParquetSnapshotStore(root),
        repository=SqlMarketDataRepository(ctx.engine),
        settings=ctx.settings.data,
        code_version=str(ctx.code_version),
    )


def indicator_parity_service(ctx: AppContext) -> IndicatorParityService:
    return IndicatorParityService(
        bars=ParquetBarStore(ctx.settings.paths.market_data_dir),
        exports=IndicatorExportReader(ctx.settings.mt5.common_files_dir),
        symbols=ctx.settings.data.symbols,
    )


def _strategy_tester(ctx: AppContext) -> StrategyTesterPort:
    """The MT5 Strategy Tester of the configured terminal (found on disk)."""
    from fxlab.infra.tester.runner import StrategyTester, find_terminal  # noqa: PLC0415

    mt5 = ctx.settings.mt5
    terminals_root = mt5.common_files_dir.parent.parent  # .../MetaQuotes/Terminal
    return StrategyTester(find_terminal(mt5.terminal_path, terminals_root))


def ea_test_service(ctx: AppContext) -> EaTestService:
    return EaTestService(
        tester=_strategy_tester(ctx), files=TesterEaFiles(ctx.settings.mt5.common_files_dir)
    )


def strategy_parity_service(ctx: AppContext, *, launch: bool) -> StrategyParityService:
    """``launch``: also wire the Strategy Tester (finds the MT5 install on disk)."""
    mt5 = ctx.settings.mt5
    tester = _strategy_tester(ctx) if launch else None
    return StrategyParityService(
        bars=ParquetBarStore(ctx.settings.paths.market_data_dir),
        repository=SqlMarketDataRepository(ctx.engine),
        exports=StrategyExportReader(mt5.common_files_dir),
        tester=tester,
        commission_per_lot_side=ctx.settings.costs.commission_per_lot_side,
    )


def research_service(ctx: AppContext) -> ResearchService:
    root = ctx.settings.paths
    return ResearchService(
        catalog=SqlMarketDataRepository(ctx.engine),
        bars=ParquetSnapshotStore(root.market_data_dir),
        store=SqlResearchRepository(ctx.engine),
        artifacts=ParquetResearchArtifacts(root.research_dir),
        code_version=str(ctx.code_version),
        commission_per_lot_side=ctx.settings.costs.commission_per_lot_side,
    )


def screening_service(ctx: AppContext) -> ScreeningService:
    return ScreeningService(
        catalog=SqlMarketDataRepository(ctx.engine),
        bars=ParquetSnapshotStore(ctx.settings.paths.market_data_dir),
        store=SqlResearchRepository(ctx.engine),
        code_version=str(ctx.code_version),
        config=ctx.settings.screening.to_config(),
        commission_per_lot_side=ctx.settings.costs.commission_per_lot_side,
    )


def registry_service(ctx: AppContext) -> RegistryService:
    """G-4 launches the MT5 Strategy Tester only when asked (see strategy_parity_service)."""

    def parity(
        version: StrategyVersion, start: date, end: date, launch: bool
    ) -> StrategyParityResult:
        service = strategy_parity_service(ctx, launch=launch)
        params = trend_params(version.params)
        return service.run(version.symbol, start, end, launch=launch, params=params)

    return RegistryService(
        store=SqlRegistryRepository(ctx.engine),
        studies=SqlResearchRepository(ctx.engine),
        artifacts=ParquetResearchArtifacts(ctx.settings.paths.research_dir),
        snapshots=SqlMarketDataRepository(ctx.engine),
        code_version=str(ctx.code_version),
        parity=parity,
        demo=lambda version: tracking_service(ctx).demo_evidence(version.id),
        thresholds=ctx.settings.gates.to_thresholds(),
        commission_per_lot_side=ctx.settings.costs.commission_per_lot_side,
    )


def tracking_service(ctx: AppContext) -> TrackingService:
    """Market data updates go through the read-only MT5 gateway, one connection per run."""

    def update(symbols: Sequence[str]) -> None:
        service = market_data_service(ctx)
        try:
            service.update(list(symbols))
        finally:
            service.close()

    return TrackingService(
        store=SqlTrackingRepository(ctx.engine),
        versions=SqlRegistryRepository(ctx.engine),
        studies=SqlResearchRepository(ctx.engine),
        artifacts=ParquetResearchArtifacts(ctx.settings.paths.research_dir),
        bars=ParquetBarStore(ctx.settings.paths.market_data_dir),
        catalog=SqlMarketDataRepository(ctx.engine),
        journals=EaJournals(ctx.settings.mt5.common_files_dir),
        updater=update,
        commission_per_lot_side=ctx.settings.costs.commission_per_lot_side,
    )


def catalog_service(ctx: AppContext) -> CatalogService:
    """Read-only views of the stored data for the UI; never touches MT5."""
    root = ctx.settings.paths
    return CatalogService(
        bars=ParquetBarStore(root.market_data_dir),
        snapshots=SqlMarketDataRepository(ctx.engine),
        research=SqlResearchRepository(ctx.engine),
        artifacts=ParquetResearchArtifacts(root.research_dir),
        symbols=ctx.settings.data.symbols,
    )


def settings_service(ctx: AppContext) -> SettingsService:
    return SettingsService(SqlRegistryRepository(ctx.engine))
