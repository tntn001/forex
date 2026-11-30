"""Indicators against literal ports of MetaQuotes' reference loops and hand-checked values."""

from __future__ import annotations

import math

import numpy as np
import pytest

from fxlab.indicators import library as ind

RNG = np.random.default_rng(7)
N = 600
CLOSE = 1.1 * np.exp(np.cumsum(RNG.normal(0, 0.001, N)))
SPREAD = np.abs(RNG.normal(0, 0.0008, N))
HIGH = CLOSE + SPREAD
LOW = CLOSE - np.abs(RNG.normal(0, 0.0008, N))
TOL = 1e-12


def close_enough(actual: np.ndarray, expected: np.ndarray, start: int) -> None:
    np.testing.assert_allclose(actual[start:], expected[start:], rtol=0, atol=TOL)
    assert np.isnan(actual[: max(start - 1, 0)]).all() or start == 0


# ---------------------------------------------------------------------- reference ports
# Written the way MQL5/Indicators/Examples/*.mq5 compute, bar by bar, with the running sums
# MT5 uses where they differ from a straight window mean.


def ref_atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, p: int) -> np.ndarray:
    tr = np.zeros(len(close))
    out = np.zeros(len(close))
    for i in range(1, len(close)):
        tr[i] = max(high[i], close[i - 1]) - min(low[i], close[i - 1])
    out[p] = tr[1 : p + 1].sum() / p
    for i in range(p + 1, len(close)):
        out[i] = out[i - 1] + (tr[i] - tr[i - p]) / p
    return out


def ref_sma_running(price: np.ndarray, p: int) -> np.ndarray:
    out = np.zeros(len(price))
    out[p - 1] = price[:p].sum() / p
    for i in range(p, len(price)):
        out[i] = out[i - 1] + (price[i] - price[i - p]) / p
    return out


def ref_bands(price: np.ndarray, p: int, k: float) -> tuple[np.ndarray, ...]:
    mid, up, lo = np.zeros(len(price)), np.zeros(len(price)), np.zeros(len(price))
    for i in range(p - 1, len(price)):
        mid[i] = sum(price[i - j] for j in range(p)) / p
        std = math.sqrt(sum((price[i - j] - mid[i]) ** 2 for j in range(p)) / p)
        up[i], lo[i] = mid[i] + k * std, mid[i] - k * std
    return up, mid, lo


def ref_lwma(price: np.ndarray, p: int) -> np.ndarray:
    out = np.zeros(len(price))
    for pos in range(p - 1, len(price)):
        total, wsum = 0.0, 0
        for i in range(p, 0, -1):
            wsum += i
            total += price[pos - i + 1] * (p - i + 1)
        out[pos] = total / wsum
    return out


# ---------------------------------------------------------------------- moving averages


@pytest.mark.parametrize("period", [1, 5, 20])
def test_sma_matches_running_sum(period: int) -> None:
    close_enough(ind.sma(CLOSE, period), ref_sma_running(CLOSE, period), period - 1)


@pytest.mark.parametrize("period", [3, 20])
def test_lwma(period: int) -> None:
    close_enough(ind.lwma(CLOSE, period), ref_lwma(CLOSE, period), period - 1)


def test_ema_seeded_with_first_price() -> None:
    out = ind.ema(np.array([1.0, 2.0, 3.0]), 3)  # alpha = 0.5
    np.testing.assert_allclose(out, [1.0, 1.5, 2.25])


def test_smma_seeded_with_sma() -> None:
    out = ind.smma(np.array([1.0, 2.0, 3.0, 6.0]), 3)
    assert np.isnan(out[:2]).all()
    np.testing.assert_allclose(out[2:], [2.0, (2.0 * 2 + 6.0) / 3])


