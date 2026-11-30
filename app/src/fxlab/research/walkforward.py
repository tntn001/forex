"""Holdout split and walk-forward windows (FR-40, FR-41).

The last ``holdout_fraction`` of the bars is the holdout: no optimisation step may read it.
Before it, out-of-sample (OOS) windows tile backwards from the holdout start, each preceded
by its in-sample (IS) window: the previous ``is_months`` (rolling) or everything from the
start of the usable data (anchored). A final IS window ending at the holdout start picks
the parameters the holdout will test. All ranges are half-open [start, end) in UTC.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from fxlab.marketdata.bars import TIME


class WalkForwardError(ValueError):
    """The data cannot hold the requested split."""


@dataclass(frozen=True, slots=True)
class WalkForwardConfig:
    holdout_fraction: float = 0.20
    is_months: int = 24
    oos_months: int = 6
    anchored: bool = False
    min_is_trades: int = 30  # fewer IS trades than this disqualifies a parameter set

    def __post_init__(self) -> None:
        if not 0.0 < self.holdout_fraction < 1.0:
            raise ValueError("holdout_fraction must be in (0, 1)")
        if self.is_months < 1 or self.oos_months < 1:
            raise ValueError("window lengths must be at least one month")
        if self.min_is_trades < 1:
            raise ValueError("min_is_trades must be positive")


@dataclass(frozen=True, slots=True)
class TimeRange:
    start: pd.Timestamp
    end: pd.Timestamp


@dataclass(frozen=True, slots=True)
class Window:
    index: int
    in_sample: TimeRange
    out_of_sample: TimeRange


@dataclass(frozen=True, slots=True)
class Split:
    usable_start: pd.Timestamp  # first bar after the indicators' warm-up
    holdout: TimeRange
    windows: tuple[Window, ...]
    final_in_sample: TimeRange  # picks the candidate that the holdout tests


def plan_split(bars: pd.DataFrame, config: WalkForwardConfig, warmup_bars: int) -> Split:
    times = bars[TIME]
    holdout_at = int(len(times) * (1.0 - config.holdout_fraction))
    if warmup_bars >= holdout_at:
        raise WalkForwardError("not enough bars before the holdout for the indicator warm-up")
    usable = pd.Timestamp(times.iloc[warmup_bars])
    holdout = TimeRange(
        pd.Timestamp(times.iloc[holdout_at]), times.iloc[-1] + pd.Timedelta(hours=1)
    )
    is_span = pd.DateOffset(months=config.is_months)
    oos_span = pd.DateOffset(months=config.oos_months)

    ranges: list[tuple[TimeRange, TimeRange]] = []
    oos_end = holdout.start
    while True:
        oos_start = oos_end - oos_span
        if oos_start - is_span < usable:
            break
        is_start = usable if config.anchored else oos_start - is_span
        ranges.append((TimeRange(is_start, oos_start), TimeRange(oos_start, oos_end)))
        oos_end = oos_start
    if not ranges:
        raise WalkForwardError(
            f"no walk-forward window fits: need {config.is_months} + {config.oos_months} "
            "months of data between the warm-up and the holdout"
        )
    windows = tuple(Window(i, is_, oos) for i, (is_, oos) in enumerate(reversed(ranges)))
    final_start = usable if config.anchored else holdout.start - is_span
    return Split(
        usable_start=usable,
        holdout=holdout,
        windows=windows,
        final_in_sample=TimeRange(final_start, holdout.start),
    )


def bar_slice(bars: pd.DataFrame, period: TimeRange) -> slice:
    """Row positions of the bars inside ``period`` (bars sorted by time)."""
    times = bars[TIME]
    start = int(times.searchsorted(period.start, side="left"))
    end = int(times.searchsorted(period.end, side="left"))
    return slice(start, end)
