"""Trade list table shared by the research and tracking screens."""

from __future__ import annotations

from typing import Any

import pandas as pd

from fxlab.ui.widgets import DataTable, frame_rows, local_time, num


def _direction(value: Any) -> str:
    try:
        return "buy" if int(value) > 0 else "sell"
    except (TypeError, ValueError):
        return "-"


TRADE_FORMATS = {
    "entry_time": local_time,
    "exit_time": local_time,
    "direction": _direction,
    "lots": lambda v: num(v, 2),
    "entry_price": lambda v: num(v, 5),
    "exit_price": lambda v: num(v, 5),
    "sl": lambda v: num(v, 5),
    "exit_reason": lambda v: v if isinstance(v, str) else "open",
    "net_pnl": lambda v: num(v, 2),
    "r_multiple": lambda v: num(v, 2),
}
TRADE_HEADERS = ("entry (local)", "exit (local)", "dir", "lots", "entry", "exit", "SL",
                 "exit reason", "net PnL USD", "R")  # fmt: skip


def show_trades(table: DataTable, trades: pd.DataFrame) -> None:
    formats = {k: f for k, f in TRADE_FORMATS.items() if k in trades.columns}
    if trades.empty or len(formats) != len(TRADE_FORMATS):
        table.set_rows(TRADE_HEADERS, [])
        return
    table.set_rows(TRADE_HEADERS, frame_rows(trades, formats))
