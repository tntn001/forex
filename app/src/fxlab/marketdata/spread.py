"""Spread distribution by hour of day from sampled ticks (FR-05).

Statistics are per tick: busy hours weigh more ticks, so each hour is summarised on its
own rather than pooled.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import pandas as pd

HOURS_PER_DAY = 24


@dataclass(frozen=True, slots=True)
class SpreadHourStats:
    hour_utc: int
    ticks: int
    mean_points: float
    median_points: float
    p90_points: float
    p99_points: float
    max_points: int


def spread_points(bid: pd.Series, ask: pd.Series, point: float) -> npt.NDArray[np.int32]:
    diff = ask.to_numpy(dtype=np.float64) - bid.to_numpy(dtype=np.float64)
    points: npt.NDArray[np.int32] = np.rint(diff / point).astype(np.int32)
    return points


class SpreadAccumulator:
    """Collects tick spreads day by day so a long sample is never held as one frame."""

    def __init__(self) -> None:
        self._parts: list[list[npt.NDArray[np.int32]]] = [[] for _ in range(HOURS_PER_DAY)]

    def add(self, time_utc: pd.Series, points: npt.NDArray[np.int32]) -> None:
        hours = time_utc.dt.hour.to_numpy()
        for hour in np.unique(hours):
            self._parts[int(hour)].append(points[hours == hour])

    def profile(self) -> list[SpreadHourStats]:
        result = []
        for hour, parts in enumerate(self._parts):
            if not parts:
                continue
            values = np.concatenate(parts)
            p50, p90, p99 = np.percentile(values, [50, 90, 99])
            result.append(
                SpreadHourStats(
                    hour_utc=hour,
                    ticks=len(values),
                    mean_points=round(float(values.mean()), 3),
                    median_points=float(p50),
                    p90_points=float(p90),
                    p99_points=float(p99),
                    max_points=int(values.max()),
                )
            )
        return result
