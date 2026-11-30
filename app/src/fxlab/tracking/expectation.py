"""What the walk-forward OOS record lets a version expect (FR-51) and where it degrades (FR-52).

Bands are bootstrap percentiles over as many trades as the paper record has, drawn with
replacement from the joined OOS trades of the version's study; the drawdown limit is the
Monte Carlo drawdown at a configurable percentile over the same number of trades. A fixed
seed keeps a check reproducible (NFR-02).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True, slots=True)
class Band:
    low: float
    high: float

    def contains(self, value: float) -> bool:
        return self.low <= value <= self.high


@dataclass(frozen=True, slots=True)
class ExpectationConfig:
    coverage: float = 0.90  # two-sided band of expectancy and win rate
    drawdown_percentile: float = 0.95  # FR-52: worse than this share of simulated runs
    min_trades: int = 10  # fewer paper trades: bands are not judged yet
    simulations: int = 10_000
    seed: int = 0


@dataclass(frozen=True, slots=True)
class Expectation:
    trades: int  # paper trades the bands are for
    reference_trades: int  # OOS trades drawn from
    expectancy_r: Band
    win_rate: Band
    max_drawdown_pct: float  # 0..100


def expectation(
    reference_r: Sequence[float],
    reference_pnl: Sequence[float],
    *,
    trades: int,
    initial_capital: float,
    config: ExpectationConfig,
) -> Expectation | None:
    """None when there is no reference record or no paper trade to compare."""
    r = np.asarray(reference_r, dtype=np.float64)
    pnl = np.asarray(reference_pnl, dtype=np.float64)
    if trades < 1 or len(r) == 0 or len(pnl) == 0:
        return None
    rng = np.random.default_rng(config.seed)
    tail = (1.0 - config.coverage) / 2.0
    picks = rng.integers(0, len(r), size=(config.simulations, trades))
    means = r[picks].mean(axis=1)
    wins = (r[picks] > 0).mean(axis=1)
    draws = pnl[rng.integers(0, len(pnl), size=(config.simulations, trades))]
    return Expectation(
        trades=trades,
        reference_trades=len(r),
        expectancy_r=Band(*np.quantile(means, [tail, 1.0 - tail]).tolist()),
        win_rate=Band(*np.quantile(wins, [tail, 1.0 - tail]).tolist()),
        max_drawdown_pct=float(
            np.quantile(_max_drawdown_pct(draws, initial_capital), config.drawdown_percentile)
        ),
    )


def _max_drawdown_pct(pnl: np.ndarray, initial_capital: float) -> np.ndarray:
    """Per row: deepest fall from peak of the closed-trade equity, in percent."""
    equity = initial_capital + np.cumsum(pnl, axis=-1)
    start = np.full((*pnl.shape[:-1], 1), initial_capital)
    equity = np.concatenate([start, equity], axis=-1)
    peaks = np.maximum.accumulate(equity, axis=-1)
    return np.asarray(100.0 * (1.0 - equity / peaks).max(axis=-1))


def closed_trade_drawdown_pct(pnl: Sequence[float], initial_capital: float) -> float:
    if len(pnl) == 0:
        return 0.0
    value = _max_drawdown_pct(np.asarray(pnl, dtype=np.float64), initial_capital)
    return float(value) if not math.isnan(float(value)) else 0.0
