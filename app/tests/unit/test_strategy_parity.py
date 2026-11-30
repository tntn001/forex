from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from fakes import EURUSD, trading_bars, utc
from fxlab.backtest.engine import BacktestConfig
from fxlab.backtest.parity import compare_trades
from fxlab.domain.server_time import utc_series_to_server
from fxlab.domain.symbols import SymbolSpec
from fxlab.infra.mt5.exports import StrategyExportReader
from fxlab.marketdata.spread import SpreadHourStats
from fxlab.rules.trend import TrendParams
from fxlab.services.strategy_parity import (
    RUN_TAG,
    StrategyParityError,
    StrategyParityService,
    StrategyTestJob,
    ea_inputs,
)

EA_SOURCE = Path(__file__).parents[3] / "ea" / "Experts" / "FxLab" / "FxLabSpikeEA.mq5"
T = [pd.Timestamp(utc(2024, 1, 2, h)) for h in range(10)]


def trades(rows: list[tuple[int, int, int, float]]) -> pd.DataFrame:
    """(entry hour, direction, exit hour, net pnl)"""
    return pd.DataFrame(
        [(T[e], d, T[x], p) for e, d, x, p in rows],
        columns=["entry_time", "direction", "exit_time", "net_pnl"],
    )


# ---------------------------------------------------------------------- comparison


def test_identical_trades_pass() -> None:
    same = trades([(1, 1, 3, 2.0), (4, -1, 6, -1.0)])
    report = compare_trades("EURUSD", same, same)
    assert (report.entry_match, report.exit_match, report.pnl_diff) == (1.0, 1.0, 0.0)
    assert report.passed
    assert report.mismatches.empty


def test_different_exit_and_missing_trade_fail() -> None:
    python = trades([(1, 1, 3, 2.0), (4, -1, 6, -1.0), (7, 1, 8, 1.0)])
    ea = trades([(1, 1, 2, 1.0), (4, -1, 6, -1.0)])
    report = compare_trades("EURUSD", python, ea)
    assert (report.matched_entries, report.matched_exits) == (2, 1)
    assert report.entry_match == pytest.approx(2 / 3)
    assert report.exit_match == pytest.approx(1 / 3)
    assert report.pnl_diff == pytest.approx(2.0 / 2.0)
    assert not report.passed
    assert list(report.mismatches["entry_time"]) == [T[1], T[7]]
    assert pd.isna(report.mismatches["exit_time_ea"].iloc[1])


def test_pnl_difference_edge_cases() -> None:
    flat = trades([(1, 1, 3, 0.0)])
    assert compare_trades("X", flat, flat).pnl_diff == 0.0
    assert math.isinf(compare_trades("X", flat, trades([(1, 1, 3, 1.0)])).pnl_diff)
    empty = trades([])
    report = compare_trades("X", empty, empty)
    assert (report.entry_match, report.exit_match) == (1.0, 1.0)
    assert not report.passed  # nothing was compared


# ---------------------------------------------------------------------- EA inputs


def test_ea_inputs_name_every_input_of_the_ea() -> None:
    source = EA_SOURCE.read_text(encoding="ascii")
    declared = set(re.findall(r"^input\s+\w+\s+(Inp\w+)", source, flags=re.MULTILINE))
    names = set(ea_inputs(TrendParams(), BacktestConfig(), 3.5, "t"))
    assert names == declared - {"InpMagic"}
    assert ea_inputs(TrendParams(), BacktestConfig(max_lot=None), 3.5, "t")["InpMaxLot"] == 0.0


def test_ea_refuses_to_run_outside_the_tester() -> None:
    source = EA_SOURCE.read_text(encoding="ascii")
    init = source[source.index("int OnInit()") : source.index("void OnDeinit")]
    assert "MQLInfoInteger(MQL_TESTER)" in init
    assert "INIT_FAILED" in init


# ---------------------------------------------------------------------- export reader


def test_export_reader_converts_server_times(tmp_path: Path) -> None:
    reader = StrategyExportReader(tmp_path)
    assert reader.read_trades("EURUSD", "t") is None
    assert reader.read_skipped("EURUSD", "t") is None
    entry = int(pd.Timestamp("2024-01-02 03:00").timestamp())  # server 03:00 = 01:00 UTC
    folder = tmp_path / "fxapp" / "parity"
    folder.mkdir(parents=True)
    (folder / "ea_trades_EURUSD_t.csv").write_text(
        "position_id,direction,lots,entry_time,entry_price,exit_time,exit_price,"
        f"exit_reason,profit,commission,swap\n7,1,0.01,{entry},1.1,{entry + 3600},1.101,"
        "tp,1.00,-0.07,-0.01\n",
        encoding="ascii",
    )
    (folder / "ea_skipped_EURUSD_t.csv").write_text(
        f"signal_time,direction,reason\n{entry},-1,risk_too_high\n", encoding="ascii"
    )
    frame = reader.read_trades("EURUSD", "t")
    assert frame is not None
    assert frame["entry_time"].iloc[0] == pd.Timestamp(utc(2024, 1, 2, 1))
    assert frame["exit_time"].iloc[0] == pd.Timestamp(utc(2024, 1, 2, 2))
    assert frame["net_pnl"].iloc[0] == pytest.approx(0.92)
    skipped = reader.read_skipped("EURUSD", "t")
    assert skipped is not None
    assert skipped["signal_time"].iloc[0] == pd.Timestamp(utc(2024, 1, 2, 1))
    reader.clear("EURUSD", "t")
    assert reader.read_trades("EURUSD", "t") is None


# ---------------------------------------------------------------------- service


BARS = trading_bars(utc(2024, 1, 1, 22), utc(2024, 4, 1), seed=11)
PARAMS = TrendParams(fast=5, slow=20, adx_min=0.0, sl_atr=1.0, tp_atr=2.0)


