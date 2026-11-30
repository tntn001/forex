from __future__ import annotations

import math
from datetime import timedelta

import pandas as pd
import pytest

from fxlab.backtest.engine import TRADE_COLUMNS, BacktestResult
from fxlab.backtest.metrics import compute_metrics


def result(net: list[float], equity: list[float], halted: bool = False) -> BacktestResult:
    count = len(net)
    trades = pd.DataFrame({column: [0.0] * count for column in TRADE_COLUMNS})
    trades["net_pnl"] = net
    trades["r_multiple"] = [x / 1.0 for x in net]
    trades["commission"] = 0.07
    trades["execution_cost"] = 0.03
    trades["swap"] = -0.01
    trades["ambiguous"] = [i == 0 for i in range(count)]
    index = pd.date_range("2024-01-01", periods=len(equity), freq="D", tz="UTC")
    return BacktestResult(
        trades=trades,
        skipped=pd.DataFrame(),
        equity=pd.Series(equity, index=index),
        initial_capital=100.0,
        halted_at=index[-1].to_pydatetime() if halted else None,
    )


def test_trade_statistics() -> None:
    m = compute_metrics(result([2.0, -1.0, 2.0, -1.0], [100, 102, 101, 103, 102]))
    assert m.trades == 4
    assert m.expectancy_r == pytest.approx(0.5)
    assert m.expectancy_money == pytest.approx(0.5)
    assert m.profit_factor == pytest.approx(2.0)
    assert m.win_rate == 0.5
    assert (m.avg_win, m.avg_loss) == (2.0, -1.0)
    assert m.net_profit == pytest.approx(2.0)
    assert m.total_costs == pytest.approx(4 * 0.11)
    assert m.cost_to_gross == pytest.approx(0.44 / 2.44)
    assert m.ambiguous_trades == 1
    assert m.trades_per_month == pytest.approx(4 / (4 / (365.25 / 12)))
    assert not m.halted
    assert m.as_dict()["trades"] == 4


def test_drawdown_and_recovery_time() -> None:
    m = compute_metrics(result([1.0], [100, 110, 99, 105, 111, 108]))
    assert m.max_drawdown_pct == pytest.approx(10.0)
    assert m.max_drawdown_recovery == timedelta(days=3)  # peak day 1, new high day 4


def test_unrecovered_drawdown_and_halt() -> None:
    m = compute_metrics(result([-1.0], [100, 90, 70], halted=True))
    assert m.max_drawdown_pct == pytest.approx(30.0)
    assert m.max_drawdown_recovery is None
    assert m.profit_factor == 0.0
    assert m.cost_to_gross == math.inf
    assert m.halted


def test_ratios_follow_daily_returns() -> None:
    m = compute_metrics(result([1.0], [101, 102, 101, 103]))
    returns = pd.Series([0.01, 102 / 101 - 1, 101 / 102 - 1, 103 / 101 - 1])
    assert m.sharpe_daily == pytest.approx(returns.mean() / returns.std() * math.sqrt(252))
    downside = math.sqrt((returns.clip(upper=0) ** 2).mean())
    assert m.sortino_daily == pytest.approx(returns.mean() / downside * math.sqrt(252))


def test_empty_and_flat_runs() -> None:
    m = compute_metrics(result([], [100.0]))
    assert m.trades == 0
    assert math.isnan(m.profit_factor)
    assert math.isnan(m.expectancy_r)
    assert math.isnan(m.sharpe_daily)
    assert math.isnan(m.trades_per_month)
    assert m.max_drawdown_pct == 0.0
    flat = compute_metrics(result([1.0], [100.0, 100.0, 100.0]))
    assert math.isnan(flat.sharpe_daily)
    assert math.isnan(flat.sortino_daily)
    assert flat.profit_factor == math.inf
