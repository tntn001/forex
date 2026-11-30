from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from fakes import trading_bars, utc
from fxlab.indicators.library import adx, atr, ema
from fxlab.marketdata.bars import TIME
from fxlab.rules.trend import TrendParams, trend_signals

BARS = trading_bars(utc(2024, 1, 1, 22), utc(2024, 4, 1), seed=3)
PARAMS = TrendParams(fast=5, slow=20, adx_period=14, adx_min=0.0, atr_period=14)


def test_params_validation() -> None:
    with pytest.raises(ValueError, match="fast < slow"):
        TrendParams(fast=20, slow=20)
    with pytest.raises(ValueError, match="periods"):
        TrendParams(atr_period=0)
    with pytest.raises(ValueError, match="SL is mandatory"):
        TrendParams(sl_atr=0)
    assert TrendParams().warmup == 5 * 89


def test_signals_follow_ema_crosses_with_atr_stops() -> None:
    signals = trend_signals(BARS, PARAMS)
    close = BARS["close"].to_numpy()
    above = ema(close, 5) > ema(close, 20)
    cross = np.flatnonzero(above[1:] != above[:-1]) + 1
    cross = cross[cross >= PARAMS.warmup]
    assert len(cross) > 5
    assert list(np.flatnonzero(signals["exit"])) == list(cross)
    assert list(np.flatnonzero(signals["direction"])) == list(cross)
    first = int(cross[0])
    expected = 1 if above[first] else -1
    assert signals["direction"].iloc[first] == expected
    vol = atr(BARS["high"].to_numpy(), BARS["low"].to_numpy(), close, 14)[first]
    assert signals["sl_distance"].iloc[first] == pytest.approx(1.5 * vol)
    assert signals["tp_distance"].iloc[first] == pytest.approx(3.0 * vol)
    assert signals["sl_distance"].isna().sum() == len(BARS) - len(cross)


def test_adx_filter_keeps_the_exit() -> None:
    strict = trend_signals(BARS, TrendParams(fast=5, slow=20, adx_min=101.0))
    assert (strict["direction"] == 0).all()
    assert strict["exit"].sum() > 0
    middle = trend_signals(BARS, TrendParams(fast=5, slow=20, adx_min=25.0))
    strength = adx(BARS["high"].to_numpy(), BARS["low"].to_numpy(), BARS["close"].to_numpy(), 14)[0]
    taken = middle["direction"] != 0
    assert (strength[taken.to_numpy()] >= 25).all()
    assert 0 < taken.sum() < middle["exit"].sum()


def test_no_signal_before_start() -> None:
    start = utc(2024, 3, 1)
    signals = trend_signals(BARS, PARAMS, start=start)
    early = (BARS[TIME] < pd.Timestamp(start)).to_numpy()
    assert not signals["exit"][early].any()
    assert signals["exit"][~early].any()
