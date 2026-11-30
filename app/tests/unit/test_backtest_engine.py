from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from fakes import EURUSD, ohlc_bars, utc
from fxlab.backtest.costs import CostModel
from fxlab.backtest.engine import BacktestConfig, BacktestResult, empty_signals, run_backtest
from fxlab.marketdata.bars import TIME

MONDAY = utc(2024, 1, 8)  # 02:00 server time
FREE = CostModel((0.0,) * 24, commission_per_lot_side=0.0, slippage_points=0.0)
FLAT = (1.1, 1.1001, 1.0999, 1.1)
SL = 0.0010  # 10 pip: 1.0 USD at 0.01 lot


def signals(
    n: int,
    entries: dict[int, tuple[int, float, float]] | None = None,
    exits: tuple[int, ...] = (),
) -> pd.DataFrame:
    frame = empty_signals(pd.DataFrame(index=range(n)))
    for i, (direction, sl, tp) in (entries or {}).items():
        frame.loc[i, ["direction", "sl_distance", "tp_distance"]] = [direction, sl, tp]
    frame.loc[list(exits), "exit"] = True
    return frame.astype({"direction": "int8"})


def run(  # noqa: PLR0913 - test scenario builder
    rows: list[tuple[float, float, float, float]],
    entries: dict[int, tuple[int, float, float]] | None = None,
    exits: tuple[int, ...] = (),
    *,
    costs: CostModel = FREE,
    config: BacktestConfig | None = None,
    start: datetime = MONDAY,
) -> BacktestResult:
    bars = ohlc_bars(rows, start)
    return run_backtest(bars, signals(len(rows), entries, exits), EURUSD, costs, config)


def only_trade(result: BacktestResult) -> pd.Series:
    assert len(result.trades) == 1
    return result.trades.iloc[0]


def test_long_take_profit_fills_at_next_open() -> None:
    result = run([FLAT, (1.1, 1.1021, 1.0995, 1.102), FLAT], {0: (1, SL, 2 * SL)})
    trade = only_trade(result)
    assert trade["entry_time"] == result.equity.index[1]
    assert trade["entry_time"] > trade["signal_time"]
    assert trade["exit_reason"] == "tp"
    assert trade["exit_price"] == pytest.approx(1.102)
    assert trade["net_pnl"] == pytest.approx(2.0)
    assert trade["r_multiple"] == pytest.approx(2.0)
    assert result.equity.iloc[-1] == pytest.approx(102.0)


def test_long_stop_loss_pays_spread_slippage_and_commission() -> None:
    costs = CostModel((1.0,) * 24, commission_per_lot_side=3.5, slippage_points=2.0)
    result = run([FLAT, (1.1, 1.1001, 1.098, 1.0985), FLAT], {0: (1, SL, np.nan)}, costs=costs)
    trade = only_trade(result)
    assert trade["entry_price"] == pytest.approx(1.10003)  # Ask + slippage
    assert trade["sl"] == pytest.approx(1.09903)
    assert trade["exit_price"] == pytest.approx(1.09901)
    assert trade["gross_pnl"] == pytest.approx(-1.02)
    assert trade["commission"] == pytest.approx(0.08)  # 0.035 per side, rounded up
    assert trade["execution_cost"] == pytest.approx(0.05)
    assert trade["net_pnl"] == pytest.approx(-1.10)
    assert trade["risk_money"] == pytest.approx(1.08)
    assert result.equity.iloc[-1] == pytest.approx(100 - 1.10)


def test_same_bar_stop_and_target_assumes_the_stop() -> None:
    result = run([FLAT, (1.1, 1.103, 1.098, 1.1), FLAT], {0: (1, SL, 2 * SL)})
    trade = only_trade(result)
    assert (trade["exit_reason"], bool(trade["ambiguous"])) == ("sl", True)
    assert trade["net_pnl"] == pytest.approx(-1.0)


