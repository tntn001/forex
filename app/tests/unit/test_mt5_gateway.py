"""Mt5Gateway against a stand-in for the MetaTrader5 module (no terminal needed)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from fakes import utc
from fxlab.config import Mt5Settings
from fxlab.infra.mt5 import gateway as gateway_module
from fxlab.infra.mt5.gateway import Mt5Error, Mt5Gateway
from fxlab.marketdata.bars import BAR_COLUMNS, TIME

SRC = Path(gateway_module.__file__).resolve().parents[2]

RATE_DTYPE = [
    ("time", "<i8"),
    ("open", "<f8"),
    ("high", "<f8"),
    ("low", "<f8"),
    ("close", "<f8"),
    ("tick_volume", "<u8"),
    ("spread", "<i4"),
    ("real_volume", "<u8"),
]
TICK_DTYPE = [("time", "<i8"), ("bid", "<f8"), ("ask", "<f8"), ("time_msc", "<i8")]


def server_epoch(server_wall_clock: datetime) -> int:
    return int(server_wall_clock.replace(tzinfo=UTC).timestamp())


class FakeMt5:
    TIMEFRAME_H1 = 16385
    COPY_TICKS_INFO = 2

    def __init__(self) -> None:
        self.initialize_results: list[bool] = [True]
        self.initialize_calls: list[dict[str, Any]] = []
        self.terminal_alive = True
        self.rates: Any = np.array([], dtype=RATE_DTYPE)
        self.rate_requests: list[tuple[Any, ...]] = []
        self.fail_next: list[str] = []

    def initialize(self, **kwargs: Any) -> bool:
        self.initialize_calls.append(kwargs)
        return self.initialize_results.pop(0) if self.initialize_results else True

    def shutdown(self) -> None:
        pass

    def last_error(self) -> tuple[int, str]:
        return (-10004, "No IPC connection")

    def terminal_info(self) -> Any:
        if not self.terminal_alive:
            return None
        return SimpleNamespace(build=6361, trade_allowed=False)

    def account_info(self) -> Any:
        return SimpleNamespace(
            company="Raw Trading Ltd",
            server="ICMarketsSC-Demo",
            currency="USD",
            leverage=100,
            balance=200.0,
            margin_mode=2,
        )

    def symbol_info_tick(self, symbol: str) -> Any:
        now_server = datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=2)
        return SimpleNamespace(time=server_epoch(now_server) - 5)

    def symbol_info(self, symbol: str) -> Any:
        if symbol == "NOPE":
            return None
        return SimpleNamespace(
            name=symbol,
            digits=5,
            point=0.00001,
            trade_contract_size=100000.0,
            trade_tick_value=1.0,
            trade_tick_size=0.00001,
            volume_min=0.01,
            volume_max=200.0,
            volume_step=0.01,
            trade_stops_level=0,
            trade_freeze_level=0,
            swap_long=-7.9,
            swap_short=1.2,
            swap_mode=1,
            swap_rollover3days=3,
            currency_base="EUR",
            currency_profit="USD",
            currency_margin="EUR",
        )

    def copy_rates_range(self, *args: Any) -> Any:
        self.rate_requests.append(args)
        if "copy_rates_range" in self.fail_next:
            self.fail_next.remove("copy_rates_range")
            self.terminal_alive = False
            return None
        self.terminal_alive = True
        return self.rates

    def copy_ticks_range(self, *args: Any) -> Any:
        base = server_epoch(datetime(2026, 11, 30, 12))  # server 12:00 = 10:00 UTC
        return np.array(
            [(base, 1.1, 1.10001, base * 1000), (base + 1, 1.1, 1.10002, base * 1000 + 1500)],
            dtype=TICK_DTYPE,
        )


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeMt5:
    fake = FakeMt5()
    monkeypatch.setattr(gateway_module, "mt5", fake)
    return fake


def make_gateway(sleeps: list[float] | None = None, attempts: int = 3) -> Mt5Gateway:
    record = sleeps if sleeps is not None else []
    return Mt5Gateway(
        Mt5Settings(max_connect_attempts=attempts, terminal_path=Path("C:/mt5/terminal64.exe")),
        sleep=record.append,
    )


def test_connects_lazily_with_backoff(fake: FakeMt5) -> None:
    fake.initialize_results = [False, False, True]
    sleeps: list[float] = []
    gateway = make_gateway(sleeps)
    assert fake.initialize_calls == []
    assert gateway.symbol_spec("EURUSD").pip_size == pytest.approx(0.0001)
    assert sleeps == [1.0, 2.0]
    assert fake.initialize_calls[0]["path"].endswith("terminal64.exe")
    assert "password" not in fake.initialize_calls[0]
    gateway.close()


def test_gives_up_after_max_attempts(fake: FakeMt5) -> None:
    fake.initialize_results = [False] * 5
    sleeps: list[float] = []
    with pytest.raises(Mt5Error, match="after 3 attempts"):
        make_gateway(sleeps).symbol_spec("EURUSD")
    assert sleeps == [1.0, 2.0]


def test_reconnects_once_when_link_drops(fake: FakeMt5) -> None:
    gateway = make_gateway()
    gateway.symbol_spec("EURUSD")
    fake.fail_next = ["copy_rates_range"]
    bars = gateway.h1_bars("EURUSD", utc(2026, 11, 30), utc(2026, 12, 1))
    assert bars.empty
    assert len(fake.initialize_calls) == 2


def test_request_error_without_link_loss(fake: FakeMt5) -> None:
    with pytest.raises(Mt5Error, match="symbol_info"):
        make_gateway().symbol_spec("NOPE")


def test_h1_bars_converted_from_server_time(fake: FakeMt5) -> None:
    times = [datetime(2026, 11, 30, h) for h in (9, 10, 10, 11)]  # duplicate 10:00
    fake.rates = np.array(
        [(server_epoch(t), 1.1, 1.2, 1.0, 1.15, 10, 0, 0) for t in times], dtype=RATE_DTYPE
    )
    bars = make_gateway().h1_bars("EURUSD", utc(2026, 11, 30, 7), utc(2026, 11, 30, 9))
    assert tuple(bars.columns) == BAR_COLUMNS
    # Server 09:00 and 10:00 (UTC+2) are 07:00 and 08:00 UTC; 11:00 server is outside.
    assert list(bars[TIME]) == [utc(2026, 11, 30, 7), utc(2026, 11, 30, 8)]
    request = fake.rate_requests[0]
    assert request[2] == datetime(2026, 11, 30, 9, tzinfo=UTC)  # server wall clock as UTC


def test_ticks_and_status(fake: FakeMt5) -> None:
    gateway = make_gateway()
    ticks = gateway.ticks("EURUSD", utc(2026, 11, 30, 10), utc(2026, 11, 30, 11))
    assert list(ticks[TIME]) == [utc(2026, 11, 30, 10), utc(2026, 11, 30, 10, 0, 1, 500_000)]
    status = gateway.status("EURUSD")
    assert status.margin_mode == "hedging"
    assert status.measured_server_offset == timedelta(hours=2)
    assert not status.algo_trading_enabled


def test_source_never_calls_trading_functions() -> None:
    """Safety rule: the app only reads from MT5 in the MVP (section 4.2)."""
    call = re.compile(r"""order_(send|check)\s*\(|["']order_(send|check)["']""")
    offenders = [
        str(path.relative_to(SRC))
        for path in SRC.rglob("*.py")
        if call.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []
