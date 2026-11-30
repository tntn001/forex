from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from fakes import EURUSD, trading_bars, utc
from fxlab.marketdata.bars import (
    BAR_COLUMNS,
    TIME,
    empty_bars,
    merge_bars,
    normalize_bars,
    validate_bars,
)
from fxlab.marketdata.quality import assess
from fxlab.marketdata.snapshot import content_hash
from fxlab.marketdata.spread import SpreadAccumulator, spread_points


def bump(frame: pd.DataFrame, row: int, column: str, delta: float) -> None:
    values = frame[column].to_numpy().copy()
    values[row] += delta
    frame[column] = values


def stamp(frame: pd.DataFrame, row: int) -> str:
    return pd.Timestamp(frame[TIME].iloc[row]).isoformat()


# A clean week: server Monday 2026-11-23 00:00 to Friday 24:00 (UTC+2).
WEEK = trading_bars(utc(2026, 11, 22, 22), utc(2026, 11, 29, 22))


# ---------------------------------------------------------------------- symbols


def test_pip_size_and_terms() -> None:
    assert EURUSD.pip_size == pytest.approx(0.0001)
    jpy = replace(EURUSD, symbol="USDJPY", digits=3, point=0.001)
    assert jpy.pip_size == pytest.approx(0.01)
    assert replace(EURUSD, digits=2, point=0.01).pip_size == pytest.approx(0.01)
    assert EURUSD.same_terms(replace(EURUSD, tick_value=0.63))
    assert not EURUSD.same_terms(replace(EURUSD, swap_long=-8.0))


# ---------------------------------------------------------------------- bars


def test_week_fixture_has_120_bars() -> None:
    assert len(WEEK) == 120
    validate_bars(WEEK)


def test_merge_adds_and_revises() -> None:
    first, second = WEEK.iloc[:60].reset_index(drop=True), WEEK.iloc[50:].reset_index(drop=True)
    changed = second.copy()
    bump(changed, 0, "close", 0.001)
    merged, stats = merge_bars(first, changed)
    assert len(merged) == 120
    assert (stats.added, stats.revised) == (60, 1)
    assert merged["close"].iloc[50] == changed["close"].iloc[0]
    _, again = merge_bars(merged, changed)
    assert (again.added, again.revised) == (0, 0)


def test_merge_into_empty() -> None:
    merged, stats = merge_bars(empty_bars(), WEEK)
    assert stats.added == 120
    pd.testing.assert_frame_equal(merged, WEEK)


def test_validate_rejects_bad_frames() -> None:
    with pytest.raises(ValueError, match="columns"):
        validate_bars(WEEK.drop(columns="spread"))
    with pytest.raises(ValueError, match="dtype"):
        validate_bars(WEEK.astype({"spread": "int64"}))
    with pytest.raises(ValueError, match="strictly increasing"):
        validate_bars(pd.concat([WEEK, WEEK.iloc[:1]], ignore_index=True))
    with pytest.raises(ValueError, match="lacks columns"):
        normalize_bars(WEEK.drop(columns="open"))


# ---------------------------------------------------------------------- quality


def test_clean_week_is_perfect() -> None:
    report = assess("EURUSD", WEEK, EURUSD.pip_size)
    assert report.bars == 120
    assert report.missing_bars == report.holiday_bars == report.duplicate_bars == 0
    assert report.invalid_ohlc == report.price_jumps == 0
    assert report.score == 1.0


def test_weekend_and_friday_early_close_are_not_missing() -> None:
    two_weeks = trading_bars(utc(2026, 11, 15, 22), utc(2026, 11, 29, 22))
    # Drop Friday 22:00 and 23:00 server of the first week (early weekly close).
    early_close = two_weeks[TIME].isin([utc(2026, 11, 20, 20), utc(2026, 11, 20, 21)])
    report = assess("EURUSD", two_weeks[~early_close], EURUSD.pip_size)
    assert report.missing_bars == 0
    assert report.weekend_gaps == 1
    assert report.weekend_gap_max_pips > 0


def test_counts_problems() -> None:
    bars = WEEK.copy()
    bump(bars, 10, "high", bars["low"].iloc[10] - bars["high"].iloc[10] - 0.001)  # high < low
    bars.loc[30:, ["open", "high", "low", "close"]] *= 1.05  # 5% jump at bar 30
    bars = bars.drop(index=[50, 51, 52])  # Wednesday hole
    bars = pd.concat([bars, bars.iloc[[0]]])  # duplicate
    report = assess("EURUSD", bars, EURUSD.pip_size)
    assert report.missing_bars == 3
    assert report.duplicate_bars == 1
    assert report.invalid_ohlc == 1
    assert report.price_jumps == 1
    assert report.details["largest_jumps"][0]["at"] == stamp(WEEK, 30)
    assert report.details["missing_ranges"] == [{"after": stamp(WEEK, 49), "bars": 3}]
    assert report.score == pytest.approx(116 / 120)


def test_christmas_counts_as_holiday() -> None:
    week = trading_bars(utc(2025, 12, 21, 22), utc(2025, 12, 28, 22))
    server_christmas = week[TIME].dt.tz_convert("Etc/GMT-2").dt.day == 25
    report = assess("EURUSD", week[~server_christmas], EURUSD.pip_size)
    assert report.holiday_bars == 24
    assert report.missing_bars == 0


def test_empty_frame() -> None:
    report = assess("EURUSD", empty_bars(), EURUSD.pip_size)
    assert report.bars == 0
    assert report.score == 0.0


# ---------------------------------------------------------------------- snapshot hash


def test_hash_is_stable_and_sensitive() -> None:
    other = trading_bars(utc(2026, 11, 22, 22), utc(2026, 11, 29, 22), seed=1)
    digest = content_hash({"EURUSD": WEEK, "GBPUSD": other})
    assert digest == content_hash({"GBPUSD": other.copy(), "EURUSD": WEEK.copy()})
    assert digest != content_hash({"EURUSD": other, "GBPUSD": WEEK})
    changed = WEEK.copy()
    bump(changed, 5, "tick_volume", 1)
    assert digest != content_hash({"EURUSD": changed, "GBPUSD": other})
    assert len(digest) == 64


# ---------------------------------------------------------------------- spread


def test_spread_profile_by_hour() -> None:
    times = pd.Series(pd.date_range("2026-11-24", periods=48, freq="h", tz="UTC"))
    bid = pd.Series(np.full(48, 1.1))
    ask = bid + np.where(times.dt.hour == 22, 0.0004, 0.00001)
    acc = SpreadAccumulator()
    acc.add(times.iloc[:24], spread_points(bid.iloc[:24], ask.iloc[:24], 0.00001))
    acc.add(times.iloc[24:], spread_points(bid.iloc[24:], ask.iloc[24:], 0.00001))
    profile = {h.hour_utc: h for h in acc.profile()}
    assert len(profile) == 24
    assert profile[22].median_points == 40
    assert profile[3].ticks == 2
    assert profile[3].max_points == 1


def test_empty_profile() -> None:
    assert SpreadAccumulator().profile() == []


def test_bar_columns_order_is_fixed() -> None:
    assert BAR_COLUMNS == ("time_utc", "open", "high", "low", "close", "tick_volume", "spread")
