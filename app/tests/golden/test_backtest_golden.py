"""Golden backtest: fixed data + fixed strategy -> stored result (section 12).

Any change in the stored result must be reviewed. To accept a reviewed change, run
``$env:FXLAB_UPDATE_GOLDEN = "1"; uv run pytest tests/golden`` and commit the new JSON.
"""

from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd

from fakes import EURUSD
from fxlab.backtest.costs import CostModel
from fxlab.backtest.engine import BacktestConfig, run_backtest
from fxlab.backtest.metrics import compute_metrics
from fxlab.indicators.library import atr, ema

HERE = Path(__file__).parent
BARS = HERE / "data" / "EURUSD_H1_2024.parquet"  # real IC Markets bars, snapshot a961238f
EXPECTED = HERE / "expected" / "ema_cross_EURUSD_2024.json"
# Mean EURUSD spread by UTC hour in points, Raw Spread demo, measured 2026-11-30 (20 days).
SPREAD_POINTS = (0.6,) * 21 + (2.1, 49.7, 1.5)
DIGITS = 6
# The 30% halt would end the run in March; keep trading so the whole year is covered.
NO_HALT = BacktestConfig(max_drawdown=1.0)


def ema_cross_signals(bars: pd.DataFrame) -> pd.DataFrame:
    """EMA 21/89 cross, SL 1.5 x ATR(14), TP 2 x SL, exit on the opposite cross."""
    close = bars["close"].to_numpy(dtype=np.float64)
    fast, slow = ema(close, 21), ema(close, 89)
    above = fast > slow
    cross = np.zeros(len(bars), dtype=np.int8)
    cross[1:] = np.where(above[1:] & ~above[:-1], 1, np.where(~above[1:] & above[:-1], -1, 0))
    cross[:89] = 0  # wait for the slow EMA to settle
    true_range = atr(
        bars["high"].to_numpy(dtype=np.float64),
        bars["low"].to_numpy(dtype=np.float64),
        close,
        14,
    )
    sl = np.where(cross != 0, 1.5 * true_range, np.nan)
    return pd.DataFrame(
        {"direction": cross, "sl_distance": sl, "tp_distance": 2 * sl, "exit": cross != 0}
    )


def _clean(value: object) -> object:
    if isinstance(value, float):
        return None if math.isnan(value) else round(value, DIGITS)
    if isinstance(value, pd.Timedelta):
        return str(value)
    return value


def golden_result() -> dict[str, object]:
    bars = pd.read_parquet(BARS)
    costs = CostModel.for_symbol(EURUSD, SPREAD_POINTS)
    result = run_backtest(bars, ema_cross_signals(bars), EURUSD, costs, NO_HALT)
    metrics = {key: _clean(value) for key, value in compute_metrics(result).as_dict().items()}
    table = result.trades[
        ["entry_time", "exit_time", "direction", "lots", "exit_reason", "net_pnl"]
    ].round({"lots": 2, "net_pnl": DIGITS})
    for column in ("entry_time", "exit_time"):
        table[column] = pd.to_datetime(table[column], utc=True).dt.strftime("%Y-%m-%dT%H:%MZ")
    trades = table.to_dict("records")
    skipped = result.skipped["reason"].value_counts().sort_index().to_dict()
    return {"metrics": metrics, "skipped": skipped, "trades": trades}


def test_golden_backtest() -> None:
    actual = json.loads(json.dumps(golden_result(), default=str))
    if os.environ.get("FXLAB_UPDATE_GOLDEN") == "1":
        EXPECTED.parent.mkdir(exist_ok=True)
        EXPECTED.write_text(json.dumps(actual, indent=1) + "\n", encoding="utf-8")
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    assert actual["metrics"] == expected["metrics"]
    assert actual["skipped"] == expected["skipped"]
    assert actual["trades"] == expected["trades"]


def test_ten_years_of_h1_runs_in_under_a_second() -> None:
    """FR-36: one strategy, one pair, about 62,000 H1 bars."""
    one_year = pd.read_parquet(BARS)
    step = pd.Timedelta(weeks=53)  # whole weeks keep weekday alignment, no overlap
    bars = pd.concat(
        [one_year.assign(time_utc=one_year["time_utc"] - step * k) for k in range(9, -1, -1)],
        ignore_index=True,
    )
    signals = ema_cross_signals(bars)
    costs = CostModel.for_symbol(EURUSD, SPREAD_POINTS)
    started = time.perf_counter()
    result = run_backtest(bars, signals, EURUSD, costs, NO_HALT)
    elapsed = time.perf_counter() - started
    assert len(bars) > 60_000
    assert result.halted_at is None
    assert elapsed < 1.0, f"{len(bars)} bars took {elapsed:.2f} s"
