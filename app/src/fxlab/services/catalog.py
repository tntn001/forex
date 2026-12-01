"""Read-only views for the desktop UI (FR-90 to FR-95).

Stored bar ranges, snapshots with their quality reports, studies with their trade and equity
artifacts, and the pair screening history. Nothing here needs the MT5 terminal.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

import pandas as pd

from fxlab.marketdata.ports import BarStore, SnapshotRecord
from fxlab.marketdata.quality import QualityReport
from fxlab.services.market_data import StoredRange, stored_range
from fxlab.services.research import StoredStudy


@dataclass(frozen=True, slots=True)
class ScreeningRow:
    symbol: str
    rank: int
    score: float
    passed: bool
    rejections: tuple[str, ...]
    components: dict[str, Any]
    metrics: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ScreeningRecord:
    id: int
    run_at: datetime
    snapshot_id: int
    window_from: datetime
    window_to: datetime
    code_version: str
    pairs: list[ScreeningRow]


class SnapshotCatalogStore(Protocol):
    def snapshots(self, limit: int) -> list[SnapshotRecord]: ...

    def quality_reports(self, snapshot_id: int) -> list[QualityReport]: ...


class StudyCatalogStore(Protocol):
    def studies(self, limit: int) -> list[StoredStudy]: ...

    def screenings(self, limit: int) -> list[ScreeningRecord]: ...


class StudyArtifacts(Protocol):
    def read(self, study_id: int, name: str) -> pd.DataFrame | None: ...


class CatalogService:
    def __init__(
        self,
        *,
        bars: BarStore,
        snapshots: SnapshotCatalogStore,
        research: StudyCatalogStore,
        artifacts: StudyArtifacts,
        symbols: Sequence[str],
    ) -> None:
        self._bars = bars
        self._snapshots = snapshots
        self._research = research
        self._artifacts = artifacts
        self._symbols = tuple(symbols)

    def stored_ranges(self) -> list[StoredRange]:
        """FR-91: history coverage of every configured symbol."""
        return [stored_range(self._bars, symbol) for symbol in self._symbols]

    def snapshots(self, limit: int = 50) -> list[SnapshotRecord]:
        return self._snapshots.snapshots(limit)

    def quality_reports(self, snapshot_id: int) -> list[QualityReport]:
        return self._snapshots.quality_reports(snapshot_id)

    def studies(self, limit: int = 200) -> list[StoredStudy]:
        return self._research.studies(limit)

    def screenings(self, limit: int = 20) -> list[ScreeningRecord]:
        """FR-92: the screening history, newest first."""
        return self._research.screenings(limit)

    def study_frame(self, study_id: int, name: str) -> pd.DataFrame:
        """A stored study artifact (``oos_trades``, ``oos_equity``, ``holdout_trades``)."""
        frame = self._artifacts.read(study_id, name)
        return pd.DataFrame() if frame is None else frame
