"""Parquet storage for H1 bars and snapshots (section 7.1).

Live bars:  <root>/bars/H1/<SYMBOL>/<YEAR>.parquet, one file per symbol and UTC year.
Snapshots:  <root>/snapshots/<KEY>/<SYMBOL>.parquet, written once and never changed.
Every write goes to a temporary file first and is moved into place, so a crash never
leaves a half-written file behind.
"""

from __future__ import annotations

import shutil
import uuid
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Final

import pandas as pd

from fxlab.marketdata.bars import TIME, MergeStats, empty_bars, merge_bars, normalize_bars

_COMPRESSION: Final = "zstd"


def _write_parquet(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        frame.to_parquet(tmp, engine="pyarrow", compression=_COMPRESSION, index=False)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _read_parquet(path: Path) -> pd.DataFrame:
    return normalize_bars(pd.read_parquet(path, engine="pyarrow"))


class ParquetBarStore:
    def __init__(self, root: Path) -> None:
        self._root = root / "bars" / "H1"

    def _symbol_dir(self, symbol: str) -> Path:
        return self._root / symbol

    def _year_files(self, symbol: str) -> list[Path]:
        folder = self._symbol_dir(symbol)
        if not folder.is_dir():
            return []
        return sorted(folder.glob("[0-9][0-9][0-9][0-9].parquet"), key=lambda p: int(p.stem))

    def read(
        self, symbol: str, start: datetime | None = None, end: datetime | None = None
    ) -> pd.DataFrame:
        files = [
            f
            for f in self._year_files(symbol)
            if (start is None or int(f.stem) >= start.year)
            and (end is None or int(f.stem) <= end.year)
        ]
        if not files:
            return empty_bars()
        frame = pd.concat([_read_parquet(f) for f in files], ignore_index=True)
        if start is not None:
            frame = frame[frame[TIME] >= start]
        if end is not None:
            frame = frame[frame[TIME] < end]
        return frame.reset_index(drop=True)

    def last_time(self, symbol: str) -> datetime | None:
        files = self._year_files(symbol)
        if not files:
            return None
        last: datetime = _read_parquet(files[-1])[TIME].iloc[-1].to_pydatetime()
        return last

    def upsert(self, symbol: str, bars: pd.DataFrame) -> MergeStats:
        added = revised = 0
        for year, part in bars.groupby(bars[TIME].dt.year, sort=True):
            path = self._symbol_dir(symbol) / f"{year}.parquet"
            existing = _read_parquet(path) if path.exists() else empty_bars()
            merged, stats = merge_bars(existing, part.reset_index(drop=True))
            if stats.added or stats.revised:
                _write_parquet(merged, path)
            added += stats.added
            revised += stats.revised
        return MergeStats(added=added, revised=revised)


class ParquetSnapshotStore:
    def __init__(self, root: Path) -> None:
        self._root = root / "snapshots"

    def write(self, key: str, frames: Mapping[str, pd.DataFrame]) -> str:
        final = self._root / key
        if final.exists():
            return str(final)
        tmp = self._root / f".{key}.{uuid.uuid4().hex}.tmp"
        try:
            for symbol, frame in frames.items():
                _write_parquet(frame, tmp / f"{symbol}.parquet")
            tmp.rename(final)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return str(final)

    def read(self, key: str, symbol: str) -> pd.DataFrame:
        return _read_parquet(self._root / key / f"{symbol}.parquet")
