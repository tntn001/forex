"""Test doubles and synthetic market data."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from fxlab.domain.server_time import server_series_to_utc, utc_series_to_server, utc_to_server
from fxlab.domain.symbols import SymbolSpec
from fxlab.indicators.parity import EXPORT_COLUMNS, _python_indicators
from fxlab.marketdata.bars import TIME, normalize_bars
from fxlab.marketdata.ports import TerminalStatus

EURUSD = SymbolSpec(
    symbol="EURUSD",
    digits=5,
    point=0.00001,
    contract_size=100_000.0,
    tick_value=1.0,
    tick_size=0.00001,
    volume_min=0.01,
    volume_max=200.0,
    volume_step=0.01,
    stops_level=0,
    freeze_level=0,
    swap_long=-7.9,
    swap_short=1.2,
    swap_mode=1,
    swap_rollover3days=3,
    currency_base="EUR",
    currency_profit="USD",
    currency_margin="EUR",
)


def trading_bars(start_utc: datetime, end_utc: datetime, seed: int = 0) -> pd.DataFrame:
    """H1 bars for every server-clock weekday hour in [start_utc, end_utc)."""
    server = pd.Series(
        pd.date_range(utc_to_server(start_utc), utc_to_server(end_utc), freq="h", inclusive="left")
    )
    server = server[server.dt.day_of_week < 5].reset_index(drop=True)
    rng = np.random.default_rng(seed)
    close = 1.1 * np.exp(np.cumsum(rng.normal(0, 0.0007, len(server))))
    open_ = np.concatenate([[1.1], close[:-1]])
    wiggle = np.abs(rng.normal(0, 0.0004, len(server)))
    frame = pd.DataFrame(
        {
            TIME: server_series_to_utc(server),
            "open": open_,
            "high": np.maximum(open_, close) + wiggle,
            "low": np.minimum(open_, close) - wiggle,
            "close": close,
            "tick_volume": rng.integers(100, 5000, len(server)),
            "spread": np.zeros(len(server), dtype=np.int32),
        }
    )
    return normalize_bars(frame)


class FakeGateway:
    """In-memory MarketDataGateway: serves a fixed bar history and generated ticks."""

    def __init__(self, bars: dict[str, pd.DataFrame], spec: SymbolSpec = EURUSD) -> None:
        self.bars = bars
        self.specs = {symbol: replace(spec, symbol=symbol) for symbol in bars}
        self.closed = False
        self.bar_requests: list[tuple[str, datetime, datetime]] = []

    def status(self, probe_symbol: str) -> TerminalStatus:
        return TerminalStatus(
            terminal_build=1,
            company="Test Co",
            server="Test-Demo",
            account_currency="USD",
            leverage=100,
            balance=200.0,
            margin_mode="hedging",
            algo_trading_enabled=False,
            measured_server_offset=timedelta(hours=2),
        )

    def symbol_spec(self, symbol: str) -> SymbolSpec:
        return self.specs[symbol]

    def h1_bars(self, symbol: str, start_utc: datetime, end_utc: datetime) -> pd.DataFrame:
        self.bar_requests.append((symbol, start_utc, end_utc))
        frame = self.bars[symbol]
        mask = (frame[TIME] >= start_utc) & (frame[TIME] < end_utc)
        return frame[mask].reset_index(drop=True)

    def ticks(self, symbol: str, start_utc: datetime, end_utc: datetime) -> pd.DataFrame:
        times = pd.Series(pd.date_range(start_utc, end_utc, freq="10min", inclusive="left"))
        spread_points = np.where(times.dt.hour == 22, 40, 1)
        bid = np.full(len(times), 1.1)
        return pd.DataFrame(
            {TIME: times, "bid": bid, "ask": bid + spread_points * self.specs[symbol].point}
        )

    def close(self) -> None:
        self.closed = True


def utc(  # noqa: PLR0913, PLR0917 - mirrors the datetime constructor
    year: int,
    month: int,
    day: int,
    hour: int = 0,
    minute: int = 0,
    second: int = 0,
    microsecond: int = 0,
) -> datetime:
    return datetime(year, month, day, hour, minute, second, microsecond, tzinfo=UTC)


# ---------------------------------------------------------------------- frames and MT5 exports


def mt5_like_export(bars: pd.DataFrame, last: int = 800) -> pd.DataFrame:
    """What the MQL5 script would write: the last bars, computed on the whole history."""
    values = pd.DataFrame(_python_indicators(bars))
    frame = pd.concat([bars[[TIME, "open", "high", "low", "close"]], values], axis=1)
    return frame.iloc[-last:].reset_index(drop=True)[list(EXPORT_COLUMNS)]


def bump(frame: pd.DataFrame, row: int, column: str, delta: float) -> None:
    values = frame[column].to_numpy().copy()
    values[row] += delta
    frame[column] = values


def write_csv(frame: pd.DataFrame, path: Path) -> None:
    out = frame.copy()
    server = utc_series_to_server(out[TIME])
    out[TIME] = (server - pd.Timestamp("1970-01-01")) // pd.Timedelta(seconds=1)
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False, float_format="%.10f")


def ohlc_bars(rows: list[tuple[float, float, float, float]], start_utc: datetime) -> pd.DataFrame:
    """Bars with the given (open, high, low, close) on consecutive trading hours."""
    weeks = len(rows) // 100 + 2
    times = trading_bars(start_utc, start_utc + timedelta(weeks=weeks))[TIME][: len(rows)]
    o, h, low, c = (list(col) for col in zip(*rows, strict=True))
    frame = pd.DataFrame(
        {
            TIME: times.reset_index(drop=True),
            "open": o,
            "high": h,
            "low": low,
            "close": c,
            "tick_volume": np.full(len(rows), 100),
            "spread": np.zeros(len(rows), dtype=np.int32),
        }
    )
    return normalize_bars(frame)
