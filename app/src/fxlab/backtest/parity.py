"""Strategy parity: Python backtest trades against the MQL5 EA in the Strategy Tester (G-4).

A trade matches when both sides entered in the same H1 bar in the same direction; its exit
matches when both left in the same bar too. The EA reports fill times (a stop inside the bar,
or the first tick after the session opens), so its times are floored to the bar.
G-4 passes when at least 95% of trades match on entry and on exit, and the total net PnL
differs by at most 5%.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

MIN_MATCH = 0.95
MAX_PNL_DIFF = 0.05
EA_TRADE_COLUMNS = (
    "direction",
    "lots",
    "entry_time",
    "entry_price",
    "exit_time",
    "exit_price",
    "exit_reason",
    "net_pnl",
)


@dataclass(frozen=True, slots=True)
class StrategyParityReport:
    symbol: str
    python_trades: int
    ea_trades: int
    matched_entries: int
    matched_exits: int
    python_pnl: float
    ea_pnl: float
    mismatches: pd.DataFrame  # trades found on one side only, or with a different exit

    @property
    def entry_match(self) -> float:
        total = max(self.python_trades, self.ea_trades)
        return self.matched_entries / total if total else 1.0

    @property
    def exit_match(self) -> float:
        total = max(self.python_trades, self.ea_trades)
        return self.matched_exits / total if total else 1.0

    @property
    def pnl_diff(self) -> float:
        """|EA - Python| / |Python| total net PnL; inf when Python is 0 and the EA is not."""
        gap = abs(self.ea_pnl - self.python_pnl)
        if self.python_pnl == 0:
            return 0.0 if gap == 0 else float("inf")
        return gap / abs(self.python_pnl)

    @property
    def passed(self) -> bool:
        return (
            self.python_trades > 0
            and self.entry_match >= MIN_MATCH
            and self.exit_match >= MIN_MATCH
            and self.pnl_diff <= MAX_PNL_DIFF
        )


def _by_bar(trades: pd.DataFrame) -> pd.DataFrame:
    frame = trades[["entry_time", "direction", "exit_time", "net_pnl"]]
    return frame.assign(
        entry_time=pd.to_datetime(frame["entry_time"], utc=True).dt.floor("h"),
        exit_time=pd.to_datetime(frame["exit_time"], utc=True).dt.floor("h"),
    )


def compare_trades(symbol: str, python: pd.DataFrame, ea: pd.DataFrame) -> StrategyParityReport:
    """``python``: engine trades; ``ea``: EA export with EA_TRADE_COLUMNS, UTC times."""
    keys = ["entry_time", "direction"]
    left, right = _by_bar(python), _by_bar(ea)
    joined = left.merge(right, on=keys, how="outer", suffixes=("_py", "_ea"), indicator=True)
    both = joined["_merge"] == "both"
    same_exit = both & (joined["exit_time_py"] == joined["exit_time_ea"])
    mismatches = (
        joined[~same_exit].drop(columns="_merge").sort_values("entry_time", ignore_index=True)
    )
    return StrategyParityReport(
        symbol=symbol,
        python_trades=len(python),
        ea_trades=len(ea),
        matched_entries=int(both.sum()),
        matched_exits=int(same_exit.sum()),
        python_pnl=float(python["net_pnl"].sum()),
        ea_pnl=float(ea["net_pnl"].sum()),
        mismatches=mismatches,
    )
