"""Monte Carlo on the trade sequence (FR-46): how likely a drawdown limit is reached.

Trades are drawn with replacement from the observed net results (fixed lot, so results are
in money and do not depend on the order) and laid end to end from the starting capital.
A fixed seed makes the estimate reproducible (NFR-02).
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np


def drawdown_probability(  # noqa: PLR0913 - the simulation's explicit inputs
    trade_pnl: Sequence[float],
    *,
    initial_capital: float,
    limit: float,
    trades: int = 200,
    simulations: int = 10_000,
    seed: int = 0,
) -> float:
    """Share of simulated runs of ``trades`` trades whose drawdown from peak reaches ``limit``."""
    pnl = np.asarray(trade_pnl, dtype=np.float64)
    if len(pnl) == 0:
        return math.nan
    rng = np.random.default_rng(seed)
    draws = rng.choice(pnl, size=(simulations, trades), replace=True)
    equity = initial_capital + np.cumsum(draws, axis=1)
    equity = np.concatenate([np.full((simulations, 1), initial_capital), equity], axis=1)
    peaks = np.maximum.accumulate(equity, axis=1)
    depth = 1.0 - equity / peaks
    return float(np.mean(depth.max(axis=1) >= limit))
