"""Data quality report for one symbol's H1 bars (FR-04).

Gaps are classified on the server clock, where the trading week is Monday 00:00 to
Friday 24:00: hours on Saturday or Sunday are the weekend, and so are Friday's last hours
when the gap runs into the weekend (the broker often closes the week early). Hours inside
the Christmas and New Year windows are holidays. Any other absent hour is a missing bar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from fxlab.domain.server_time import utc_series_to_server
from fxlab.marketdata.bars import TIME

# A close-to-close move larger than this many times the symbol's median absolute H1 move
# is reported as a price jump for review. It is not treated as an error.
# 20x keeps routine news moves out and flags events such as the 2016 Brexit vote.
JUMP_FACTOR = 20.0
# (month, day) dates on the server clock whose absent hours count as holiday, not missing.
HOLIDAY_DATES = frozenset({(12, 24), (12, 25), (12, 26), (12, 31), (1, 1), (1, 2)})
MAX_SAMPLES = 20

_FRIDAY = 4
_SATURDAY = 5
# Friday server hours from here on are treated as the weekend when the gap reaches Saturday.
FRIDAY_EARLY_CLOSE_HOUR = 22


@dataclass(frozen=True, slots=True)
class QualityReport:
    symbol: str
    bars: int
    missing_bars: int
    holiday_bars: int
    duplicate_bars: int
    invalid_ohlc: int
    price_jumps: int
    weekend_gaps: int
    weekend_gap_max_pips: float
    weekend_gap_p95_pips: float
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def expected_bars(self) -> int:
        return self.bars + self.missing_bars

    @property
    def score(self) -> float:
        """Share of expected bars that are present and valid, in [0, 1]."""
        if self.expected_bars == 0:
            return 0.0
        good = self.bars - self.invalid_ohlc
        return max(0.0, good / self.expected_bars)


def _classify_gap(start: pd.Timestamp, end: pd.Timestamp) -> tuple[int, int, int]:
    """Count (weekend, holiday, missing) hours strictly between two server bar times."""
    hours = pd.date_range(start, end, freq="h", inclusive="neither")
    weekday = hours.day_of_week
    weekend = weekday >= _SATURDAY
    if weekend.any():
        weekend |= (weekday == _FRIDAY) & (hours.hour >= FRIDAY_EARLY_CLOSE_HOUR)
    holiday = ~weekend & np.array(
        [(m, d) in HOLIDAY_DATES for m, d in zip(hours.month, hours.day, strict=True)],
        dtype=bool,
    )
    n_weekend = int(weekend.sum())
    n_holiday = int(holiday.sum())
    return n_weekend, n_holiday, len(hours) - n_weekend - n_holiday


def assess(symbol: str, bars: pd.DataFrame, pip_size: float) -> QualityReport:
    duplicate_bars = int(bars[TIME].duplicated().sum())
    frame = bars.drop_duplicates(TIME, keep="last").sort_values(TIME).reset_index(drop=True)
    times = frame[TIME]
    server = utc_series_to_server(times)

    o, h, lo, c = (frame[col].to_numpy() for col in ("open", "high", "low", "close"))
    invalid_mask = (
        ~np.isfinite(o + h + lo + c)
        | (np.minimum.reduce([o, h, lo, c]) <= 0)
        | (h < lo)
        | (h < np.maximum(o, c))
        | (lo > np.minimum(o, c))
    )

    missing = holiday = 0
    missing_ranges: list[dict[str, Any]] = []
    after_weekend = np.zeros(len(frame), dtype=bool)
    after_any_gap = np.zeros(len(frame), dtype=bool)
    step = server.diff()
    for i in np.flatnonzero(step > pd.Timedelta(hours=1)):
        n_weekend, n_holiday, n_missing = _classify_gap(server.iloc[i - 1], server.iloc[i])
        after_any_gap[i] = True
        after_weekend[i] = n_weekend > 0
        holiday += n_holiday
        missing += n_missing
        if n_missing and len(missing_ranges) < MAX_SAMPLES:
            missing_ranges.append(
                {"after": times.iloc[i - 1].isoformat(), "bars": n_missing},
            )

    returns = np.log(frame["close"]).diff().to_numpy()
    in_session = ~after_any_gap & np.isfinite(returns)
    median_move = float(np.median(np.abs(returns[in_session]))) if in_session.any() else 0.0
    jump_mask = in_session & (np.abs(returns) > JUMP_FACTOR * median_move) & (median_move > 0)
    jumps = sorted(np.flatnonzero(jump_mask), key=lambda i: -abs(returns[i]))

    gap_pips = np.abs(o[1:] - c[:-1])[after_weekend[1:]] / pip_size
    return QualityReport(
        symbol=symbol,
        bars=len(frame),
        missing_bars=missing,
        holiday_bars=holiday,
        duplicate_bars=duplicate_bars,
        invalid_ohlc=int(invalid_mask.sum()),
        price_jumps=int(jump_mask.sum()),
        weekend_gaps=len(gap_pips),
        weekend_gap_max_pips=round(float(gap_pips.max()), 1) if len(gap_pips) else 0.0,
        weekend_gap_p95_pips=(
            round(float(np.percentile(gap_pips, 95)), 1) if len(gap_pips) else 0.0
        ),
        details={
            "first_bar": times.iloc[0].isoformat() if len(frame) else None,
            "last_bar": times.iloc[-1].isoformat() if len(frame) else None,
            "missing_ranges": missing_ranges,
            "invalid_ohlc_at": [t.isoformat() for t in times[invalid_mask][:MAX_SAMPLES]],
            "median_abs_return": median_move,
            "largest_jumps": [
                {"at": times.iloc[i].isoformat(), "return_pct": round(returns[i] * 100, 3)}
                for i in jumps[:MAX_SAMPLES]
            ],
        },
    )
