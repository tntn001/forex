"""Strategy families the research pipeline can optimise (FR-20, FR-24).

A family turns a flat parameter mapping (one point of its declared space, FR-22) into the
signal frame of the backtest engine. Indicators are prepared once per bar series and
shared by every parameter set evaluated on it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

import pandas as pd

from fxlab.rules.trend import TREND_SPACE, TrendIndicators, TrendParams, trend_signals

ParamValues = Mapping[str, float]


@dataclass(frozen=True, slots=True)
class StrategyFamily:
    name: str
    space: Mapping[str, tuple[float, ...]]
    max_warmup: int  # bars before any parameter set in the space can signal
    validate: Callable[[ParamValues], None]  # raises ValueError for an invalid combination
    signals: Callable[[pd.DataFrame, ParamValues, object | None], pd.DataFrame]
    prepare: Callable[[pd.DataFrame], object]  # shared indicator cache for these bars


def _trend_params(values: ParamValues) -> TrendParams:
    defaults = TrendParams()
    return TrendParams(
        fast=int(values.get("fast", defaults.fast)),
        slow=int(values.get("slow", defaults.slow)),
        adx_period=int(values.get("adx_period", defaults.adx_period)),
        adx_min=float(values.get("adx_min", defaults.adx_min)),
        atr_period=int(values.get("atr_period", defaults.atr_period)),
        sl_atr=float(values.get("sl_atr", defaults.sl_atr)),
        tp_atr=float(values.get("tp_atr", defaults.tp_atr)),
    )


def _trend_validate(values: ParamValues) -> None:
    _trend_params(values)


def _trend_signals(bars: pd.DataFrame, values: ParamValues, cache: object | None) -> pd.DataFrame:
    indicators = cache if isinstance(cache, TrendIndicators) else None
    return trend_signals(bars, _trend_params(values), indicators=indicators)


def _trend_warmup() -> int:
    longest = {k: max(v) for k, v in TREND_SPACE.items()}
    return _trend_params(longest | {"fast": min(TREND_SPACE["fast"])}).warmup


TREND = StrategyFamily(
    name="trend",
    space=TREND_SPACE,
    max_warmup=_trend_warmup(),
    validate=_trend_validate,
    signals=_trend_signals,
    prepare=TrendIndicators,
)

FAMILIES: Mapping[str, StrategyFamily] = {TREND.name: TREND}
