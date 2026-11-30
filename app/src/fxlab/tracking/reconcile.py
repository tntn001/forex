"""EA journal against the app's paper trades (FR-53).

An EA fill matches a paper entry when both are in the same direction and the fill falls in
the paper entry's bar (the EA fills on the first tick of that bar). For matched trades the
fill and exit prices are compared in points, signed so that a positive number means the EA
did worse than the paper trade; slippage is the fill against the price the EA asked for.
These differences are the data that calibrate the cost model.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

GRACE = timedelta(hours=2)  # a paper entry younger than this may not be filled yet
_POSITION = r"position=(\d+)"
_EA_REASON = {"exit_signal": "expert", "halt": "expert"}  # paper reason -> EA deal reason


@dataclass(frozen=True, slots=True)
class Reconciliation:
    since: datetime | None  # the EA's first journal line; nothing earlier is compared
    trades: pd.DataFrame  # one row per paper entry or EA fill in the compared period
    matched: int
    paper_only: int  # signals the EA did not trade
    ea_only: int  # EA fills with no paper trade
    exit_mismatches: int  # matched trades closed in another bar or for another reason
    mean_entry_diff_points: float
    mean_slippage_points: float


def _fills(journal: pd.DataFrame, event: str) -> pd.DataFrame:
    rows = journal[journal["event"] == event].copy()
    rows["position"] = rows["detail"].astype(str).str.extract(_POSITION)[0]
    rows["bar"] = rows["time"].dt.floor("h")
    return rows


def _slippage(journal: pd.DataFrame, fills: pd.DataFrame, point: float) -> pd.Series:
    """Fill against the price of the order the EA sent just before it, in points."""
    sent = journal[journal["event"] == "order_sent"][["time", "direction", "price"]]
    if sent.empty or fills.empty:
        return pd.Series(np.nan, index=fills.index)
    joined = pd.merge_asof(
        fills[["time", "direction", "price"]].reset_index().sort_values("time"),
        sent.rename(columns={"price": "asked"}).sort_values("time"),
        on="time",
        by="direction",
        direction="backward",
    ).set_index("index")
    return (joined["direction"] * (joined["price"] - joined["asked"]) / point).reindex(fills.index)


def reconcile(
    paper: pd.DataFrame, journal: pd.DataFrame, *, point: float, now: datetime
) -> Reconciliation:
    """``paper``: engine trade columns (open trade included, exit fields empty).

    ``journal``: the EA journal with UTC ``time``.
    """
    empty = pd.DataFrame(
        columns=["entry_bar", "direction", "status", "entry_diff_points", "slippage_points"]
    )
    if journal.empty:
        return Reconciliation(None, empty, 0, 0, 0, 0, float("nan"), float("nan"))
    since = journal["time"].min()
    ins = _fills(journal, "deal_in")
    ins["slippage_points"] = _slippage(journal, ins, point)
    outs = _fills(journal, "deal_out").drop_duplicates("position", keep="last")
    outs = outs.set_index("position")

    entries = paper[paper["entry_time"] >= since.floor("h")].copy()
    entries["entry_bar"] = entries["entry_time"]
    merged = entries.merge(
        ins.rename(columns={"bar": "entry_bar", "price": "ea_entry", "time": "ea_time"})[
            ["entry_bar", "direction", "ea_entry", "ea_time", "position", "slippage_points"]
        ],
        on=["entry_bar", "direction"],
        how="outer",
        indicator=True,
    )
    pending = (merged["_merge"] == "left_only") & (merged["entry_bar"] > now - GRACE)
    merged = merged[~pending].copy()
    merged["status"] = merged["_merge"].map(
        {"both": "matched", "left_only": "paper_only", "right_only": "ea_only"}
    )
    matched = merged["status"] == "matched"
    merged["entry_diff_points"] = np.where(
        matched, merged["direction"] * (merged["ea_entry"] - merged["entry_price"]) / point, np.nan
    )
    ea_exit = merged["position"].map(outs["price"]) if not outs.empty else np.nan
    ea_exit_bar = merged["position"].map(outs["bar"]) if not outs.empty else pd.NaT
    ea_exit_reason = merged["position"].map(outs["reason"]) if not outs.empty else np.nan
    merged["ea_exit"] = ea_exit
    merged["exit_diff_points"] = merged["direction"] * (merged["exit_price"] - ea_exit) / point
    closed_both = matched & merged["exit_time"].notna() & pd.notna(ea_exit)
    exit_differs = closed_both & (
        (pd.to_datetime(merged["exit_time"], utc=True).dt.floor("h") != ea_exit_bar)
        | (merged["exit_reason"].replace(_EA_REASON) != ea_exit_reason)
    )
    columns = [
        "entry_bar", "direction", "status", "entry_price", "ea_entry", "entry_diff_points",
        "slippage_points", "exit_time", "exit_reason", "ea_exit", "exit_diff_points",
    ]  # fmt: skip
    trades = merged[columns].sort_values("entry_bar").reset_index(drop=True)
    return Reconciliation(
        since=since.to_pydatetime(),
        trades=trades,
        matched=int(matched.sum()),
        paper_only=int((merged["status"] == "paper_only").sum()),
        ea_only=int((merged["status"] == "ea_only").sum()),
        exit_mismatches=int(exit_differs.sum()),
        mean_entry_diff_points=float(merged.loc[matched, "entry_diff_points"].mean()),
        mean_slippage_points=float(ins["slippage_points"].mean()),
    )
