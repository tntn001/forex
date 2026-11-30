"""Backtest metrics (section 5.6). Every figure is after costs.

``gross_pnl`` in the trades table is measured at fill prices, so it already includes the
spread and slippage reported in ``execution_cost``. Costs here are commission, spread,
slippage and net swap paid.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import timedelta

import numpy as np
import pandas as pd

from fxlab.backtest.engine import BacktestResult

TRADING_DAYS_PER_YEAR = 252
_DAYS_PER_MONTH = 365.25 / 12


@dataclass(frozen=True, slots=True)
class Metrics:
    trades: int
    trades_per_month: float
    expectancy_r: float
    expectancy_money: float
    profit_factor: float  # inf with no losing trade, NaN with no trades
    max_drawdown_pct: float  # from peak equity, 0..100
    max_drawdown_recovery: timedelta | None  # peak to new peak; None if not recovered
    win_rate: float
    avg_win: float
    avg_loss: float  # negative
    sharpe_daily: float  # annualised with sqrt(252)
    sortino_daily: float
    net_profit: float
    total_costs: float
    cost_to_gross: float  # costs / profit before costs; inf when that profit <= 0
    ambiguous_trades: int  # same-bar SL and TP (FR-32)
    halted: bool

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _drawdown(equity: pd.Series) -> tuple[float, timedelta | None]:
    if equity.empty:
        return 0.0, None
    values = equity.to_numpy(dtype=np.float64)
    peaks = np.maximum.accumulate(values)
    depth = 1.0 - values / peaks
    trough = int(np.argmax(depth))
    if depth[trough] <= 0:
        return 0.0, None
    times = equity.index
    peak_at = int(np.flatnonzero(values[: trough + 1] == peaks[trough])[-1])
    recovered = np.flatnonzero(values[trough:] >= peaks[trough])
    recovery = times[trough + int(recovered[0])] - times[peak_at] if len(recovered) else None
    return float(depth[trough] * 100), recovery


def _daily_ratios(equity: pd.Series, initial_capital: float) -> tuple[float, float]:
    daily = equity.groupby(pd.DatetimeIndex(equity.index).normalize()).last()
    returns = daily.pct_change().fillna(daily.iloc[0] / initial_capital - 1).to_numpy()
    if len(returns) < 2:
        return math.nan, math.nan
    scale = math.sqrt(TRADING_DAYS_PER_YEAR)
    std = returns.std(ddof=1)
    sharpe = returns.mean() / std * scale if std > 0 else math.nan
    downside = np.sqrt(np.mean(np.minimum(returns, 0.0) ** 2))
    sortino = returns.mean() / downside * scale if downside > 0 else math.nan
    return float(sharpe), float(sortino)


def compute_metrics(result: BacktestResult) -> Metrics:
    trades = result.trades
    count = len(trades)
    net = trades["net_pnl"].to_numpy(dtype=np.float64)
    wins, losses = net[net > 0], net[net <= 0]
    costs = float((trades["commission"] + trades["execution_cost"] - trades["swap"]).sum())
    net_profit = float(net.sum())
    before_costs = net_profit + costs
    span = result.equity.index[-1] - result.equity.index[0] if len(result.equity) else None
    months = span / timedelta(days=_DAYS_PER_MONTH) if span else 0.0
    max_dd, recovery = _drawdown(result.equity)
    sharpe, sortino = _daily_ratios(result.equity, result.initial_capital)
    loss_sum = -losses.sum()
    if count == 0:
        profit_factor = math.nan
    elif loss_sum > 0:
        profit_factor = float(wins.sum() / loss_sum)
    else:
        profit_factor = math.inf
    return Metrics(
        trades=count,
        trades_per_month=count / months if months > 0 else math.nan,
        expectancy_r=float(trades["r_multiple"].mean()) if count else math.nan,
        expectancy_money=float(net.mean()) if count else math.nan,
        profit_factor=profit_factor,
        max_drawdown_pct=max_dd,
        max_drawdown_recovery=recovery,
        win_rate=len(wins) / count if count else math.nan,
        avg_win=float(wins.mean()) if len(wins) else math.nan,
        avg_loss=float(losses.mean()) if len(losses) else math.nan,
        sharpe_daily=sharpe,
        sortino_daily=sortino,
        net_profit=net_profit,
        total_costs=costs,
        cost_to_gross=costs / before_costs if before_costs > 0 else math.inf,
        ambiguous_trades=int(trades["ambiguous"].sum()) if count else 0,
        halted=result.halted_at is not None,
    )