def test_gap_through_stop_fills_at_the_open() -> None:
    rows = [FLAT, FLAT, (1.0980, 1.0985, 1.0975, 1.098)]
    trade = only_trade(run(rows, {0: (1, SL, np.nan)}))
    assert trade["exit_reason"] == "sl_gap"
    assert trade["exit_price"] == pytest.approx(1.098)
    assert trade["net_pnl"] == pytest.approx(-2.0)


def test_gap_through_target_fills_at_the_open() -> None:
    rows = [FLAT, FLAT, (1.1030, 1.1035, 1.1025, 1.103)]
    trade = only_trade(run(rows, {0: (1, SL, 2 * SL)}))
    assert trade["exit_reason"] == "tp_gap"
    assert trade["net_pnl"] == pytest.approx(3.0)


def test_short_exits_on_ask() -> None:
    costs = CostModel((10.0,) * 24, commission_per_lot_side=0.0, slippage_points=0.0)
    near = run([FLAT, (1.1, 1.1001, 1.0985, 1.099), FLAT], {0: (-1, SL, 2 * SL)}, costs=costs)
    assert only_trade(near)["exit_reason"] == "end"  # Bid touched 1.0985, Ask did not reach TP
    hit = run([FLAT, (1.1, 1.1001, 1.0978, 1.099), FLAT], {0: (-1, SL, 2 * SL)}, costs=costs)
    trade = only_trade(hit)
    assert trade["exit_reason"] == "tp"
    assert trade["net_pnl"] == pytest.approx(2.0)
    assert trade["execution_cost"] == pytest.approx(0.1)  # spread paid on the exit


def test_short_stop_and_gap() -> None:
    stop = run([FLAT, (1.1, 1.1012, 1.0999, 1.1), FLAT], {0: (-1, SL, np.nan)})
    assert only_trade(stop)["exit_reason"] == "sl"
    gap = run([FLAT, FLAT, (1.102, 1.1025, 1.1015, 1.102)], {0: (-1, SL, np.nan)})
    assert only_trade(gap)["exit_reason"] == "sl_gap"
    target = run([FLAT, FLAT, (1.097, 1.0975, 1.0965, 1.097)], {0: (-1, SL, 2 * SL)})
    assert only_trade(target)["exit_reason"] == "tp_gap"


def test_exit_signal_closes_at_the_next_open() -> None:
    rows = [FLAT, FLAT, FLAT, (1.1005, 1.1006, 1.1, 1.1), FLAT]
    trade = only_trade(run(rows, {0: (1, SL, np.nan)}, exits=(2,)))
    assert trade["exit_reason"] == "exit_signal"
    assert trade["exit_price"] == pytest.approx(1.1005)
    assert trade["bars_held"] == 3


def test_reversal_exits_then_enters_on_the_same_open() -> None:
    result = run([FLAT] * 5, {0: (1, SL, np.nan), 2: (-1, SL, np.nan)}, exits=(2,))
    assert list(result.trades["direction"]) == [1, -1]
    assert result.trades["exit_time"].iloc[0] == result.trades["entry_time"].iloc[1]


def test_one_position_and_end_of_data() -> None:
    result = run([FLAT] * 4, {0: (1, SL, np.nan), 1: (1, SL, np.nan), 3: (1, SL, np.nan)})
    trade = only_trade(result)
    assert trade["exit_reason"] == "end"
    assert list(result.skipped["reason"]) == ["position_open", "end_of_data"]


def test_signal_too_risky_at_min_lot_is_skipped() -> None:
    result = run([FLAT] * 3, {0: (1, 0.0030, np.nan)})
    assert result.trades.empty
    assert list(result.skipped["reason"]) == ["risk_too_high"]


def test_no_entries_in_the_last_two_hours_of_friday() -> None:
    friday = utc(2024, 1, 12, 19)  # 21:00 server; the next bar opens at 22:00 server
    result = run([FLAT] * 2, {0: (1, SL, np.nan)}, start=friday)
    assert result.trades.empty
    assert list(result.skipped["reason"]) == ["weekend_block"]


