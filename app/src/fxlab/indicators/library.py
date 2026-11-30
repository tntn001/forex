"""Indicators that reproduce MT5's built-in iMA, iRSI, iATR, iADX and iBands (FR-25).

Each function follows the reference implementation MetaQuotes ships with the terminal
(MQL5/Indicators/Examples and MQL5/Include/MovingAverages.mqh), including how the
recursive ones are seeded. Recursive indicators therefore depend on where the series
starts; they agree with MT5 once the seed has decayed (see ``warmup``).

Inputs are float64 arrays ordered oldest first. Outputs have the same length, with NaN
where MT5 has no value yet.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
from numpy.lib.stride_tricks import sliding_window_view

FloatArray = npt.NDArray[np.float64]


def _check(period: int, *series: FloatArray) -> int:
    if period < 1:
        raise ValueError(f"period must be >= 1, got {period}")
    lengths = {len(s) for s in series}
    if len(lengths) != 1:
        raise ValueError(f"input series differ in length: {sorted(lengths)}")
    return lengths.pop()


def _nan(n: int) -> FloatArray:
    return np.full(n, np.nan)


# ---------------------------------------------------------------------- moving averages


def sma(price: FloatArray, period: int) -> FloatArray:
    """MODE_SMA: mean of the last ``period`` values."""
    n = _check(period, price)
    out = _nan(n)
    if n >= period:
        out[period - 1 :] = sliding_window_view(price, period).mean(axis=1)
    return out


def ema(price: FloatArray, period: int) -> FloatArray:
    """MODE_EMA: alpha = 2 / (period + 1), seeded with the first price."""
    n = _check(period, price)
    out = _nan(n)
    if n == 0:
        return out
    alpha = 2.0 / (period + 1.0)
    value = float(price[0])
    out[0] = value
    for i in range(1, n):
        value = float(price[i]) * alpha + value * (1.0 - alpha)
        out[i] = value
    return out


def smma(price: FloatArray, period: int) -> FloatArray:
    """MODE_SMMA: seeded with the SMA of the first ``period`` values."""
    n = _check(period, price)
    out = _nan(n)
    if n < period:
        return out
    value = float(price[:period].mean())
    out[period - 1] = value
    for i in range(period, n):
        value = (value * (period - 1) + float(price[i])) / period
        out[i] = value
    return out


def lwma(price: FloatArray, period: int) -> FloatArray:
    """MODE_LWMA: weights 1..period, the newest value weighted most."""
    n = _check(period, price)
    out = _nan(n)
    if n >= period:
        weights = np.arange(1, period + 1, dtype=np.float64)
        out[period - 1 :] = sliding_window_view(price, period) @ weights / weights.sum()
    return out


# ---------------------------------------------------------------------- oscillators


def rsi(price: FloatArray, period: int) -> FloatArray:
    """iRSI: Wilder smoothing seeded with the mean gain/loss of the first ``period`` moves."""
    n = _check(period, price)
    out = _nan(n)
    if n <= period:
        return out
    diff = np.diff(price)
    gains = np.where(diff > 0.0, diff, 0.0)
    losses = np.where(diff < 0.0, -diff, 0.0)
    pos = float(gains[:period].sum()) / period
    neg = float(losses[:period].sum()) / period
    for i in range(period, n):
        if i > period:
            pos = (pos * (period - 1) + float(gains[i - 1])) / period
            neg = (neg * (period - 1) + float(losses[i - 1])) / period
        if neg != 0.0:
            out[i] = 100.0 - 100.0 / (1.0 + pos / neg)
        else:
            out[i] = 100.0 if pos != 0.0 else 50.0
    return out


def adx(
    high: FloatArray, low: FloatArray, close: FloatArray, period: int
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """iADX (MetaQuotes variant, not Wilder's ADXW): returns (adx, +DI, -DI).

    Directional movement is normalised by the bar's true range and smoothed with an EMA
    of ``period`` seeded at zero, so it needs a long warm-up.
    """
    n = _check(period, high, low, close)
    adx_out, pdi_out, ndi_out = _nan(n), _nan(n), _nan(n)
    if n < max(period, 2):
        return adx_out, pdi_out, ndi_out
    alpha = 2.0 / (period + 1.0)
    pdi = ndi = adx_value = 0.0
    for i in range(1, n):
        up = max(float(high[i] - high[i - 1]), 0.0)
        down = max(float(low[i - 1] - low[i]), 0.0)
        if up > down:
            down = 0.0
        elif up < down:
            up = 0.0
        else:
            up = down = 0.0
        prev_close = float(close[i - 1])
        tr = max(
            abs(float(high[i] - low[i])),
            abs(float(high[i]) - prev_close),
            abs(float(low[i]) - prev_close),
        )
        pd_raw = 100.0 * up / tr if tr != 0.0 else 0.0
        nd_raw = 100.0 * down / tr if tr != 0.0 else 0.0
        pdi = pd_raw * alpha + pdi * (1.0 - alpha)
        ndi = nd_raw * alpha + ndi * (1.0 - alpha)
        total = pdi + ndi
        dx = 100.0 * abs((pdi - ndi) / total) if total != 0.0 else 0.0
        adx_value = dx * alpha + adx_value * (1.0 - alpha)
        pdi_out[i], ndi_out[i], adx_out[i] = pdi, ndi, adx_value
    return adx_out, pdi_out, ndi_out


# ---------------------------------------------------------------------- volatility


def true_range(high: FloatArray, low: FloatArray, close: FloatArray) -> FloatArray:
    """max(high, previous close) - min(low, previous close); undefined on the first bar."""
    _check(1, high, low, close)
    out = _nan(len(high))
    out[1:] = np.maximum(high[1:], close[:-1]) - np.minimum(low[1:], close[:-1])
    return out


def atr(high: FloatArray, low: FloatArray, close: FloatArray, period: int) -> FloatArray:
    """iATR: simple average of the last ``period`` true ranges (not Wilder smoothing)."""
    n = _check(period, high, low, close)
    out = _nan(n)
    if n > period:
        tr = true_range(high, low, close)
        out[period:] = sliding_window_view(tr[1:], period).mean(axis=1)
    return out


def bands(
    price: FloatArray, period: int, deviations: float
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """iBands: (upper, middle, lower) with the population standard deviation."""
    n = _check(period, price)
    upper, middle, lower = _nan(n), _nan(n), _nan(n)
    if n >= period:
        windows = sliding_window_view(price, period)
        mid = windows.mean(axis=1)
        std = np.sqrt(((windows - mid[:, None]) ** 2).mean(axis=1))
        middle[period - 1 :] = mid
        upper[period - 1 :] = mid + deviations * std
        lower[period - 1 :] = mid - deviations * std
    return upper, middle, lower
