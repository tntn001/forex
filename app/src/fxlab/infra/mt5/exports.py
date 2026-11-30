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


class StrategyExportReader:
    """Reads the trade and skipped-signal files FxLabSpikeEA writes in the Strategy Tester."""

    def __init__(self, common_files_dir: Path) -> None:
        self._dir = common_files_dir / PARITY_DIR

    def path(self, kind: str, symbol: str, tag: str) -> Path:
        return self._dir / f"ea_{kind}_{symbol}_{tag}.csv"

    def clear(self, symbol: str, tag: str) -> None:
        """Remove earlier outputs so a failed run cannot be mistaken for a fresh one."""
        for kind in ("trades", "skipped"):
            self.path(kind, symbol, tag).unlink(missing_ok=True)

    def read_trades(self, symbol: str, tag: str) -> pd.DataFrame | None:
        path = self.path("trades", symbol, tag)
        if not path.is_file():
            return None
        frame = pd.read_csv(path, dtype={"entry_time": "int64", "exit_time": "int64"})
        for column in ("entry_time", "exit_time"):
            frame[column] = server_series_to_utc(pd.to_datetime(frame[column], unit="s"))
        frame["net_pnl"] = frame["profit"] + frame["commission"] + frame["swap"]
        return frame

    def read_skipped(self, symbol: str, tag: str) -> pd.DataFrame | None:
        path = self.path("skipped", symbol, tag)
        if not path.is_file():
            return None
        frame = pd.read_csv(path, dtype={"signal_time": "int64"})
        frame["signal_time"] = server_series_to_utc(pd.to_datetime(frame["signal_time"], unit="s"))
        return frame
