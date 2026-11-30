from __future__ import annotations

import itertools
import math

import numpy as np
import pandas as pd
import pytest

from fakes import EURUSD, trading_bars, utc
from fxlab.backtest.costs import CostModel
from fxlab.backtest.engine import BacktestConfig
from fxlab.marketdata.bars import TIME
from fxlab.research.optimize import (
    EvaluationTask,
    ResearchCancelled,
    best_index,
    candidates,
    evaluate,
    grid,
    random_sample,
)
from fxlab.research.study import StudyOutcome, drawdown_limit_hit, run_holdout, run_study
from fxlab.research.walkforward import (
    TimeRange,
    WalkForwardConfig,
    WalkForwardError,
    bar_slice,
    plan_split,
)
from fxlab.rules.families import TREND
from fxlab.rules.trend import TrendIndicators, TrendParams, trend_signals

BARS = trading_bars(utc(2015, 1, 4, 22), utc(2018, 1, 1), seed=11)
COSTS = CostModel.for_symbol(EURUSD, (1.0,) * 24)
NO_HALT = BacktestConfig(max_drawdown=1.0, daily_loss_limit=1.0)
SHORT = WalkForwardConfig(is_months=6, oos_months=3, min_is_trades=3)
POINTS = random_sample(TREND.space, 6, seed=3)


# ---------------------------------------------------------------------- split


def test_split_locks_the_last_bars_and_tiles_windows_back_from_it() -> None:
    split = plan_split(BARS, SHORT, warmup_bars=1000)
    times = BARS[TIME]
    assert split.holdout.start == times.iloc[int(len(BARS) * 0.8)]
    assert split.holdout.end == times.iloc[-1] + pd.Timedelta(hours=1)
    assert split.usable_start == times.iloc[1000]
    windows = split.windows
    assert windows[-1].out_of_sample.end == split.holdout.start
    for prev, nxt in itertools.pairwise(windows):
        assert prev.out_of_sample.end == nxt.out_of_sample.start
    for w in windows:
        assert w.in_sample.end == w.out_of_sample.start
        assert w.in_sample.start == w.out_of_sample.start - pd.DateOffset(months=6)
        assert w.out_of_sample.start == w.out_of_sample.end - pd.DateOffset(months=3)
        assert w.in_sample.start >= split.usable_start
    assert split.final_in_sample == TimeRange(
        split.holdout.start - pd.DateOffset(months=6), split.holdout.start
    )
    assert [w.index for w in windows] == list(range(len(windows)))


def test_anchored_windows_start_at_the_usable_data() -> None:
    config = WalkForwardConfig(is_months=6, oos_months=3, anchored=True)
    split = plan_split(BARS, config, warmup_bars=1000)
    assert {w.in_sample.start for w in split.windows} == {split.usable_start}
    assert split.final_in_sample.start == split.usable_start


def test_split_errors() -> None:
    with pytest.raises(WalkForwardError, match="warm-up"):
        plan_split(BARS, SHORT, warmup_bars=len(BARS))
    with pytest.raises(WalkForwardError, match="no walk-forward window"):
        plan_split(BARS, WalkForwardConfig(is_months=48), warmup_bars=1000)
    with pytest.raises(ValueError, match="holdout_fraction"):
        WalkForwardConfig(holdout_fraction=1.0)


def test_bar_slice_is_half_open() -> None:
    period = TimeRange(BARS[TIME].iloc[10], BARS[TIME].iloc[20])
    assert bar_slice(BARS, period) == slice(10, 20)


# ---------------------------------------------------------------------- search


def test_grid_random_and_validity() -> None:
    space = {"fast": (5.0, 50.0), "slow": (20.0, 89.0)}
    assert len(grid(space)) == 4
    assert random_sample(space, 2, seed=1) == random_sample(space, 2, seed=1)
    assert len(random_sample(space, 10, seed=1)) == 4
    valid = candidates(TREND, grid(space))
    assert {"fast": 50.0, "slow": 20.0} not in valid
    assert len(valid) == 3
    assert len(grid(TREND.space)) == 4**5


def test_trend_family_warmup_covers_the_slowest_set() -> None:
    assert TREND.max_warmup == TrendParams(fast=8, slow=200).warmup


def test_cached_indicators_give_the_same_signals() -> None:
    params = TrendParams(fast=13, slow=55, adx_min=15)
    shared = TrendIndicators(BARS)
    trend_signals(BARS, TrendParams(), indicators=shared)
    pd.testing.assert_frame_equal(
        trend_signals(BARS, params, indicators=shared), trend_signals(BARS, params)
    )


