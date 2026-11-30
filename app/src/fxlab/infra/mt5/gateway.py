"""Read-only MT5 gateway over the MetaTrader5 Python API (FR-01, FR-08).

Safety: this module only reads. It must never call order_send, order_check or any other
trading function; a test scans the source tree to enforce that.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import MetaTrader5 as mt5  # noqa: N813 - conventional alias
import pandas as pd

from fxlab.config import Mt5Settings
from fxlab.domain.server_time import server_series_to_utc, utc_to_server
from fxlab.domain.symbols import SymbolSpec
from fxlab.marketdata.bars import TIME, empty_bars, normalize_bars
from fxlab.marketdata.ports import GatewayError, TerminalStatus

log = logging.getLogger(__name__)

MAX_BACKOFF_SECONDS = 30.0
# A tick younger than this is taken as live when measuring the server's UTC offset.
FRESH_TICK_SECONDS = 300
_MARGIN_MODES = {
    mt5.ACCOUNT_MARGIN_MODE_RETAIL_NETTING: "netting",
    mt5.ACCOUNT_MARGIN_MODE_EXCHANGE: "exchange",
    mt5.ACCOUNT_MARGIN_MODE_RETAIL_HEDGING: "hedging",
}


class Mt5Error(GatewayError):
    """The MT5 terminal could not be reached or refused a request."""


def _as_mt5_time(utc: datetime) -> datetime:
    """MT5 reads request datetimes as server wall-clock time encoded as UTC."""
    return utc_to_server(utc).replace(tzinfo=UTC)


class Mt5Gateway:
    """Connects lazily on first use; reconnects with exponential backoff when the link drops."""

    def __init__(
        self,
        settings: Mt5Settings,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._settings = settings
        self._sleep = sleep
        self._clock = clock
        self._connected = False

    # ------------------------------------------------------------------ connection

    def _connect(self) -> None:
        kwargs: dict[str, Any] = {"timeout": self._settings.timeout_ms}
        if self._settings.terminal_path is not None:
            kwargs["path"] = str(self._settings.terminal_path)
        delay = 1.0
        attempts = self._settings.max_connect_attempts
        for attempt in range(1, attempts + 1):
            if mt5.initialize(**kwargs):
                self._connected = True
                log.info("connected to MT5", extra={"attempt": attempt})
                return
            error = mt5.last_error()
            mt5.shutdown()
            log.warning("MT5 connect failed", extra={"attempt": attempt, "mt5_error": error})
            if attempt < attempts:
                self._sleep(delay)
                delay = min(delay * 2, MAX_BACKOFF_SECONDS)
        log.error("MT5 unreachable", extra={"attempts": attempts})
        raise Mt5Error(f"cannot connect to the MT5 terminal after {attempts} attempts")

    def _call(self, name: str, *args: Any) -> Any:
        """Call an MT5 function; on failure reconnect once if the terminal link dropped."""
        for retry in (False, True):
            if not self._connected:
                self._connect()
            result = getattr(mt5, name)(*args)
            if result is not None:
                return result
            error = mt5.last_error()
            if retry or mt5.terminal_info() is not None:
                raise Mt5Error(f"{name}{args!r} failed: {error}")
            log.warning("MT5 link lost, reconnecting", extra={"mt5_error": error})
            self._connected = False
            mt5.shutdown()
        raise AssertionError("unreachable")  # pragma: no cover

    def close(self) -> None:
        if self._connected:
            mt5.shutdown()
            self._connected = False

    # ------------------------------------------------------------------ reads

    def status(self, probe_symbol: str) -> TerminalStatus:
        terminal = self._call("terminal_info")
        account = self._call("account_info")
        tick = self._call("symbol_info_tick", probe_symbol)
        lag = tick.time - self._clock().timestamp()
        offset_hours = round(lag / 3600)
        tick_age = offset_hours * 3600 - lag
        measured = timedelta(hours=offset_hours) if -60 <= tick_age <= FRESH_TICK_SECONDS else None
        return TerminalStatus(
            terminal_build=int(terminal.build),
            company=str(account.company),
            server=str(account.server),
            account_currency=str(account.currency),
            leverage=int(account.leverage),
            balance=float(account.balance),
            margin_mode=_MARGIN_MODES.get(account.margin_mode, str(account.margin_mode)),
            algo_trading_enabled=bool(terminal.trade_allowed),
            measured_server_offset=measured,
        )

    def symbol_spec(self, symbol: str) -> SymbolSpec:
        info = self._call("symbol_info", symbol)
        return SymbolSpec(
            symbol=str(info.name),
            digits=int(info.digits),
            point=float(info.point),
            contract_size=float(info.trade_contract_size),
            tick_value=float(info.trade_tick_value),
            tick_size=float(info.trade_tick_size),
            volume_min=float(info.volume_min),
            volume_max=float(info.volume_max),
            volume_step=float(info.volume_step),
            stops_level=int(info.trade_stops_level),
            freeze_level=int(info.trade_freeze_level),
            swap_long=float(info.swap_long),
            swap_short=float(info.swap_short),
            swap_mode=int(info.swap_mode),
            swap_rollover3days=int(info.swap_rollover3days),
            currency_base=str(info.currency_base),
            currency_profit=str(info.currency_profit),
            currency_margin=str(info.currency_margin),
        )

    def h1_bars(self, symbol: str, start_utc: datetime, end_utc: datetime) -> pd.DataFrame:
        rates = self._call(
            "copy_rates_range",
            symbol,
            mt5.TIMEFRAME_H1,
            _as_mt5_time(start_utc),
            _as_mt5_time(end_utc),
        )
        frame = pd.DataFrame(rates)
        if frame.empty:
            return empty_bars()
        frame[TIME] = server_series_to_utc(pd.to_datetime(frame["time"], unit="s"))
        bars = normalize_bars(frame)
        bars = bars[(bars[TIME] >= start_utc) & (bars[TIME] < end_utc)]
        duplicates = int(bars[TIME].duplicated().sum())
        if duplicates:
            log.warning("duplicate bars from MT5", extra={"symbol": symbol, "bars": duplicates})
            bars = bars.drop_duplicates(TIME, keep="last")
        return bars.reset_index(drop=True)

    def ticks(self, symbol: str, start_utc: datetime, end_utc: datetime) -> pd.DataFrame:
        raw = self._call(
            "copy_ticks_range",
            symbol,
            _as_mt5_time(start_utc),
            _as_mt5_time(end_utc),
            mt5.COPY_TICKS_INFO,
        )
        frame = pd.DataFrame(raw)
        if frame.empty:
            return pd.DataFrame(
                {
                    TIME: pd.Series(dtype="datetime64[ns, UTC]"),
                    "bid": pd.Series(dtype="float64"),
                    "ask": pd.Series(dtype="float64"),
                }
            )
        times = server_series_to_utc(pd.to_datetime(frame["time_msc"], unit="ms"))
        out = pd.DataFrame({TIME: times, "bid": frame["bid"], "ask": frame["ask"]})
        return out[(out[TIME] >= start_utc) & (out[TIME] < end_utc)].reset_index(drop=True)
