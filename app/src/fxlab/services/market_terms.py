"""Stored inputs shared by the research use cases: snapshots, symbol terms, spreads."""

from __future__ import annotations

from typing import Protocol

import pandas as pd

from fxlab.backtest.costs import DEFAULT_SLIPPAGE_POINTS, HOURS, CostModel
from fxlab.domain.symbols import SymbolSpec
from fxlab.marketdata.ports import SnapshotRecord
from fxlab.marketdata.spread import SpreadHourStats


class ResearchInputError(Exception):
    """A stored input (snapshot, symbol terms, spread profile) is missing."""


class SnapshotCatalog(Protocol):
    def find_snapshot(self, hash_prefix: str | None) -> SnapshotRecord | None: ...

    def snapshot_by_id(self, snapshot_id: int) -> SnapshotRecord | None: ...

    def latest_symbol_spec(self, symbol: str) -> SymbolSpec | None: ...

    def latest_spread_profile(self, symbol: str) -> list[SpreadHourStats]: ...


class SnapshotBars(Protocol):
    def read(self, key: str, symbol: str) -> pd.DataFrame: ...


def snapshot_key(record: SnapshotRecord) -> str:
    """Folder key of a snapshot's Parquet files (see MarketDataService.create_snapshot)."""
    return record.content_hash[:16]


def find_snapshot(catalog: SnapshotCatalog, hash_prefix: str | None) -> SnapshotRecord:
    record = catalog.find_snapshot(hash_prefix)
    if record is None:
        wanted = f"matching {hash_prefix!r}" if hash_prefix else "at all"
        raise ResearchInputError(
            f"no single data snapshot {wanted}; run `fxlab data snapshot` first"
        )
    return record


def snapshot_bars(bars: SnapshotBars, record: SnapshotRecord, symbol: str) -> pd.DataFrame:
    if symbol not in record.symbols:
        raise ResearchInputError(f"snapshot {record.content_hash[:12]} has no {symbol}")
    return bars.read(snapshot_key(record), symbol)


def symbol_spec(catalog: SnapshotCatalog, symbol: str) -> SymbolSpec:
    spec = catalog.latest_symbol_spec(symbol)
    if spec is None:
        raise ResearchInputError(f"no symbol terms for {symbol}; run `fxlab data update`")
    return spec


def spread_profile(catalog: SnapshotCatalog, symbol: str) -> list[SpreadHourStats]:
    profile = catalog.latest_spread_profile(symbol)
    if len(profile) != HOURS:
        raise ResearchInputError(
            f"no complete spread profile for {symbol}; run `fxlab data spread`"
        )
    return profile


def cost_model(
    catalog: SnapshotCatalog,
    symbol: str,
    commission_per_lot_side: float,
    slippage_points: float = DEFAULT_SLIPPAGE_POINTS,
) -> tuple[SymbolSpec, CostModel]:
    """Terms and FR-31 costs: the measured mean spread by UTC hour, commission, slippage."""
    spec = symbol_spec(catalog, symbol)
    profile = spread_profile(catalog, symbol)
    return spec, CostModel.for_symbol(
        spec,
        tuple(h.mean_points for h in profile),
        commission_per_lot_side=commission_per_lot_side,
        slippage_points=slippage_points,
    )
