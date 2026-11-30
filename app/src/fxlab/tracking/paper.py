"""Paper trades of a tracked strategy version (FR-50): the backtest engine, forward only.

The version's rules run on the stored bars with the account's capital and limits; only
signals on bars that closed after tracking started count, so no paper trade comes from data
that existed before the version was being watched. A position still open at the newest bar
is reported as open, not closed.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd

from fxlab.backtest.costs import CostModel
from fxlab.backtest.engine import BacktestConfig, run_backtest
from fxlab.domain.symbols import SymbolSpec
from fxlab.marketdata.bars import TIME
from fxlab.rules.families import StrategyFamily


@dataclass(frozen=True, slots=True)
class PaperRun:
    closed: pd.DataFrame  # engine trade columns
    open_trade: Mapping[str, Any] | None  # entry of the position still open, if any
    halted_at: datetime | None


def paper_trades(  # noqa: PLR0913 - one simulation's inputs
    bars: pd.DataFrame,
    *,
    family: StrategyFamily,
    params: Mapping[str, float],
    spec: SymbolSpec,
    costs: CostModel,
    config: BacktestConfig,
    start: datetime,
) -> PaperRun:
    """``bars`` must reach back before ``start`` by the family's warm-up."""
    signals = family.signals(bars, params, None).copy()
    before = (bars[TIME] < pd.Timestamp(start)).to_numpy()
    signals.loc[before, "direction"] = 0
    signals.loc[before, "exit"] = False
    result = run_backtest(bars, signals, spec, costs, config)
    trades = result.trades
    open_rows = trades[trades["exit_reason"] == "end"]
    closed = trades[trades["exit_reason"] != "end"].reset_index(drop=True)
    open_trade = None if open_rows.empty else {str(k): v for k, v in open_rows.iloc[-1].items()}
    return PaperRun(closed=closed, open_trade=open_trade, halted_at=result.halted_at)
