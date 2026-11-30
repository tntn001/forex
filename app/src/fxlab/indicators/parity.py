"""Compare Python indicators with values exported from MT5's built-in indicators (FR-25, M2).

The MQL5 script tools/mql5/Scripts/FxLab/FxLabExportIndicators.mq5 writes one CSV per
symbol with exactly the columns in ``EXPORT_COLUMNS``. Python recomputes every column on the
full stored bar history, so recursive indicators are as warmed up as MT5's, then compares
the bars both sides have.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from fxlab.indicators import library as ind
from fxlab.marketdata.bars import TIME

TOLERANCE = 1e-6  # FR-25 [ĐỀ XUẤT]
PRICE_COLUMNS = ("open", "high", "low", "close")

Calculator = Callable[[pd.DataFrame], dict[str, np.ndarray]]


def _f(frame: pd.DataFrame, column: str) -> ind.FloatArray:
    values: ind.FloatArray = frame[column].to_numpy(dtype=np.float64)
    return values


def _python_indicators(bars: pd.DataFrame) -> dict[str, ind.FloatArray]:
    high, low, close = _f(bars, "high"), _f(bars, "low"), _f(bars, "close")
    adx, pdi, mdi = ind.adx(high, low, close, 14)
    upper, middle, lower = ind.bands(close, 20, 2.0)
    return {
        "sma_20": ind.sma(close, 20),
        "ema_21": ind.ema(close, 21),
        "ema_89": ind.ema(close, 89),
        "smma_20": ind.smma(close, 20),
        "lwma_20": ind.lwma(close, 20),
        "rsi_14": ind.rsi(close, 14),
        "atr_14": ind.atr(high, low, close, 14),
        "adx_14": adx,
        "pdi_14": pdi,
        "mdi_14": mdi,
        "bb_upper_20_2": upper,
        "bb_mid_20_2": middle,
        "bb_lower_20_2": lower,
    }


INDICATOR_COLUMNS = (
    "sma_20",
    "ema_21",
    "ema_89",
    "smma_20",
    "lwma_20",
    "rsi_14",
    "atr_14",
    "adx_14",
    "pdi_14",
    "mdi_14",
    "bb_upper_20_2",
    "bb_mid_20_2",
    "bb_lower_20_2",
)
EXPORT_COLUMNS = (TIME, *PRICE_COLUMNS, *INDICATOR_COLUMNS)


@dataclass(frozen=True, slots=True)
class ColumnResult:
    column: str
    compared: int
    max_abs_diff: float
    worst_at: pd.Timestamp | None

    @property
    def passed(self) -> bool:
        return self.compared > 0 and self.max_abs_diff <= TOLERANCE


@dataclass(frozen=True, slots=True)
class ParityReport:
    symbol: str
    exported_bars: int
    matched_bars: int  # exported bars found in the stored history with identical prices
    price_mismatches: int
    columns: list[ColumnResult]

    @property
    def passed(self) -> bool:
        return (
            self.matched_bars == self.exported_bars
            and self.price_mismatches == 0
            and all(c.passed for c in self.columns)
        )


def compare(symbol: str, bars: pd.DataFrame, exported: pd.DataFrame) -> ParityReport:
    """``bars``: stored history (bar schema). ``exported``: MT5 export (EXPORT_COLUMNS)."""
    if tuple(exported.columns) != EXPORT_COLUMNS:
        raise ValueError(f"unexpected export columns {tuple(exported.columns)}")
    python = pd.DataFrame({TIME: bars[TIME], **_python_indicators(bars)})
    python = python.join(bars[list(PRICE_COLUMNS)])
    joined = exported.merge(python, on=TIME, how="inner", suffixes=("_mt5", "_py"))

    price_diff = np.zeros(len(joined), dtype=bool)
    for col in PRICE_COLUMNS:
        price_diff |= ~np.isclose(joined[f"{col}_mt5"], joined[f"{col}_py"], rtol=0, atol=1e-9)

    results = []
    for col in INDICATOR_COLUMNS:
        mt5_values = joined[f"{col}_mt5"].to_numpy(dtype=np.float64)
        py_values = joined[f"{col}_py"].to_numpy(dtype=np.float64)
        usable = np.isfinite(mt5_values) & np.isfinite(py_values)
        diff = np.abs(mt5_values - py_values)[usable]
        if len(diff) == 0:
            results.append(ColumnResult(col, 0, float("nan"), None))
            continue
        worst = int(np.argmax(diff))
        results.append(
            ColumnResult(
                column=col,
                compared=len(diff),
                max_abs_diff=float(diff[worst]),
                worst_at=pd.Timestamp(joined[TIME][usable].iloc[worst]),
            )
        )
    return ParityReport(
        symbol=symbol,
        exported_bars=len(exported),
        matched_bars=len(joined),
        price_mismatches=int(price_diff.sum()),
        columns=results,
    )
