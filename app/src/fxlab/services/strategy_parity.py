"""Strategy parity spike (milestone M4, gate G-4): the same strategy in Python and in the EA.

Runs FxLabSpikeEA in the MT5 Strategy Tester (optional: the export of an earlier run can be
reused), runs the Python backtest on the stored bars over the same server-time dates, and
compares the trades.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Protocol

import pandas as pd

from fxlab.backtest.costs import DEFAULT_COMMISSION_PER_LOT_SIDE, HOURS, CostModel
from fxlab.backtest.engine import BacktestConfig, run_backtest
from fxlab.backtest.parity import StrategyParityReport, compare_trades
from fxlab.domain.server_time import server_to_utc
from fxlab.domain.symbols import SymbolSpec
from fxlab.marketdata.bars import TIME
from fxlab.marketdata.spread import SpreadHourStats
from fxlab.rules.trend import TrendParams, trend_signals

EXPERT = r"FxLab\FxLabSpikeEA.ex5"
RUN_TAG = "parity"


class StrategyParityError(Exception):
    """The strategy parity check cannot run."""


@dataclass(frozen=True, slots=True)
class StrategyTestJob:
    name: str  # file stem for the generated tester .ini and .set
    expert: str  # path under MQL5/Experts
    symbol: str
    from_date: date  # server dates, as in the tester dialog
    to_date: date
    inputs: Mapping[str, float | int | str]
    deposit: float
    currency: str = "USD"
    leverage: int = 100


class BarReader(Protocol):
    def read(self, symbol: str) -> pd.DataFrame: ...


class MarketTerms(Protocol):
    def latest_symbol_spec(self, symbol: str) -> SymbolSpec | None: ...

    def latest_spread_profile(self, symbol: str) -> list[SpreadHourStats]: ...


class StrategyTesterPort(Protocol):
    def run(self, job: StrategyTestJob) -> None: ...


class StrategyExportSource(Protocol):
    def path(self, kind: str, symbol: str, tag: str) -> object: ...

    def clear(self, symbol: str, tag: str) -> None: ...

    def read_trades(self, symbol: str, tag: str) -> pd.DataFrame | None: ...

    def read_skipped(self, symbol: str, tag: str) -> pd.DataFrame | None: ...

    def read_quotes(self, symbol: str, tag: str) -> pd.DataFrame | None: ...


@dataclass(frozen=True, slots=True)
class StrategyParityResult:
    report: StrategyParityReport
    python_skipped: dict[str, int] = field(default_factory=dict)
    ea_skipped: dict[str, int] = field(default_factory=dict)


def ea_inputs(
    params: TrendParams, config: BacktestConfig, commission: float, tag: str
) -> dict[str, float | int | str]:
    """FxLabSpikeEA inputs for the given strategy and limits (names as in the .mq5)."""
    values: dict[str, float | int | str] = {
        "InpFast": params.fast,
        "InpSlow": params.slow,
        "InpAdxPeriod": params.adx_period,
        "InpAdxMin": params.adx_min,
        "InpAtrPeriod": params.atr_period,
        "InpSlAtr": params.sl_atr,
        "InpTpAtr": params.tp_atr,
        "InpRiskFraction": config.risk_fraction,
        "InpDailyLossLimit": config.daily_loss_limit,
        "InpMaxDrawdown": config.max_drawdown,
        "InpMaxLot": config.max_lot or 0.0,
        "InpFridayBlockHrs": config.friday_block_hours,
        "InpCommissionSide": commission,
        "InpRunTag": tag,
    }
    return values


def _reasons(frame: pd.DataFrame | None, column: str = "reason") -> dict[str, int]:
    if frame is None or frame.empty:
        return {}
    return {str(k): int(v) for k, v in frame[column].value_counts().sort_index().items()}


def _tester_view(
    bars: pd.DataFrame, costs: CostModel, spec: SymbolSpec, tester: pd.DataFrame | None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Bars and quotes for the Python run, as the Strategy Tester could trade them.

    In the test period the tester's prices replace the bar's open, high and low (ticks in a
    closed session, such as the first minutes of the week, trigger no stop and fill no
    order) and its Ask replaces the spread profile. Elsewhere (the warm-up history, where no
    trade is opened) the stored bars and the hourly spread profile are used.
    """
    spread = pd.Series(
        [costs.spread_points_by_hour[h] for h in bars[TIME].dt.hour], dtype="float64"
    )
    view = bars.assign(
        spread_points=spread,
        ask_high=bars["high"] + spread * spec.point,
        ask_low=bars["low"] + spread * spec.point,
    )
    if tester is not None:
        view = view.set_index(TIME)
        view.update(tester.set_index(TIME))
        view = view.reset_index()
    return view[list(bars.columns)], view[["spread_points", "ask_high", "ask_low"]]


