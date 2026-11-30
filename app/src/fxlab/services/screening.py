"""Pair screening use case (FR-10 to FR-12, FR-16) over a data snapshot."""

from __future__ import annotations

import logging
import statistics
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import pandas as pd

from fxlab.backtest.costs import DEFAULT_COMMISSION_PER_LOT_SIDE
from fxlab.backtest.engine import BacktestConfig
from fxlab.marketdata.bars import TIME
from fxlab.marketdata.ports import SnapshotRecord
from fxlab.screening.metrics import pair_metrics
from fxlab.screening.ranking import PairScreen, ScreeningConfig, rank_pairs
from fxlab.services.market_terms import (
    SnapshotBars,
    SnapshotCatalog,
    find_snapshot,
    snapshot_bars,
    spread_profile,
    symbol_spec,
)

log = logging.getLogger(__name__)


class ScreeningStore(Protocol):
    def add_screening(  # noqa: PLR0913 - one screening run and its rows
        self,
        *,
        run_at: datetime,
        snapshot_id: int,
        window: tuple[datetime, datetime],
        config: dict[str, Any],
        code_version: str,
        pairs: Sequence[PairScreen],
    ) -> int: ...


@dataclass(frozen=True, slots=True)
class ScreeningReport:
    screening_id: int
    snapshot: SnapshotRecord
    window_from: datetime
    window_to: datetime
    pairs: list[PairScreen]


class ScreeningService:
    def __init__(  # noqa: PLR0913 - explicit dependencies, wired once in bootstrap
        self,
        catalog: SnapshotCatalog,
        bars: SnapshotBars,
        store: ScreeningStore,
        *,
        code_version: str,
        config: ScreeningConfig | None = None,
        backtest: BacktestConfig | None = None,
        commission_per_lot_side: float = DEFAULT_COMMISSION_PER_LOT_SIDE,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._catalog = catalog
        self._bars = bars
        self._store = store
        self._code_version = code_version
        self._config = config or ScreeningConfig()
        self._backtest = backtest or BacktestConfig()
        self._commission = commission_per_lot_side
        self._clock = clock

    def run(
        self, symbols: Sequence[str] | None = None, *, snapshot: str | None = None
    ) -> ScreeningReport:
        record = find_snapshot(self._catalog, snapshot)
        names = list(symbols) if symbols else list(record.symbols)
        end = pd.Timestamp(record.to_utc) + pd.Timedelta(hours=1)
        start = end - pd.DateOffset(months=round(self._config.window_years * 12))
        metrics = []
        for symbol in names:
            bars = snapshot_bars(self._bars, record, symbol)
            spread = statistics.median(
                h.median_points for h in spread_profile(self._catalog, symbol)
            )
            metrics.append(
                pair_metrics(
                    bars[bars[TIME] < end].reset_index(drop=True),
                    window_start=start,
                    spec=symbol_spec(self._catalog, symbol),
                    median_spread_points=spread,
                    commission_per_lot_side=self._commission,
                    config=self._backtest,
                )
            )
        pairs = rank_pairs(metrics, self._config)
        config = asdict(self._config) | {"weights": dict(self._config.weights)}
        screening_id = self._store.add_screening(
            run_at=self._clock(),
            snapshot_id=record.id,
            window=(start.to_pydatetime(), end.to_pydatetime()),
            config=config | {"commission_per_lot_side": self._commission},
            code_version=self._code_version,
            pairs=pairs,
        )
        log.info("pair screening stored", extra={"screening_id": screening_id})
        return ScreeningReport(
            screening_id=screening_id,
            snapshot=record,
            window_from=start.to_pydatetime(),
            window_to=end.to_pydatetime(),
            pairs=pairs,
        )