def test_swap_is_charged_each_night_and_tripled_on_wednesday() -> None:
    costs = CostModel((0.0,) * 24, 0.0, 0.0, swap_long_points=-7.9, swap_short_points=1.2)
    # Entry Monday, exit on the first Thursday bar: Mon, Tue and Wed (x3) nights = 5 nights.
    result = run([FLAT] * 80, {0: (1, SL, np.nan)}, exits=(74,), costs=costs)
    trade = only_trade(result)
    assert pd.Timestamp(trade["exit_time"]).day == 11
    assert trade["swap"] == pytest.approx(5 * -7.9 * 0.00001 * 100_000 * 0.01)
    assert trade["net_pnl"] == pytest.approx(trade["swap"])


def test_daily_loss_limit_blocks_entries_until_the_next_server_day() -> None:
    config = BacktestConfig(daily_loss_limit=0.009)
    loss = (1.1, 1.1001, 1.098, 1.0985)
    rows = [FLAT, loss] + [FLAT] * 30
    result = run(rows, {0: (1, SL, np.nan), 3: (1, SL, np.nan), 25: (1, SL, np.nan)}, config=config)
    assert list(result.skipped["reason"]) == ["daily_loss"]
    assert len(result.trades) == 2  # the second trade is on the next server day


def test_drawdown_limit_closes_the_position_and_halts() -> None:
    config = BacktestConfig(max_drawdown=0.005)
    rows = [FLAT, (1.1, 1.1001, 1.0993, 1.0994), FLAT, FLAT]
    result = run(rows, {0: (1, SL, np.nan), 2: (1, SL, np.nan)}, config=config)
    trade = only_trade(result)
    assert trade["exit_reason"] == "halt"
    assert result.halted_at == result.equity.index[1]
    assert list(result.skipped["reason"]) == ["halted"]


def test_inputs_are_validated() -> None:
    bars = ohlc_bars([FLAT] * 3, MONDAY)
    good = signals(3)
    with pytest.raises(ValueError, match="one row per bar"):
        run_backtest(bars, signals(2), EURUSD, FREE)
    with pytest.raises(ValueError, match="signal columns"):
        run_backtest(bars, good.drop(columns="exit"), EURUSD, FREE)
    with pytest.raises(ValueError, match="direction"):
        run_backtest(bars, good.assign(direction=2), EURUSD, FREE)
    with pytest.raises(ValueError, match="sl_distance"):
        run_backtest(bars, signals(3, {0: (1, np.nan, np.nan)}), EURUSD, FREE)
    with pytest.raises(ValueError, match="no bars"):
        run_backtest(bars.iloc[:0], signals(0), EURUSD, FREE)
    assert bars[TIME].is_monotonic_increasing


def test_order_prices_are_rounded_and_stops_inside_the_spread_refused() -> None:
    trade = only_trade(run([FLAT, FLAT, FLAT], {0: (1, 0.00123456, 0.00234567)}))
    assert trade["sl"] == pytest.approx(1.09877)
    assert trade["tp"] == pytest.approx(1.10235)
    costs = CostModel((15.0,) * 24, commission_per_lot_side=0.0, slippage_points=0.0)
    result = run([FLAT] * 3, {0: (1, 0.0001, np.nan)}, costs=costs)
    assert list(result.skipped["reason"]) == ["invalid_stops"]


def test_tester_quotes_drive_the_short_side() -> None:
    rows = [FLAT, FLAT, FLAT]
    bars = ohlc_bars(rows, MONDAY)
    quotes = pd.DataFrame(
        {
            "spread_points": [1.0, 1.0, 1.0],
            "ask_high": [1.1002, 1.1012, 1.1002],
            "ask_low": [1.0999, 1.0999, 1.0999],
        }
    )
    sig = signals(3, {0: (-1, SL, np.nan)})
    hit = run_backtest(bars, sig, EURUSD, FREE, quotes=quotes)
    assert only_trade(hit)["exit_reason"] == "sl"  # the quoted Ask reached the stop
    assert only_trade(run_backtest(bars, sig, EURUSD, FREE))["exit_reason"] == "end"
    with pytest.raises(ValueError, match="quotes need"):
        run_backtest(bars, sig, EURUSD, FREE, quotes=quotes.iloc[:2])