class StrategyParityService:
    def __init__(  # noqa: PLR0913 - explicit dependencies of one use case
        self,
        bars: BarReader,
        repository: MarketTerms,
        exports: StrategyExportSource,
        tester: StrategyTesterPort | None,
        *,
        config: BacktestConfig | None = None,
        commission_per_lot_side: float = DEFAULT_COMMISSION_PER_LOT_SIDE,
    ) -> None:
        self._bars = bars
        self._repository = repository
        self._exports = exports
        self._tester = tester
        self._config = config or BacktestConfig()
        self._commission = commission_per_lot_side

    def _costs(self, symbol: str) -> tuple[SymbolSpec, CostModel]:
        spec = self._repository.latest_symbol_spec(symbol)
        if spec is None:
            raise StrategyParityError(f"no symbol terms for {symbol}; run `fxlab data update`")
        profile = self._repository.latest_spread_profile(symbol)
        if len(profile) != HOURS:
            raise StrategyParityError(
                f"no complete spread profile for {symbol}; run `fxlab data spread`"
            )
        # The tester fills at the quoted price, so the Python side uses no slippage either.
        return spec, CostModel.for_symbol(
            spec,
            tuple(h.mean_points for h in profile),
            commission_per_lot_side=self._commission,
            slippage_points=0.0,
        )

    def run(
        self,
        symbol: str,
        start: date,
        end: date,
        *,
        launch: bool,
        params: TrendParams | None = None,
    ) -> StrategyParityResult:
        """Compare over server dates [start, end); ``launch`` runs the tester first."""
        if start >= end:
            raise StrategyParityError("start must be before end")
        params = params or TrendParams()
        spec, costs = self._costs(symbol)
        if launch:
            if self._tester is None:
                raise StrategyParityError("no MT5 terminal is configured for the tester")
            self._exports.clear(symbol, RUN_TAG)
            inputs = ea_inputs(params, self._config, self._commission, RUN_TAG)
            self._tester.run(
                StrategyTestJob(
                    name=f"fxlab_{RUN_TAG}_{symbol}",
                    expert=EXPERT,
                    symbol=symbol,
                    from_date=start,
                    to_date=end,
                    inputs=inputs,
                    deposit=self._config.initial_capital,
                )
            )
        ea_trades = self._exports.read_trades(symbol, RUN_TAG)
        if ea_trades is None:
            raise StrategyParityError(
                f"no EA trades at {self._exports.path('trades', symbol, RUN_TAG)}; "
                "the Strategy Tester run did not finish"
            )
        start_utc = server_to_utc(datetime.combine(start, time()))
        end_utc = server_to_utc(datetime.combine(end, time()))
        bars = self._bars.read(symbol)
        bars = bars[bars[TIME] < pd.Timestamp(end_utc)].reset_index(drop=True)
        if bars.empty or bars[TIME].iloc[-1] < pd.Timestamp(start_utc):
            raise StrategyParityError(f"no stored bars for {symbol} in the test period")
        signals = trend_signals(bars, params, start=start_utc)
        traded, quotes = _tester_view(bars, costs, spec, self._exports.read_quotes(symbol, RUN_TAG))
        result = run_backtest(traded, signals, spec, costs, self._config, quotes=quotes)
        ea_trades = ea_trades[ea_trades["entry_time"] < pd.Timestamp(end_utc)]
        return StrategyParityResult(
            report=compare_trades(symbol, result.trades, ea_trades),
            python_skipped=_reasons(result.skipped),
            ea_skipped=_reasons(self._exports.read_skipped(symbol, RUN_TAG)),
        )
