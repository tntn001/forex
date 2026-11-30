"""Backtest invariants (section 12) over random bars, signals and costs."""

from __future__ import annotations

import numpy as np
import pandas as pd
from hypothesis import given, settings
from hypothesis import strategies as st

from fakes import EURUSD, trading_bars, utc
from fxlab.backtest.costs import CostModel, money_per_price_unit
from fxlab.backtest.engine import BacktestConfig, BacktestResult, run_backtest

BARS = trading_bars(utc(2024, 3, 4), utc(2024, 3, 30), seed=7)  # ~ 450 bars over a DST change
N = len(BARS)


@st.composite
def scenario(draw: st.DrawFn) -> tuple[pd.DataFrame, CostModel, BacktestConfig]:
    seed = draw(st.integers(0, 2**32 - 1))
    rng = np.random.default_rng(seed)
    rate = draw(st.floats(0.01, 0.3))
    direction = np.where(rng.random(N) < rate, rng.choice([-1, 1], N), 0).astype(np.int8)
    sl = np.where(direction != 0, rng.uniform(0.0003, 0.003, N), np.nan)
    tp = np.where(rng.random(N) < 0.5, sl * rng.uniform(0.5, 3, N), np.nan)
    signals = pd.DataFrame(
        {
            "direction": direction,
            "sl_distance": sl,
            "tp_distance": tp,
            "exit": rng.random(N) < draw(st.floats(0, 0.1)),
        }
    )
    costs = CostModel(
        tuple(rng.uniform(0, draw(st.floats(0, 30)), 24)),
        commission_per_lot_side=draw(st.floats(0, 5)),
        slippage_points=draw(st.floats(0, 5)),
        swap_long_points=draw(st.floats(-20, 5)),
        swap_short_points=draw(st.floats(-20, 5)),
    )
    config = BacktestConfig(
        max_drawdown=draw(st.sampled_from([0.3, 0.05, 0.02])),
        daily_loss_limit=draw(st.sampled_from([0.05, 0.01])),
        max_lot=draw(st.sampled_from([0.01, 0.05, None])),
    )
    return signals, costs, config


def check(result: BacktestResult, costs: CostModel, config: BacktestConfig) -> None:
    trades = result.trades
    assert abs(result.equity.iloc[-1] - (config.initial_capital + trades["net_pnl"].sum())) < 1e-9
    expected_net = trades["gross_pnl"] - trades["commission"] + trades["swap"]
    assert np.allclose(trades["net_pnl"].to_numpy(float), expected_net.to_numpy(float))
    assert (trades["entry_time"] > trades["signal_time"]).all()
    assert (trades["exit_time"] >= trades["entry_time"]).all()
    assert (
        trades["entry_time"].iloc[1:].to_numpy() >= trades["exit_time"].iloc[:-1].to_numpy()
    ).all()
    cap = config.max_lot if config.max_lot is not None else EURUSD.volume_max
    assert trades["lots"].between(EURUSD.volume_min, cap + 1e-12).all()
    slip = costs.slippage_points * EURUSD.point
    stops = trades[trades["exit_reason"] == "sl"]
    # RK-01: a plain stop loses at most the planned risk plus exit slippage.
    loss = (stops["commission"] - stops["gross_pnl"]).to_numpy(dtype=np.float64)
    # The SL is rounded to the quote's digits: up to half a point further away.
    per_lot = (slip + EURUSD.point / 2) * money_per_price_unit(EURUSD, 1.0)
    allowed = (stops["risk_money"] + per_lot * stops["lots"]).to_numpy(dtype=np.float64)
    assert (loss <= allowed + 1e-9).all()
    if result.halted_at is not None:
        assert (trades["entry_time"] <= result.halted_at).all()


@settings(max_examples=60, deadline=None)
@given(scenario())
def test_backtest_invariants(case: tuple[pd.DataFrame, CostModel, BacktestConfig]) -> None:
    signals, costs, config = case
    result = run_backtest(BARS, signals, EURUSD, costs, config)
    check(result, costs, config)
    taken = len(result.trades) + len(result.skipped)
    assert taken == int((signals["direction"] != 0).sum())


@settings(max_examples=30, deadline=None)
@given(scenario())
def test_doubling_costs_never_helps(case: tuple[pd.DataFrame, CostModel, BacktestConfig]) -> None:
    signals, costs, _ = case
    loose = BacktestConfig(max_lot=0.01, max_drawdown=1.0, daily_loss_limit=1.0)
    base = run_backtest(BARS, signals, EURUSD, costs, loose)
    stressed = run_backtest(BARS, signals, EURUSD, costs.stressed(2.0), loose)
    if list(base.trades["entry_time"]) == list(stressed.trades["entry_time"]):
        # SL/TP rounding to whole points can move each trade by up to one point either way.
        rounding = len(base.trades) * EURUSD.point * money_per_price_unit(EURUSD, 1.0) * 0.01
        assert stressed.equity.iloc[-1] <= base.equity.iloc[-1] + rounding + 1e-9
