from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from fakes import EURUSD, trading_bars, utc
from fxlab.backtest.costs import money_per_price_unit
from fxlab.backtest.engine import BacktestConfig
from fxlab.indicators.library import atr
from fxlab.marketdata.bars import TIME
from fxlab.screening.metrics import PairMetrics, hurst, pair_metrics, variance_ratio
from fxlab.screening.ranking import ScreeningConfig, rank_pairs, rejections

BARS = trading_bars(utc(2023, 1, 1, 22), utc(2025, 1, 1), seed=5)
START = pd.Timestamp(utc(2024, 1, 1))


def test_structure_metrics_of_a_random_walk() -> None:
    returns = np.random.default_rng(1).normal(0, 1, 20_000)
    assert variance_ratio(returns, 24) == pytest.approx(1.0, abs=0.1)
    assert hurst(returns) == pytest.approx(0.5, abs=0.1)
    trending = np.convolve(returns, np.ones(10), mode="valid")  # positively autocorrelated
    assert variance_ratio(trending, 24) > 1.5
    assert np.isnan(variance_ratio(returns[:10], 24))
    assert np.isnan(hurst(returns[:40]))


def test_pair_metrics_on_the_window() -> None:
    metrics = pair_metrics(
        BARS,
        window_start=START,
        spec=EURUSD,
        median_spread_points=2.0,
        commission_per_lot_side=3.5,
        config=BacktestConfig(),
    )
    window = BARS[BARS[TIME] >= START]
    assert metrics.bars == len(window)
    high, low, close = (BARS[c].to_numpy() for c in ("high", "low", "close"))
    median_atr = float(np.nanmedian(atr(high, low, close, 14)[(BARS[TIME] >= START).to_numpy()]))
    commission = 7.0 / money_per_price_unit(EURUSD, float(window["close"].median()))
    assert metrics.cost_ratio == pytest.approx((2 * EURUSD.point + commission) / median_atr)
    assert metrics.signals > 0
    assert 0.0 <= metrics.feasible_signal_share <= 1.0
    assert metrics.quality_score == pytest.approx(1.0)
    assert metrics.atr_cv_monthly > 0
    assert 0.0 <= metrics.trend_share <= 1.0
    assert metrics.regime_switches_per_month > 0
    # a richer account can trade every signal at the minimum lot
    rich = pair_metrics(
        BARS,
        window_start=START,
        spec=EURUSD,
        median_spread_points=2.0,
        commission_per_lot_side=3.5,
        config=BacktestConfig(initial_capital=1e6),
    )
    assert rich.feasible_signal_share == 1.0
    with pytest.raises(ValueError, match="no bars"):
        pair_metrics(
            BARS,
            window_start=pd.Timestamp(utc(2030, 1, 1)),
            spec=EURUSD,
            median_spread_points=2.0,
            commission_per_lot_side=3.5,
            config=BacktestConfig(),
        )


def _pair(symbol: str, **changes: float) -> PairMetrics:
    base = PairMetrics(
        symbol=symbol,
        bars=1000,
        median_spread_points=1.0,
        cost_ratio=0.05,
        atr_pct_median=0.1,
        atr_cv_monthly=0.2,
        variance_ratio=1.0,
        hurst=0.5,
        autocorr_1=0.0,
        trend_share=0.5,
        high_vol_share=0.5,
        regime_switches_per_month=40.0,
        weekend_gap_p95_atr=3.0,
        weekend_gap_max_pips=20.0,
        quality_score=1.0,
        missing_bars=0,
        price_jumps=0,
        signals=100,
        feasible_signal_share=0.8,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def test_hard_filters() -> None:
    config = ScreeningConfig()
    assert rejections(_pair("A"), config) == ()
    bad = _pair("B", quality_score=0.9, cost_ratio=0.5, feasible_signal_share=0.1)
    assert rejections(bad, config) == ("data_quality", "cost_too_high", "too_few_feasible_signals")
    assert rejections(_pair("C", feasible_signal_share=float("nan")), config) == (
        "too_few_feasible_signals",
    )


def test_ranking_puts_passing_pairs_first_and_scores_components() -> None:
    pairs = [
        _pair("CHEAP", cost_ratio=0.02),
        _pair("DEAR", cost_ratio=0.08),
        _pair("FAIL", cost_ratio=0.01, quality_score=0.5),
    ]
    ranked = rank_pairs(pairs, ScreeningConfig(weights={"cost_ratio": 1.0}))
    assert [p.metrics.symbol for p in ranked] == ["CHEAP", "DEAR", "FAIL"]
    assert [p.rank for p in ranked] == [1, 2, 3]
    assert ranked[2].components["cost_ratio"] == 1.0  # still the cheapest, but rejected
    assert ranked[0].score == pytest.approx(0.5)
    assert ranked[1].score == 0.0
    assert not ranked[2].passed
    single = rank_pairs([_pair("ONLY")], ScreeningConfig())
    assert single[0].score == 1.0
    assert rank_pairs([], ScreeningConfig()) == []


def test_screening_config_validation() -> None:
    with pytest.raises(ValueError, match="no such scored metric"):
        ScreeningConfig(weights={"hurst": 1.0})
    with pytest.raises(ValueError, match="positive sum"):
        ScreeningConfig(weights={"cost_ratio": 0.0})
