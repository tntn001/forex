from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from fakes import bump, mt5_like_export, trading_bars, utc, write_csv
from fxlab.indicators.parity import INDICATOR_COLUMNS, compare
from fxlab.infra.mt5.exports import IndicatorExportReader
from fxlab.infra.storage.parquet import ParquetBarStore
from fxlab.marketdata.bars import TIME
from fxlab.services.indicator_parity import IndicatorParityService, ParityError

BARS = trading_bars(utc(2026, 8, 2, 21), utc(2026, 11, 29, 22))


def test_identical_values_pass() -> None:
    report = compare("EURUSD", BARS, mt5_like_export(BARS))
    assert report.passed
    assert report.matched_bars == report.exported_bars == 800
    assert {c.column for c in report.columns} == set(INDICATOR_COLUMNS)
    assert all(c.max_abs_diff == 0.0 for c in report.columns)


def test_detects_indicator_and_price_differences() -> None:
    exported = mt5_like_export(BARS)
    bump(exported, 100, "atr_14", 2e-6)
    bump(exported, 5, "close", 0.0001)
    report = compare("EURUSD", BARS, exported)
    assert not report.passed
    assert report.price_mismatches == 1
    atr = next(c for c in report.columns if c.column == "atr_14")
    assert not atr.passed
    assert atr.worst_at == exported[TIME].iloc[100]


def test_bars_missing_locally_fail() -> None:
    report = compare("EURUSD", BARS.iloc[:-10], mt5_like_export(BARS))
    assert report.matched_bars == 790
    assert not report.passed


def test_rejects_unknown_layout() -> None:
    with pytest.raises(ValueError, match="columns"):
        compare("EURUSD", BARS, mt5_like_export(BARS).drop(columns="adx_14"))


def test_csv_round_trip_through_service(tmp_path: Path) -> None:
    reader = IndicatorExportReader(tmp_path / "Common" / "Files")
    write_csv(mt5_like_export(BARS), reader.path("EURUSD"))
    store = ParquetBarStore(tmp_path / "market")
    store.upsert("EURUSD", BARS)
    service = IndicatorParityService(store, reader, ["EURUSD"])
    [report] = service.run()
    assert report.passed  # 10 decimals in the CSV stay far inside the 1e-6 tolerance
    assert max(c.max_abs_diff for c in report.columns) < 1e-9


def test_service_errors(tmp_path: Path) -> None:
    reader = IndicatorExportReader(tmp_path)
    service = IndicatorParityService(ParquetBarStore(tmp_path), reader, ["EURUSD"])
    with pytest.raises(ParityError, match="FxLabExportIndicators"):
        service.run()
    write_csv(mt5_like_export(BARS), reader.path("EURUSD"))
    with pytest.raises(ParityError, match="no stored bars"):
        service.run(["EURUSD"])


def test_empty_columns_are_reported(tmp_path: Path) -> None:
    exported = mt5_like_export(BARS)
    exported["rsi_14"] = np.nan
    report = compare("EURUSD", BARS, exported)
    rsi = next(c for c in report.columns if c.column == "rsi_14")
    assert rsi.compared == 0
    assert not rsi.passed
