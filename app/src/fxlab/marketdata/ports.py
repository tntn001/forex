"""Interfaces the market data use cases need. Implemented in fxlab.infra."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

import pandas as pd

from fxlab.domain.symbols import SymbolSpec
from fxlab.marketdata.bars import MergeStats
from fxlab.marketdata.quality import QualityReport
from fxlab.marketdata.spread import SpreadHourStats


class GatewayError(Exception):
    """The broker terminal could not be reached or refused a request."""


@dataclass(frozen=True, slots=True)
class TerminalStatus:
    terminal_build: int
    company: str
    server: str
    account_currency: str
    leverage: int
    balance: float
    margin_mode: str  # "hedging", "netting" or "exchange"
    algo_trading_enabled: bool
    # Offset measured from the latest tick; None when the market is closed.
    measured_server_offset: timedelta | None


class MarketDataGateway(Protocol):
    """Read-only access to the broker. Never sends orders."""

    def status(self, probe_symbol: str) -> TerminalStatus: ...

    def symbol_spec(self, symbol: str) -> SymbolSpec: ...

    def h1_bars(self, symbol: str, start_utc: datetime, end_utc: datetime) -> pd.DataFrame:
        """Bars opening in [start_utc, end_utc), in the bar schema, times in UTC."""
        ...

    def ticks(self, symbol: str, start_utc: datetime, end_utc: datetime) -> pd.DataFrame:
        """Columns time_utc, bid, ask for ticks in [start_utc, end_utc)."""
        ...

    def close(self) -> None: ...


class BarStore(Protocol):
    def read(
        self, symbol: str, start: datetime | None = None, end: datetime | None = None
    ) -> pd.DataFrame:
        """Bars with start <= time < end, in the bar schema."""
        ...

    def last_time(self, symbol: str) -> datetime | None: ...

    def upsert(self, symbol: str, bars: pd.DataFrame) -> MergeStats: ...


class SnapshotStore(Protocol):
    def write(self, key: str, frames: Mapping[str, pd.DataFrame]) -> str:
        """Write once; returns the snapshot location. Existing snapshots are never changed."""
        ...

    def read(self, key: str, symbol: str) -> pd.DataFrame: ...


@dataclass(frozen=True, slots=True)
class SnapshotRecord:
    id: int
    content_hash: str
    symbols: tuple[str, ...]
    from_utc: datetime
    to_utc: datetime
    bars: int
    location: str
    created_at: datetime
    code_version: str


class MarketDataRepository(Protocol):
    def latest_symbol_spec(self, symbol: str) -> SymbolSpec | None: ...

    def add_symbol_spec(self, spec: SymbolSpec, valid_from: datetime) -> None: ...

    def snapshot_by_hash(self, content_hash: str) -> SnapshotRecord | None: ...

    def add_snapshot(
        self,
        record: SnapshotRecord,
        reports: list[QualityReport],
    ) -> SnapshotRecord:
        """Store a snapshot (its id is assigned here) and its quality reports atomically."""
        ...

    def add_spread_profile(
        self,
        symbol: str,
        computed_at: datetime,
        from_utc: datetime,
        to_utc: datetime,
        hours: list[SpreadHourStats],
    ) -> None: ...

    def latest_spread_profile(self, symbol: str) -> list[SpreadHourStats]: ...
