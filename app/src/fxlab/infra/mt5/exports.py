"""Reads files the FX Lab MQL5 tools write to MT5's Common/Files/fxapp folder."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from fxlab.domain.server_time import server_series_to_utc
from fxlab.marketdata.bars import TIME

PARITY_DIR = Path("fxapp") / "parity"


class IndicatorExportReader:
    def __init__(self, common_files_dir: Path) -> None:
        self._dir = common_files_dir / PARITY_DIR

    def path(self, symbol: str) -> Path:
        return self._dir / f"indicators_{symbol}_H1.csv"

    def read(self, symbol: str) -> pd.DataFrame | None:
        """The export for ``symbol`` with times converted to UTC, or None if absent."""
        path = self.path(symbol)
        if not path.is_file():
            return None
        frame = pd.read_csv(path, dtype={TIME: "int64"})
        frame[TIME] = server_series_to_utc(pd.to_datetime(frame[TIME], unit="s"))
        return frame
