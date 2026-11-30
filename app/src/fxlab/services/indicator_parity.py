"""Indicator parity check against MT5's built-in indicators (FR-25, milestone M2)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

import pandas as pd

from fxlab.indicators.parity import ParityReport, compare
from fxlab.marketdata.ports import BarStore


class ParityError(Exception):
    """The parity check cannot run (missing export or bars)."""


class IndicatorExportSource(Protocol):
    def path(self, symbol: str) -> object: ...

    def read(self, symbol: str) -> pd.DataFrame | None: ...


class IndicatorParityService:
    def __init__(
        self, bars: BarStore, exports: IndicatorExportSource, symbols: Sequence[str]
    ) -> None:
        self._bars = bars
        self._exports = exports
        self._symbols = tuple(symbols)

    def run(self, symbols: Sequence[str] | None = None) -> list[ParityReport]:
        reports = []
        for symbol in symbols or self._symbols:
            exported = self._exports.read(symbol)
            if exported is None:
                raise ParityError(
                    f"no MT5 export for {symbol} at {self._exports.path(symbol)}; "
                    "run the FxLabExportIndicators script in MT5 first"
                )
            bars = self._bars.read(symbol)
            if bars.empty:
                raise ParityError(f"no stored bars for {symbol}; run `fxlab data update` first")
            reports.append(compare(symbol, bars, exported))
        return reports