class FakeBars:
    def read(self, symbol: str) -> pd.DataFrame:
        return BARS if symbol == "EURUSD" else BARS.iloc[:0]


@dataclass
class FakeRepository:
    spec: SymbolSpec | None = EURUSD
    hours: int = 24

    def latest_symbol_spec(self, symbol: str) -> SymbolSpec | None:
        return self.spec

    def latest_spread_profile(self, symbol: str) -> list[SpreadHourStats]:
        return [SpreadHourStats(h, 1, 1.0, 1.0, 1.0, 1.0, 1) for h in range(self.hours)]


@dataclass
class FakeExports:
    trades: pd.DataFrame | None = None
    cleared: list[str] = field(default_factory=list)
    quotes: pd.DataFrame | None = None

    def path(self, kind: str, symbol: str, tag: str) -> str:
        return f"{kind}-{symbol}-{tag}"

    def clear(self, symbol: str, tag: str) -> None:
        self.cleared.append(symbol)

    def read_trades(self, symbol: str, tag: str) -> pd.DataFrame | None:
        return self.trades

    def read_skipped(self, symbol: str, tag: str) -> pd.DataFrame | None:
        return pd.DataFrame({"reason": ["risk_too_high"]})

    def read_quotes(self, symbol: str, tag: str) -> pd.DataFrame | None:
        return self.quotes


class EchoTester:
    """Plays the EA: returns the Python trades as if the tester had produced them."""

    def __init__(self, exports: FakeExports, result: pd.DataFrame) -> None:
        self.exports, self.result, self.jobs = exports, result, list[StrategyTestJob]()

    def run(self, job: StrategyTestJob) -> None:
        self.jobs.append(job)
        self.exports.trades = self.result


def service(
    exports: FakeExports, tester: EchoTester | None = None, repository: FakeRepository | None = None
) -> StrategyParityService:
    return StrategyParityService(
        bars=FakeBars(),
        repository=repository or FakeRepository(),
        exports=exports,
        tester=tester,
    )


def python_trades() -> pd.DataFrame:
    exports = FakeExports(trades=trades([]))
    result = service(exports).run(
        "EURUSD", date(2024, 2, 1), date(2024, 3, 25), launch=False, params=PARAMS
    )
    assert result.report.python_trades > 3
    return result.report.mismatches.rename(
        columns={"exit_time_py": "exit_time", "net_pnl_py": "net_pnl"}
    )[["entry_time", "direction", "exit_time", "net_pnl"]]


def test_service_launches_the_tester_and_matches_itself() -> None:
    exports = FakeExports()
    tester = EchoTester(exports, python_trades())
    result = service(exports, tester).run(
        "EURUSD", date(2024, 2, 1), date(2024, 3, 25), launch=True, params=PARAMS
    )
    assert result.report.passed
    assert exports.cleared == ["EURUSD"]
    job = tester.jobs[0]
    assert (job.symbol, job.from_date, job.to_date, job.deposit) == (
        "EURUSD",
        date(2024, 2, 1),
        date(2024, 3, 25),
        100.0,
    )
    assert job.inputs["InpFast"] == 5
    assert job.inputs["InpRunTag"] == RUN_TAG
    assert result.ea_skipped == {"risk_too_high": 1}


def test_python_trades_start_on_the_first_server_day() -> None:
    first = python_trades()["entry_time"].min()
    server = utc_series_to_server(pd.Series([first]))
    assert server.iloc[0] >= pd.Timestamp("2024-02-01")


def test_service_errors() -> None:
    days = (date(2024, 2, 1), date(2024, 3, 1))
    with pytest.raises(StrategyParityError, match="before end"):
        service(FakeExports()).run("EURUSD", days[1], days[0], launch=False)
    with pytest.raises(StrategyParityError, match="symbol terms"):
        service(FakeExports(), repository=FakeRepository(spec=None)).run(
            "EURUSD", *days, launch=False
        )
    with pytest.raises(StrategyParityError, match="spread profile"):
        service(FakeExports(), repository=FakeRepository(hours=3)).run(
            "EURUSD", *days, launch=False
        )
    with pytest.raises(StrategyParityError, match="no MT5 terminal"):
        service(FakeExports()).run("EURUSD", *days, launch=True)
    with pytest.raises(StrategyParityError, match="no EA trades"):
        service(FakeExports()).run("EURUSD", *days, launch=False)
    with pytest.raises(StrategyParityError, match="no stored bars"):
        service(FakeExports(trades=trades([]))).run("GBPUSD", *days, launch=False)


def test_ea_fill_times_are_compared_by_bar() -> None:
    python = trades([(1, 1, 3, 2.0)])
    ea = python.assign(
        entry_time=python["entry_time"] + pd.Timedelta(minutes=1),
        exit_time=python["exit_time"] + pd.Timedelta(minutes=37),
    )
    assert compare_trades("EURUSD", python, ea).passed


def test_tester_quotes_replace_the_spread_profile() -> None:
    # A 300-point Ask on every bar of the test period: no short can keep its stop.
    period = BARS[BARS["time_utc"] >= pd.Timestamp(utc(2024, 2, 1))]
    wide = pd.DataFrame(
        {
            "time_utc": period["time_utc"],
            "spread_points": 300.0,
            "ask_high": period["high"] + 0.003,
            "ask_low": period["low"] + 0.003,
        }
    )
    exports = FakeExports(trades=trades([]), quotes=wide)
    result = service(exports).run(
        "EURUSD", date(2024, 2, 1), date(2024, 3, 25), launch=False, params=PARAMS
    )
    assert result.python_skipped.get("invalid_stops", 0) > 0
