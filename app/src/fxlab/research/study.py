"""One walk-forward study: optimise on each IS window, test on the OOS window after it.

The study never reads the holdout: bars from the holdout start on are dropped before any
signal is computed. OOS windows are joined into one equity curve that starts with the
account's capital (gate G-2 input). The holdout itself is run separately, once (FR-44).

In-sample runs apply every account limit. Out-of-sample runs apply all of them except the
drawdown halt (RK-03): a halt would end the OOS record at the first deep drawdown and leave
too few trades to judge the strategy. The first time the RK-03 limit is reached is reported
instead (``dd_limit_hit_at``), and the gates decide what it means.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

import pandas as pd

from fxlab.backtest.costs import CostModel
from fxlab.backtest.engine import BacktestConfig, BacktestResult, empty_signals, run_backtest
from fxlab.backtest.metrics import Metrics, compute_metrics
from fxlab.domain.symbols import SymbolSpec
from fxlab.marketdata.bars import TIME
from fxlab.research.optimize import (
    EvaluationTask,
    Evaluator,
    Progress,
    StopFlag,
    Trial,
    best_index,
    evaluate,
)
from fxlab.research.walkforward import (
    Split,
    TimeRange,
    WalkForwardConfig,
    Window,
    bar_slice,
    plan_split,
)
from fxlab.rules.families import FAMILIES


@dataclass(frozen=True, slots=True)
class WindowResult:
    window: Window
    params: dict[str, float] | None  # None: no parameter set reached the minimum IS trades
    is_score: float
    is_metrics: Metrics | None
    oos_metrics: Metrics


@dataclass(frozen=True, slots=True)
class StudyOutcome:
    split: Split
    trials: int  # parameter sets evaluated (FR-42: recorded for data-snooping control)
    windows: tuple[WindowResult, ...]
    oos: BacktestResult  # OOS windows joined, each with its own IS-chosen parameters
    oos_metrics: Metrics
    final_params: dict[str, float] | None  # best on the final IS window: the candidate
    final_score: float
    dd_limit_hit_at: pd.Timestamp | None  # joined OOS equity first at the RK-03 limit
    oos_net_profit_2x_costs: float  # joined OOS with spread and slippage doubled (5.6)

    @property
    def profitable_oos_share(self) -> float:
        """Share of OOS windows with a positive net profit (section 5.6)."""
        return sum(w.oos_metrics.net_profit > 0 for w in self.windows) / len(self.windows)

    @property
    def oos_is_efficiency(self) -> float:
        """Joined OOS expectancy (R) over the mean IS expectancy of the chosen sets."""
        chosen = [w.is_metrics.expectancy_r for w in self.windows if w.is_metrics is not None]
        is_mean = sum(chosen) / len(chosen) if chosen else math.nan
        if not is_mean or not math.isfinite(is_mean) or is_mean <= 0:
            return math.nan
        return self.oos_metrics.expectancy_r / is_mean


def _run(  # noqa: PLR0913 - one backtest of the study
    bars: pd.DataFrame,
    signals: pd.DataFrame,
    period: TimeRange,
    task: EvaluationTask,
    *,
    out_of_sample: bool = False,
    cost_factor: float = 1.0,
) -> BacktestResult:
    rows = bar_slice(bars, period)
    config = replace(task.config, max_drawdown=1.0) if out_of_sample else task.config
    costs = task.costs if cost_factor == 1.0 else task.costs.stressed(cost_factor)
    return run_backtest(
        bars.iloc[rows].reset_index(drop=True),
        signals.iloc[rows].reset_index(drop=True),
        task.spec,
        costs,
        config,
    )


def drawdown_limit_hit(equity: pd.Series, max_drawdown: float) -> pd.Timestamp | None:
    """First time ``equity`` is at or below its running peak times (1 - max_drawdown)."""
    hit = equity <= equity.cummax() * (1.0 - max_drawdown)
    return pd.Timestamp(equity.index[int(hit.to_numpy().argmax())]) if hit.any() else None


def run_study(  # noqa: PLR0913 - the study inputs and its run controls
    bars: pd.DataFrame,
    *,
    family: str,
    spec: SymbolSpec,
    costs: CostModel,
    params: Sequence[dict[str, float]],
    walk_forward: WalkForwardConfig | None = None,
    config: BacktestConfig | None = None,
    workers: int = 1,
    progress: Progress | None = None,
    should_stop: StopFlag | None = None,
) -> StudyOutcome:
    if not params:
        raise ValueError("no parameter set to evaluate")
    wf = walk_forward or WalkForwardConfig()
    split = plan_split(bars, wf, FAMILIES[family].max_warmup)
    visible = bars[bars[TIME] < split.holdout.start].reset_index(drop=True)
    periods = [w.in_sample for w in split.windows] + [split.final_in_sample]
    task = EvaluationTask(
        bars=visible,
        family=family,
        spec=spec,
        costs=costs,
        config=config or BacktestConfig(),
        ranges=tuple(bar_slice(visible, p) for p in periods),
        min_trades=wf.min_is_trades,
    )
    trials = evaluate(task, params, workers=workers, progress=progress, should_stop=should_stop)

    evaluator = Evaluator(task)
    empty = empty_signals(visible)
    joined = {col: empty[col].to_numpy().copy() for col in empty.columns}
    results = []
    for k, window in enumerate(split.windows):
        chosen = _choice(trials, k)
        if chosen is None:
            signals = empty
            is_metrics = None
        else:
            signals = evaluator.signals(chosen.params)
            is_metrics = compute_metrics(_run(visible, signals, window.in_sample, task))
        rows = bar_slice(visible, window.out_of_sample)
        for col, values in joined.items():
            values[rows] = signals[col].to_numpy()[rows]
        oos = _run(visible, signals, window.out_of_sample, task, out_of_sample=True)
        results.append(
            WindowResult(
                window=window,
                params=chosen.params if chosen else None,
                is_score=chosen.ranges[k].score if chosen else -math.inf,
                is_metrics=is_metrics,
                oos_metrics=compute_metrics(oos),
            )
        )

    oos_span = TimeRange(split.windows[0].out_of_sample.start, split.holdout.start)
    oos_signals = pd.DataFrame(joined)
    oos_result = _run(visible, oos_signals, oos_span, task, out_of_sample=True)
    stressed = _run(visible, oos_signals, oos_span, task, out_of_sample=True, cost_factor=2.0)
    final = _choice(trials, len(split.windows))
    return StudyOutcome(
        split=split,
        trials=len(trials),
        windows=tuple(results),
        oos=oos_result,
        oos_metrics=compute_metrics(oos_result),
        final_params=final.params if final else None,
        final_score=final.ranges[len(split.windows)].score if final else -math.inf,
        dd_limit_hit_at=drawdown_limit_hit(oos_result.equity, task.config.max_drawdown),
        oos_net_profit_2x_costs=float(stressed.trades["net_pnl"].sum()),
    )


def _choice(trials: Sequence[Trial], range_index: int) -> Trial | None:
    index = best_index(trials, range_index)
    return None if index is None else trials[index]


def run_holdout(  # noqa: PLR0913 - one backtest's full input
    bars: pd.DataFrame,
    *,
    family: str,
    params: dict[str, float],
    holdout: TimeRange,
    spec: SymbolSpec,
    costs: CostModel,
    config: BacktestConfig | None = None,
) -> BacktestResult:
    """The candidate on the holdout bars, starting with the account's capital (gate G-3).

    Signals use the bars before the holdout only as indicator history.
    """
    strategy = FAMILIES[family]
    signals = strategy.signals(bars, params, strategy.prepare(bars))
    rows = bar_slice(bars, holdout)
    if rows.start == rows.stop:
        raise ValueError("no bars in the holdout")
    return run_backtest(
        bars.iloc[rows].reset_index(drop=True),
        signals.iloc[rows].reset_index(drop=True),
        spec,
        costs,
        config or BacktestConfig(),
    )
