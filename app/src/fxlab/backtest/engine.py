"""H1 backtest engine (FR-30 to FR-35) with the EA's hard risk limits (section 6.2).

Timing: a signal is read at the close of bar i and filled at the open of bar i+1 (FR-30).
Prices: bars are Bid; longs buy at Ask (Bid + spread) and exit on Bid, shorts sell at Bid
and exit on Ask. SL/TP are price levels set from the fill price.
Same-bar SL and TP: SL is assumed first and the trade is flagged ambiguous (FR-32).
Gaps: a stop already crossed at the open fills at the open (FR-34).
Limits simulated: RK-01 risk per trade, RK-02 daily loss, RK-03 drawdown halt,
RK-04 one position, RK-05 max lot, RK-09 no entries late on Friday (server time).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd

from fxlab.backtest.costs import CostModel, commission_money, money_per_price_unit
from fxlab.backtest.sizing import position_size
from fxlab.domain.server_time import utc_series_to_server
from fxlab.domain.symbols import SymbolSpec
from fxlab.marketdata.bars import TIME, validate_bars

LONG, SHORT = 1, -1
SIGNAL_DTYPES = {
    "direction": "int8",  # +1 long, -1 short, 0 none; read at the bar's close
    "sl_distance": "float64",  # price units from the fill price; required with a direction
    "tp_distance": "float64",  # price units; NaN = no take-profit
    "exit": "bool",  # close any open position at the next open
}
_FRIDAY = 4
QUOTE_COLUMNS = ("spread_points", "ask_high", "ask_low")
_NO_SLIP_EXITS = frozenset({"tp", "tp_gap"})  # limit fills: no adverse slippage
_LAST_WEEKDAY = 4  # Monday = 0 ... Friday = 4: nights after these days pay swap


@dataclass(frozen=True, slots=True)
class BacktestConfig:
    initial_capital: float = 100.0  # FR-33a: the live account's capital
    risk_fraction: float = 0.025  # RK-01, includes commission
    daily_loss_limit: float = 0.05  # RK-02, of the server day's opening equity
    max_drawdown: float = 0.30  # RK-03, from peak equity: close and halt
    max_lot: float | None = 0.01  # RK-05
    friday_block_hours: int = 2  # RK-09: no entries in Friday's last N server hours


@dataclass(slots=True)
class _Position:
    direction: int
    signal_time: datetime
    entry_bar: int
    entry_time: datetime
    entry_price: float
    lots: float
    sl: float
    tp: float  # NaN when none
    risk_money: float
    commission: float
    execution_cost: float  # spread + slippage paid at entry, in money
    swap: float = 0.0


@dataclass(frozen=True, slots=True)
class BacktestResult:
    trades: pd.DataFrame
    skipped: pd.DataFrame  # signals not taken, with the reason
    equity: pd.Series  # mark-to-market equity at each bar close
    initial_capital: float
    halted_at: datetime | None = None


def empty_signals(bars: pd.DataFrame) -> pd.DataFrame:
    n = len(bars)
    return pd.DataFrame(
        {
            "direction": np.zeros(n, dtype=np.int8),
            "sl_distance": np.full(n, np.nan),
            "tp_distance": np.full(n, np.nan),
            "exit": np.zeros(n, dtype=bool),
        }
    )


def _validate_signals(bars: pd.DataFrame, signals: pd.DataFrame) -> None:
    if len(signals) != len(bars):
        raise ValueError("signals must have one row per bar")
    if set(signals.columns) != set(SIGNAL_DTYPES):
        raise ValueError(f"signal columns must be {sorted(SIGNAL_DTYPES)}")
    direction = signals["direction"].to_numpy()
    if not np.isin(direction, (-1, 0, 1)).all():
        raise ValueError("direction must be -1, 0 or 1")
    sl = signals["sl_distance"].to_numpy(dtype=np.float64)
    active = direction != 0
    if not (np.isfinite(sl[active]) & (sl[active] > 0)).all():
        raise ValueError("every signal needs a positive sl_distance (FR-23)")


class _Engine:
    def __init__(  # noqa: PLR0913 - the whole simulation input
        self,
        bars: pd.DataFrame,
        signals: pd.DataFrame,
        spec: SymbolSpec,
        costs: CostModel,
        config: BacktestConfig,
        *,
        quotes: pd.DataFrame | None,
    ) -> None:
        self.spec, self.costs, self.config = spec, costs, config
        times = bars[TIME]
        server = utc_series_to_server(times)
        self.time: list[datetime] = list(times.dt.to_pydatetime())
        self.day: list[int] = server.to_numpy().astype("datetime64[D]").astype(np.int64).tolist()
        self.server_hour: list[int] = server.dt.hour.tolist()
        self.server_weekday: list[int] = server.dt.day_of_week.tolist()
        self.open: list[float] = bars["open"].tolist()
        self.high: list[float] = bars["high"].tolist()
        self.low: list[float] = bars["low"].tolist()
        self.close: list[float] = bars["close"].tolist()
        if quotes is None:
            hours = times.dt.hour.to_numpy()
            spread = (np.asarray(costs.spread_points_by_hour) * spec.point)[hours]
            ask_high = bars["high"].to_numpy() + spread
            ask_low = bars["low"].to_numpy() + spread
        else:
            spread = quotes["spread_points"].to_numpy(dtype=np.float64) * spec.point
            ask_high = quotes["ask_high"].to_numpy(dtype=np.float64)
            ask_low = quotes["ask_low"].to_numpy(dtype=np.float64)
        self.spread: list[float] = spread.tolist()  # at the bar's open
        self.ask_high: list[float] = ask_high.tolist()
        self.ask_low: list[float] = ask_low.tolist()
        self.slip = costs.slippage_points * spec.point
        self.direction: list[int] = signals["direction"].astype(int).tolist()
        self.sl_distance: list[float] = signals["sl_distance"].astype(float).tolist()
        self.tp_distance: list[float] = signals["tp_distance"].astype(float).tolist()
        self.exit_flag: list[bool] = signals["exit"].astype(bool).tolist()

        self.balance = config.initial_capital
        self.position: _Position | None = None
        self.trades: list[dict[str, object]] = []
        self.skipped: list[dict[str, object]] = []
        self.equity: list[float] = []
        self.halted_at: datetime | None = None

    # ------------------------------------------------------------------ helpers

    def _value(self, price: float) -> float:
        return money_per_price_unit(self.spec, price)

    def _skip(self, i: int, reason: str) -> None:
        self.skipped.append(
            {"signal_time": self.time[i], "direction": self.direction[i], "reason": reason}
        )

    def _floating(self, i: int) -> float:
        pos = self.position
        if pos is None:
            return 0.0
        exit_price = self.close[i] if pos.direction == LONG else self.close[i] + self.spread[i]
        move = (exit_price - pos.entry_price) * pos.direction
        return move * self._value(exit_price) * pos.lots + pos.swap

    # ------------------------------------------------------------------ position events

    def _open(self, i: int, signal_bar: int) -> None:
        direction = self.direction[signal_bar]
        o, spread = self.open[i], self.spread[i]
        fill = o + spread + self.slip if direction == LONG else o - self.slip
        sizing = position_size(
            spec=self.spec,
            equity=self.balance,
            risk_fraction=self.config.risk_fraction,
            sl_distance=self.sl_distance[signal_bar],
            price=fill,
            commission_per_lot_side=self.costs.commission_per_lot_side,
            max_lot=self.config.max_lot,
        )
        if sizing.rejected:
            self._skip(signal_bar, sizing.rejected)
            return
        sl_dist, tp_dist = self.sl_distance[signal_bar], self.tp_distance[signal_bar]
        # Order prices are rounded to the quote's digits, as the EA must send them.
        digits = self.spec.digits
        sl = round(fill - direction * sl_dist, digits)
        tp = round(fill + direction * tp_dist, digits) if math.isfinite(tp_dist) else math.nan
        # The server refuses a stop on the wrong side of the current quote (retcode 10016).
        stops_gap = self.spec.stops_level * self.spec.point
        if (sl >= o - stops_gap) if direction == LONG else (sl <= o + spread + stops_gap):
            self._skip(signal_bar, "invalid_stops")
            return
        commission = commission_money(sizing.lots, self.costs.commission_per_lot_side)
        paid = (spread if direction == LONG else 0.0) + self.slip
        self.balance -= commission
        self.position = _Position(
            direction=direction,
            signal_time=self.time[signal_bar],
            entry_bar=i,
            entry_time=self.time[i],
            entry_price=fill,
            lots=sizing.lots,
            sl=sl,
            tp=tp,
            risk_money=sizing.risk_money,
            commission=commission,
            execution_cost=paid * self._value(fill) * sizing.lots,
        )

    def _close(self, i: int, price: float, reason: str, *, ambiguous: bool = False) -> None:
        pos = self.position
        assert pos is not None  # noqa: S101
        exit_commission = commission_money(pos.lots, self.costs.commission_per_lot_side)
        paid = (self.spread[i] if pos.direction == SHORT else 0.0) + (
            0.0 if reason in _NO_SLIP_EXITS else self.slip
        )
        gross = (price - pos.entry_price) * pos.direction * self._value(price) * pos.lots
        self.balance += gross - exit_commission + pos.swap
        net = gross - pos.commission - exit_commission + pos.swap
        self.trades.append(
            {
                "signal_time": pos.signal_time,
                "entry_time": pos.entry_time,
                "exit_time": self.time[i],
                "direction": pos.direction,
                "lots": pos.lots,
                "entry_price": pos.entry_price,
                "exit_price": price,
                "sl": pos.sl,
                "tp": pos.tp,
                "exit_reason": reason,
                "ambiguous": ambiguous,
                "gross_pnl": gross,
                "commission": pos.commission + exit_commission,
                "execution_cost": pos.execution_cost + paid * self._value(price) * pos.lots,
                "swap": pos.swap,
                "net_pnl": net,
                "risk_money": pos.risk_money,
                "r_multiple": net / pos.risk_money,
                "bars_held": i - pos.entry_bar + 1,
            }
        )
        self.position = None

    def _charge_swaps(self, i: int, previous_day: int) -> None:
        pos = self.position
        if pos is None:
            return
        points = (
            self.costs.swap_long_points if pos.direction == LONG else self.costs.swap_short_points
        )
        per_night = points * self.spec.point * self._value(self.close[i - 1]) * pos.lots
        triple = (self.costs.triple_swap_weekday - 1) % 7  # MT5 Sunday=0 -> Python Monday=0
        for day in range(previous_day, self.day[i]):
            weekday = (day + 3) % 7  # 1970-01-01 was a Thursday
            if weekday <= _LAST_WEEKDAY:
                pos.swap += per_night * (3 if weekday == triple else 1)

    def _manage(self, i: int) -> None:
        """Gap and intrabar stop/target checks for the open position on bar i."""
        pos = self.position
        if pos is None:
            return
        spread = self.spread[i]
        has_tp = not math.isnan(pos.tp)
        if pos.direction == LONG:
            o, hi, lo = self.open[i], self.high[i], self.low[i]
            if i > pos.entry_bar and o <= pos.sl:
                self._close(i, o - self.slip, "sl_gap")
            elif i > pos.entry_bar and has_tp and o >= pos.tp:
                self._close(i, o, "tp_gap")
            elif lo <= pos.sl:
                self._close(i, pos.sl - self.slip, "sl", ambiguous=has_tp and hi >= pos.tp)
            elif has_tp and hi >= pos.tp:
                self._close(i, pos.tp, "tp")
        else:
            o, hi, lo = self.open[i] + spread, self.ask_high[i], self.ask_low[i]
            if i > pos.entry_bar and o >= pos.sl:
                self._close(i, o + self.slip, "sl_gap")
            elif i > pos.entry_bar and has_tp and o <= pos.tp:
                self._close(i, o, "tp_gap")
            elif hi >= pos.sl:
                self._close(i, pos.sl + self.slip, "sl", ambiguous=has_tp and lo <= pos.tp)
            elif has_tp and lo <= pos.tp:
                self._close(i, pos.tp, "tp")

    def _market_exit_price(self, i: int, price: float) -> float:
        assert self.position is not None  # noqa: S101
        if self.position.direction == LONG:
            return price - self.slip
        return price + self.spread[i] + self.slip

    def _entry_blocked(self, i: int) -> bool:
        block = self.config.friday_block_hours
        return self.server_weekday[i] == _FRIDAY and self.server_hour[i] >= 24 - block

    def _fill_entry(self, i: int, signal_bar: int) -> None:
        if self.position is not None:
            self._skip(signal_bar, "position_open")
        elif self._entry_blocked(i):
            self._skip(signal_bar, "weekend_block")
        else:
            self._open(i, signal_bar)

    def _signal_rejection(self, i: int, *, daily_blocked: bool, exiting: bool) -> str | None:
        """Why the signal at the close of bar i cannot be queued, or None."""
        if self.halted_at is not None:
            return "halted"
        if i == len(self.time) - 1:
            return "end_of_data"
        if daily_blocked:
            return "daily_loss"
        if self.position is not None and not exiting:
            return "position_open"
        return None

    # ------------------------------------------------------------------ main loop

    def run(self) -> BacktestResult:
        n = len(self.time)
        peak = day_start_equity = self.config.initial_capital
        daily_blocked = False
        pending_entry: int | None = None  # index of the signal bar
        pending_exit = False

        for i in range(n):
            if i > 0 and self.day[i] != self.day[i - 1]:
                self._charge_swaps(i, self.day[i - 1])
                day_start_equity = self.equity[-1]
                daily_blocked = False

            if pending_exit and self.position is not None:
                self._close(i, self._market_exit_price(i, self.open[i]), "exit_signal")
            if pending_entry is not None:
                self._fill_entry(i, pending_entry)
            pending_entry, pending_exit = None, False

            self._manage(i)

            equity = self.balance + self._floating(i)
            peak = max(peak, equity)
            if self.halted_at is None and equity <= peak * (1 - self.config.max_drawdown):
                if self.position is not None:
                    self._close(i, self._market_exit_price(i, self.close[i]), "halt")
                    equity = self.balance
                self.halted_at = self.time[i]
            if day_start_equity - equity >= day_start_equity * self.config.daily_loss_limit:
                daily_blocked = True
            self.equity.append(equity)

            pending_exit = self.exit_flag[i] and self.position is not None
            if self.direction[i] != 0:
                reason = self._signal_rejection(
                    i, daily_blocked=daily_blocked, exiting=pending_exit
                )
                if reason:
                    self._skip(i, reason)
                else:
                    pending_entry = i

        if self.position is not None:
            self._close(n - 1, self._market_exit_price(n - 1, self.close[n - 1]), "end")
            self.equity[-1] = self.balance

        trades = pd.DataFrame(self.trades, columns=TRADE_COLUMNS)
        skipped = pd.DataFrame(self.skipped, columns=["signal_time", "direction", "reason"])
        return BacktestResult(
            trades=trades,
            skipped=skipped,
            equity=pd.Series(self.equity, index=pd.DatetimeIndex(self.time), name="equity"),
            initial_capital=self.config.initial_capital,
            halted_at=self.halted_at,
        )


TRADE_COLUMNS = [
    "signal_time",
    "entry_time",
    "exit_time",
    "direction",
    "lots",
    "entry_price",
    "exit_price",
    "sl",
    "tp",
    "exit_reason",
    "ambiguous",
    "gross_pnl",
    "commission",
    "execution_cost",
    "swap",
    "net_pnl",
    "risk_money",
    "r_multiple",
    "bars_held",
]


def run_backtest(  # noqa: PLR0913 - quotes is the optional parity input
    bars: pd.DataFrame,
    signals: pd.DataFrame,
    spec: SymbolSpec,
    costs: CostModel,
    config: BacktestConfig | None = None,
    *,
    quotes: pd.DataFrame | None = None,
) -> BacktestResult:
    """``quotes`` (optional, one row per bar): ``spread_points`` at the bar's open and the
    bar's ``ask_high`` / ``ask_low``, as the Strategy Tester saw them; they replace the hourly
    spread profile (used for the G-4 parity run, where both sides must see the same prices).
    """
    validate_bars(bars)
    _validate_signals(bars, signals)
    if bars.empty:
        raise ValueError("no bars to backtest")
    if quotes is not None and (
        len(quotes) != len(bars) or quotes[list(QUOTE_COLUMNS)].isna().any().any()
    ):
        raise ValueError(f"quotes need {QUOTE_COLUMNS} for every bar")
    return _Engine(bars, signals, spec, costs, config or BacktestConfig(), quotes=quotes).run()
