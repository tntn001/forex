"""Pair screening metrics (section 5.2, FR-10, FR-16) over one time window of H1 bars.

Indicators are computed on the whole history and then read inside the window, so the
first bars of the window have a settled value. Structure metrics (variance ratio, Hurst,
autocorrelation) describe whether a pair trends or reverts; they are reported, not scored.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np
import numpy.typing as npt
import pandas as pd

from fxlab.backtest.costs import money_per_price_unit
from fxlab.backtest.engine import BacktestConfig
from fxlab.backtest.sizing import position_size
from fxlab.domain.symbols import SymbolSpec
from fxlab.indicators.library import adx, atr
from fxlab.marketdata.bars import TIME
from fxlab.marketdata.quality import assess
from fxlab.rules.trend import TrendParams, trend_signals

INDICATOR_PERIOD = 14
TREND_ADX = 25.0  # ADX at or above this counts as a trending bar
VARIANCE_RATIO_LAG = 24  # one day of H1 returns
_HURST_MIN_CHUNK = 16


@dataclass(frozen=True, slots=True)
class PairMetrics:
    symbol: str
    bars: int
    median_spread_points: float
    cost_ratio: float  # (median spread + round-trip commission) / median ATR(14)
    atr_pct_median: float  # ATR(14) / close, in %
    atr_cv_monthly: float  # coefficient of variation of the monthly mean ATR %
    variance_ratio: float  # > 1 trending, < 1 mean-reverting (lag 24 h)
    hurst: float  # > 0.5 trending, < 0.5 mean-reverting (rescaled range)
    autocorr_1: float  # lag-1 autocorrelation of H1 log returns
    trend_share: float  # share of bars with ADX(14) >= 25
    high_vol_share: float  # share of bars with ATR % above its full-history median
    regime_switches_per_month: float  # trend <-> range changes
    weekend_gap_p95_atr: float  # 95th percentile weekend gap in median-ATR units
    weekend_gap_max_pips: float
    quality_score: float
    missing_bars: int
    price_jumps: int
    signals: int  # trend-family signals (default parameters) in the window
    feasible_signal_share: float  # FR-16: signals tradable at the minimum lot

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def variance_ratio(returns: npt.NDArray[np.float64], lag: int) -> float:
    if len(returns) <= lag * 2:
        return math.nan
    one = returns.var(ddof=1)
    summed = np.convolve(returns, np.ones(lag), mode="valid")
    return float(summed.var(ddof=1) / (lag * one)) if one > 0 else math.nan


def hurst(returns: npt.NDArray[np.float64]) -> float:
    """Rescaled-range estimate: slope of log(R/S) against log(chunk size)."""
    sizes, ratios = [], []
    size = _HURST_MIN_CHUNK
    while size <= len(returns) // 4:
        chunks = returns[: len(returns) // size * size].reshape(-1, size)
        deviations = np.cumsum(chunks - chunks.mean(axis=1, keepdims=True), axis=1)
        spread = deviations.max(axis=1) - deviations.min(axis=1)
        scale = chunks.std(axis=1)
        valid = scale > 0
        if valid.any():
            sizes.append(size)
            ratios.append(float(np.mean(spread[valid] / scale[valid])))
        size *= 2
    if len(sizes) < 3:  # a slope needs a few points
        return math.nan
    return float(np.polyfit(np.log(sizes), np.log(ratios), 1)[0])


def _feasible(
    bars: pd.DataFrame,
    signals: pd.DataFrame,
    spec: SymbolSpec,
    commission: float,
    config: BacktestConfig,
) -> tuple[int, float]:
    active = signals["direction"].to_numpy() != 0
    if not active.any():
        return 0, math.nan
    ok = [
        position_size(
            spec=spec,
            equity=config.initial_capital,
            risk_fraction=config.risk_fraction,
            sl_distance=float(sl),
            price=float(price),
            commission_per_lot_side=commission,
            max_lot=config.max_lot,
        ).rejected
        is None
        for sl, price in zip(
            signals["sl_distance"].to_numpy()[active],
            bars["close"].to_numpy()[active],
            strict=True,
        )
    ]
    return len(ok), sum(ok) / len(ok)


def pair_metrics(  # noqa: PLR0913 - one pair's full input
    bars: pd.DataFrame,
    *,
    window_start: pd.Timestamp,
    spec: SymbolSpec,
    median_spread_points: float,
    commission_per_lot_side: float,
    config: BacktestConfig,
) -> PairMetrics:
    """Metrics of the bars from ``window_start`` on; earlier bars only warm indicators up."""
    high = bars["high"].to_numpy(dtype=np.float64)
    low = bars["low"].to_numpy(dtype=np.float64)
    close = bars["close"].to_numpy(dtype=np.float64)
    volatility = atr(high, low, close, INDICATOR_PERIOD)
    strength = adx(high, low, close, INDICATOR_PERIOD)[0]
    atr_pct = volatility / close * 100
    history_median = float(np.nanmedian(atr_pct))
    signals = trend_signals(bars, TrendParams(), start=window_start.to_pydatetime())

    inside = (bars[TIME] >= window_start).to_numpy()
    window = bars[inside].reset_index(drop=True)
    if len(window) < 2:
        raise ValueError(f"{spec.symbol}: no bars in the screening window")
    vol, pct, trend = volatility[inside], atr_pct[inside], strength[inside] >= TREND_ADX
    median_atr = float(np.nanmedian(vol))
    median_close = float(np.median(window["close"]))
    commission_price = 2 * commission_per_lot_side / money_per_price_unit(spec, median_close)
    month = window[TIME].dt.year.to_numpy() * 12 + window[TIME].dt.month.to_numpy()
    monthly = pd.Series(pct).groupby(month).mean()
    returns = np.diff(np.log(window["close"].to_numpy(dtype=np.float64)))
    months = (window[TIME].iloc[-1] - window[TIME].iloc[0]) / pd.Timedelta(days=365.25 / 12)
    quality = assess(spec.symbol, window, spec.pip_size)
    count, feasible = _feasible(
        bars[inside].reset_index(drop=True),
        signals[inside].reset_index(drop=True),
        spec,
        commission_per_lot_side,
        config,
    )
    return PairMetrics(
        symbol=spec.symbol,
        bars=len(window),
        median_spread_points=median_spread_points,
        cost_ratio=(median_spread_points * spec.point + commission_price) / median_atr,
        atr_pct_median=float(np.nanmedian(pct)),
        atr_cv_monthly=float(monthly.std(ddof=1) / monthly.mean()) if len(monthly) > 1 else 0.0,
        variance_ratio=variance_ratio(returns, VARIANCE_RATIO_LAG),
        hurst=hurst(returns),
        autocorr_1=float(np.corrcoef(returns[:-1], returns[1:])[0, 1]),
        trend_share=float(trend.mean()),
        high_vol_share=float((pct > history_median).mean()),
        regime_switches_per_month=float(np.count_nonzero(trend[1:] != trend[:-1]) / months),
        weekend_gap_p95_atr=quality.weekend_gap_p95_pips * spec.pip_size / median_atr,
        weekend_gap_max_pips=quality.weekend_gap_max_pips,
        quality_score=quality.score,
        missing_bars=quality.missing_bars,
        price_jumps=quality.price_jumps,
        signals=count,
        feasible_signal_share=feasible,
    )
