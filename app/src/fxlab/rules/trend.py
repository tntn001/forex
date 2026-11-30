"""Trend family (FR-24 a): EMA cross filtered by ADX, SL and TP as ATR multiples.

Rules, all on the closed bar i (the MQL5 EA reads the same values at shift 1):
- long when EMA(fast) crosses above EMA(slow): fast[i] > slow[i] and fast[i-1] <= slow[i-1];
  short on the mirror cross;
- the cross counts only when ADX(adx_period)[i] >= adx_min;
- SL distance = sl_atr * ATR(atr_period)[i], TP distance = tp_atr * ATR[i];
- every cross, filtered or not, exits an open position at the next open.

Must stay identical to ea/Experts/FxLab/FxLabSpikeEA.mq5.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import pandas as pd

from fxlab.indicators.library import FloatArray, adx, atr, ema
from fxlab.marketdata.bars import TIME

# FR-22: the optimisation space, as values per parameter (domain and step made explicit).
# Indicator periods for ADX and ATR stay at the EA's defaults.
TREND_SPACE: Mapping[str, tuple[float, ...]] = {
    "fast": (8, 13, 21, 34),
    "slow": (55, 89, 144, 200),
    "adx_min": (15.0, 20.0, 25.0, 30.0),
    "sl_atr": (1.0, 1.5, 2.0, 2.5),
    "tp_atr": (1.5, 2.0, 3.0, 4.0),
}


@dataclass(frozen=True, slots=True)
class TrendParams:
    fast: int = 21
    slow: int = 89
    adx_period: int = 14
    adx_min: float = 20.0
    atr_period: int = 14
    sl_atr: float = 1.5
    tp_atr: float = 3.0

    def __post_init__(self) -> None:
        if not 1 <= self.fast < self.slow:
            raise ValueError("need 1 <= fast < slow")
        if self.adx_period < 1 or self.atr_period < 1:
            raise ValueError("indicator periods must be positive")
        if self.sl_atr <= 0 or self.tp_atr <= 0:
            raise ValueError("sl_atr and tp_atr must be positive (FR-23: SL is mandatory)")

    @property
    def warmup(self) -> int:
        """Bars before the first usable signal; the slow EMA and ADX need the longest."""
        return 5 * max(self.slow, self.adx_period, self.atr_period)


@dataclass(slots=True)
class TrendIndicators:
    """Indicator values on one bar series, computed once per period and reused.

    An optimisation evaluates many parameter sets on the same bars; only the cheap
    cross and filter logic then runs per set.
    """

    bars: pd.DataFrame
    _cache: dict[tuple[str, int], FloatArray] = field(default_factory=dict)

    def get(self, name: str, period: int) -> FloatArray:
        key = (name, period)
        if key not in self._cache:
            high = self.bars["high"].to_numpy(dtype=np.float64)
            low = self.bars["low"].to_numpy(dtype=np.float64)
            close = self.bars["close"].to_numpy(dtype=np.float64)
            if name == "ema":
                self._cache[key] = ema(close, period)
            elif name == "adx":
                self._cache[key] = adx(high, low, close, period)[0]
            else:
                self._cache[key] = atr(high, low, close, period)
        return self._cache[key]


def trend_signals(
    bars: pd.DataFrame,
    params: TrendParams,
    start: datetime | None = None,
    *,
    indicators: TrendIndicators | None = None,
) -> pd.DataFrame:
    """Signal frame for the backtest engine; no signal before ``start`` or the warm-up.

    ``indicators`` must have been built on these same ``bars``.
    """
    ind = indicators if indicators is not None else TrendIndicators(bars)
    above = ind.get("ema", params.fast) > ind.get("ema", params.slow)
    cross = np.zeros(len(bars), dtype=np.int8)
    cross[1:] = np.where(above[1:] & ~above[:-1], 1, 0) - np.where(~above[1:] & above[:-1], 1, 0)
    cross[: params.warmup] = 0
    if start is not None:
        cross[(bars[TIME] < pd.Timestamp(start)).to_numpy()] = 0
    strength = ind.get("adx", params.adx_period)
    volatility = ind.get("atr", params.atr_period)
    direction = np.where(strength >= params.adx_min, cross, 0).astype(np.int8)
    active = direction != 0
    return pd.DataFrame(
        {
            "direction": direction,
            "sl_distance": np.where(active, params.sl_atr * volatility, np.nan),
            "tp_distance": np.where(active, params.tp_atr * volatility, np.nan),
            "exit": cross != 0,
        }
    )