def _task(min_trades: int = 3) -> EvaluationTask:
    rows = (slice(1000, 6000), slice(6000, 11000))
    return EvaluationTask(BARS, "trend", EURUSD, COSTS, NO_HALT, rows, min_trades)


def test_evaluate_scores_each_range_and_respects_min_trades() -> None:
    trials = evaluate(_task(), POINTS)
    assert [t.params for t in trials] == POINTS
    first = trials[0].ranges[0]
    assert first.trades >= 3
    assert first.score == pytest.approx(first.expectancy_r * math.sqrt(first.trades))
    strict = evaluate(_task(min_trades=10_000), POINTS[:1])
    assert strict[0].ranges[0].score == -math.inf
    assert best_index(strict, 0) is None
    scores = [t.ranges[1].score for t in trials]
    assert best_index(trials, 1) == int(np.argmax(scores))


def test_parallel_evaluation_matches_serial() -> None:
    done: list[int] = []
    parallel = evaluate(_task(), POINTS, workers=2, progress=lambda d, _t: done.append(d))
    assert parallel == evaluate(_task(), POINTS)
    assert done[-1] == len(POINTS)


def test_evaluation_can_be_cancelled() -> None:
    with pytest.raises(ResearchCancelled):
        evaluate(_task(), POINTS, should_stop=lambda: True)
    with pytest.raises(ResearchCancelled):
        evaluate(_task(), POINTS, workers=2, should_stop=lambda: True)


# ---------------------------------------------------------------------- study


def _study(bars: pd.DataFrame) -> StudyOutcome:
    return run_study(
        bars,
        family="trend",
        spec=EURUSD,
        costs=COSTS,
        params=POINTS,
        walk_forward=SHORT,
        config=NO_HALT,
    )


def test_study_runs_windows_and_joins_oos() -> None:
    outcome = _study(BARS)
    split = outcome.split
    assert outcome.trials == len(POINTS)
    assert len(outcome.windows) == len(split.windows) > 2
    trades = outcome.oos.trades
    assert len(trades) > 0
    assert (trades["entry_time"] >= split.windows[0].out_of_sample.start).all()
    assert (trades["exit_time"] < split.holdout.start).all()
    assert outcome.oos.equity.iloc[0] == pytest.approx(NO_HALT.initial_capital, abs=5)
    assert outcome.final_params in POINTS
    chosen = [w for w in outcome.windows if w.params is not None]
    assert chosen
    assert all(w.is_metrics is not None and w.is_metrics.trades >= 3 for w in chosen)
    assert 0.0 <= outcome.profitable_oos_share <= 1.0


def test_study_never_reads_the_holdout() -> None:
    changed = BARS.copy()
    split = plan_split(BARS, SHORT, TREND.max_warmup)
    later = (changed[TIME] >= split.holdout.start).to_numpy()
    for column in ("open", "high", "low", "close"):
        changed.loc[later, column] *= 1.5
    base, other = _study(BARS), _study(changed)
    assert base.final_params == other.final_params
    pd.testing.assert_frame_equal(base.oos.trades, other.oos.trades)


def test_holdout_trades_only_in_the_holdout() -> None:
    split = plan_split(BARS, SHORT, TREND.max_warmup)
    result = run_holdout(
        BARS,
        family="trend",
        params={"fast": 8, "slow": 55, "adx_min": 15.0, "sl_atr": 1.5, "tp_atr": 3.0},
        holdout=split.holdout,
        spec=EURUSD,
        costs=COSTS,
        config=NO_HALT,
    )
    assert len(result.trades) > 0
    assert (result.trades["entry_time"] > split.holdout.start).all()
    with pytest.raises(ValueError, match="no bars"):
        run_holdout(
            BARS,
            family="trend",
            params={},
            holdout=TimeRange(split.holdout.end, split.holdout.end + pd.Timedelta(days=1)),
            spec=EURUSD,
            costs=COSTS,
        )


def test_drawdown_limit_hit() -> None:
    times = pd.date_range("2024-01-01", periods=5, freq="h", tz="UTC")
    equity = pd.Series([100.0, 120.0, 90.0, 84.0, 70.0], index=times)
    assert drawdown_limit_hit(equity, 0.30) == times[3]
    assert drawdown_limit_hit(equity, 0.50) is None


def test_oos_runs_ignore_the_drawdown_halt() -> None:
    strict = BacktestConfig(max_drawdown=0.02, daily_loss_limit=1.0)
    outcome = run_study(
        BARS,
        family="trend",
        spec=EURUSD,
        costs=COSTS,
        params=POINTS,
        walk_forward=SHORT,
        config=strict,
    )
    assert outcome.oos.halted_at is None
    assert outcome.dd_limit_hit_at is not None
    assert outcome.oos.equity.index[0] <= outcome.dd_limit_hit_at