def test_constant_series() -> None:
    flat = np.full(50, 1.25)
    for out in (ind.sma(flat, 10), ind.ema(flat, 10), ind.smma(flat, 10), ind.lwma(flat, 10)):
        np.testing.assert_allclose(out[~np.isnan(out)], 1.25)
    assert (ind.rsi(flat, 14)[14:] == 50.0).all()
    upper, middle, lower = ind.bands(flat, 20, 2.0)
    np.testing.assert_allclose(upper[19:], middle[19:])
    np.testing.assert_allclose(lower[19:], 1.25)


# ---------------------------------------------------------------------- oscillators


def test_rsi_extremes_and_known_value() -> None:
    rising = np.arange(1.0, 30.0)
    assert (ind.rsi(rising, 14)[14:] == 100.0).all()
    assert (ind.rsi(rising[::-1], 14)[14:] == 0.0).all()
    # Period 2 by hand: moves +1, -1 -> pos 0.5, neg 0.5 -> 50; then +2 -> pos 1.25, neg 0.25.
    out = ind.rsi(np.array([1.0, 2.0, 1.0, 3.0]), 2)
    assert np.isnan(out[:2]).all()
    np.testing.assert_allclose(out[2:], [50.0, 100.0 - 100.0 / (1.0 + 1.25 / 0.25)])


def test_rsi_bounds() -> None:
    out = ind.rsi(CLOSE, 14)
    assert np.isnan(out[:14]).all()
    assert ((out[14:] >= 0) & (out[14:] <= 100)).all()


def test_adx_known_steps() -> None:
    # Bar 1: up move 1, down 0, true range 2 -> +DM 50%, alpha = 0.5 for period 3.
    high = np.array([10.0, 11.0, 11.0])
    low = np.array([9.0, 9.0, 9.0])
    close = np.array([9.5, 10.5, 10.0])
    adx, pdi, mdi = ind.adx(high, low, close, 3)
    assert np.isnan([adx[0], pdi[0], mdi[0]]).all()
    assert pdi[1] == pytest.approx(25.0)  # 50 * 0.5
    assert mdi[1] == 0.0
    assert adx[1] == pytest.approx(50.0)  # dx 100 * 0.5
    assert pdi[2] == pytest.approx(12.5)  # no move: decays by half
    assert adx[2] == pytest.approx(75.0)


def test_adx_ranges() -> None:
    adx, pdi, mdi = ind.adx(HIGH, LOW, CLOSE, 14)
    for line in (adx, pdi, mdi):
        assert ((line[1:] >= 0) & (line[1:] <= 100)).all()


# ---------------------------------------------------------------------- volatility


@pytest.mark.parametrize("period", [1, 14])
def test_atr_matches_running_average(period: int) -> None:
    close_enough(ind.atr(HIGH, LOW, CLOSE, period), ref_atr(HIGH, LOW, CLOSE, period), period)
    assert np.isnan(ind.atr(HIGH, LOW, CLOSE, period)[:period]).all()


def test_bands_match_reference() -> None:
    ours = ind.bands(CLOSE, 20, 2.0)
    for got, want in zip(ours, ref_bands(CLOSE, 20, 2.0), strict=True):
        close_enough(got, want, 19)


# ---------------------------------------------------------------------- edge cases


def test_short_and_invalid_input() -> None:
    short = CLOSE[:5]
    assert np.isnan(ind.sma(short, 10)).all()
    assert np.isnan(ind.smma(short, 10)).all()
    assert np.isnan(ind.lwma(short, 10)).all()
    assert np.isnan(ind.rsi(short, 10)).all()
    assert np.isnan(ind.atr(short, short, short, 10)).all()
    assert all(np.isnan(x).all() for x in ind.adx(short[:1], short[:1], short[:1], 14))
    assert all(np.isnan(x).all() for x in ind.bands(short, 10, 2.0))
    assert len(ind.ema(np.array([]), 5)) == 0
    with pytest.raises(ValueError, match="period"):
        ind.sma(CLOSE, 0)
    with pytest.raises(ValueError, match="length"):
        ind.atr(HIGH, LOW[:-1], CLOSE, 14)
