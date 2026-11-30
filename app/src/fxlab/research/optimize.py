"""Parameter search (FR-42) evaluated over several in-sample ranges, in parallel (FR-45).

Each parameter set is turned into signals once over the whole series (indicators are
causal, so a value at bar i only uses bars up to i), then backtested separately on every
range with the account's starting capital. The score of a range is the SQN-like
``expectancy_R * sqrt(trades)``; ranges with fewer than ``min_trades`` trades score -inf.
"""

from __future__ import annotations

import itertools
import math
import os
import random
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from dataclasses import dataclass

import numpy as np
import pandas as pd

from fxlab.backtest.costs import CostModel
from fxlab.backtest.engine import BacktestConfig, BacktestResult, run_backtest
from fxlab.domain.symbols import SymbolSpec
from fxlab.rules.families import FAMILIES, ParamValues, StrategyFamily

Progress = Callable[[int, int], None]  # (done, total)
StopFlag = Callable[[], bool]


class ResearchCancelled(Exception):  # noqa: N818 - a cancellation, not an error
    """The run was stopped before it finished."""


def grid(space: Mapping[str, tuple[float, ...]]) -> list[dict[str, float]]:
    names = list(space)
    return [dict(zip(names, values, strict=True)) for values in itertools.product(*space.values())]


def random_sample(
    space: Mapping[str, tuple[float, ...]], count: int, seed: int
) -> list[dict[str, float]]:
    """``count`` distinct points of the grid, drawn with a fixed seed (reproducible)."""
    points = grid(space)
    if count >= len(points):
        return points
    return random.Random(seed).sample(points, count)  # noqa: S311 - not for security


def candidates(family: StrategyFamily, points: Sequence[ParamValues]) -> list[dict[str, float]]:
    """The valid parameter sets among ``points`` (e.g. fast < slow)."""
    valid = []
    for point in points:
        try:
            family.validate(point)
        except ValueError:
            continue
        valid.append(dict(point))
    return valid


@dataclass(frozen=True, slots=True)
class RangeScore:
    trades: int
    expectancy_r: float
    net_profit: float
    score: float


def score(result: BacktestResult, min_trades: int) -> RangeScore:
    trades = result.trades
    count = len(trades)
    expectancy = float(trades["r_multiple"].mean()) if count else math.nan
    net = float(trades["net_pnl"].sum()) if count else 0.0
    value = expectancy * math.sqrt(count) if count >= min_trades else -math.inf
    return RangeScore(trades=count, expectancy_r=expectancy, net_profit=net, score=value)


@dataclass(frozen=True, slots=True)
class Trial:
    params: dict[str, float]
    ranges: tuple[RangeScore, ...]  # one per evaluated range, in order


@dataclass(frozen=True, slots=True)
class EvaluationTask:
    """Everything a worker needs; sent once per process."""

    bars: pd.DataFrame
    family: str
    spec: SymbolSpec
    costs: CostModel
    config: BacktestConfig
    ranges: tuple[slice, ...]  # row positions in ``bars``
    min_trades: int


class Evaluator:
    def __init__(self, task: EvaluationTask) -> None:
        self._task = task
        self._family = FAMILIES[task.family]
        self._cache = self._family.prepare(task.bars)
        self._slices = [
            task.bars.iloc[r].reset_index(drop=True) for r in task.ranges
        ]  # built once, reused for every parameter set

    def signals(self, params: ParamValues) -> pd.DataFrame:
        return self._family.signals(self._task.bars, params, self._cache)

    def run(self, params: ParamValues) -> Trial:
        task = self._task
        signals = self.signals(params)
        results = []
        for rows, bars in zip(task.ranges, self._slices, strict=True):
            window = signals.iloc[rows].reset_index(drop=True)
            result = run_backtest(bars, window, task.spec, task.costs, task.config)
            results.append(score(result, task.min_trades))
        return Trial(params=dict(params), ranges=tuple(results))


_worker: Evaluator | None = None


def _init_worker(task: EvaluationTask) -> None:
    global _worker  # noqa: PLW0603 - one evaluator per worker process
    _worker = Evaluator(task)


def _run_in_worker(params: dict[str, float]) -> Trial:
    assert _worker is not None  # noqa: S101
    return _worker.run(params)


def default_workers() -> int:
    return max(1, (os.cpu_count() or 1))


def evaluate(
    task: EvaluationTask,
    params: Sequence[dict[str, float]],
    *,
    workers: int = 1,
    progress: Progress | None = None,
    should_stop: StopFlag | None = None,
) -> list[Trial]:
    """Trials in the order of ``params``. ``workers`` > 1 uses that many processes."""
    total = len(params)
    stop = should_stop or (lambda: False)
    report = progress or (lambda _done, _total: None)
    if workers <= 1:
        evaluator = Evaluator(task)
        trials = []
        for done, point in enumerate(params, start=1):
            if stop():
                raise ResearchCancelled
            trials.append(evaluator.run(point))
            report(done, total)
        return trials

    results: dict[int, Trial] = {}
    with ProcessPoolExecutor(workers, initializer=_init_worker, initargs=(task,)) as pool:
        pending: dict[Future[Trial], int] = {
            pool.submit(_run_in_worker, point): i for i, point in enumerate(params)
        }
        try:
            while pending:
                finished, _ = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
                for future in finished:
                    results[pending.pop(future)] = future.result()
                report(len(results), total)
                if stop():
                    raise ResearchCancelled
        except BaseException:
            pool.shutdown(wait=True, cancel_futures=True)
            raise
    return [results[i] for i in range(total)]


def best_index(trials: Sequence[Trial], range_index: int) -> int | None:
    """Trial with the highest finite score on a range; the first one wins ties."""
    scores = np.array([t.ranges[range_index].score for t in trials], dtype=np.float64)
    if not len(scores) or not np.isfinite(scores).any():
        return None
    return int(np.argmax(np.where(np.isfinite(scores), scores, -np.inf)))
