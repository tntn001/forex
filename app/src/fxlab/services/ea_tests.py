"""EA test scenarios (M7, section 6.3): FxTemplateEA in the Strategy Tester, one run each.

Each scenario prepares the EA's tester files (strategy file, blackout list, kill switch,
saved state), runs the tester with its inputs and checks the EA's journal. The EA works in
``fxapp/tester`` there, so a test never touches the files of a running EA.

Not covered by a tester run, and why:
- RK-07 (slippage bound): the tester fills market orders at the requested price.
- Restart and duplicate orders: a tester run cannot restart the EA. The saved state is
  covered by the two ``state_*`` scenarios.
- A gap through the stop-loss: the tester fills such stops at the SL price (limitation L-1).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Protocol

import pandas as pd

from fxlab.export.package import (
    TEMPLATE_EXPERT,
    EaLimits,
    Mode,
    checksum,
    render_config,
    template_inputs,
)
from fxlab.registry.lifecycle import State
from fxlab.registry.versions import EA_MIN_VERSION, StrategyVersion, config_hash
from fxlab.services.strategy_parity import StrategyTesterPort, StrategyTestJob

PARAMS = {"fast": 21.0, "slow": 89.0, "adx_min": 20.0, "sl_atr": 1.5, "tp_atr": 3.0}
DEPOSIT = 100.0
FRIDAY = 4  # pandas day_of_week
# Three months with trades for the default rules; each run takes seconds.
DEFAULT_FROM, DEFAULT_TO = date(2024, 1, 1), date(2024, 4, 1)
JOURNAL_COLUMNS = (
    "time", "event", "direction", "ticket", "price", "volume", "sl", "tp", "reason", "detail"
)  # fmt: skip

Check = Callable[["Journal"], list[str]]


class EaTestError(Exception):
    """The EA test scenarios cannot run."""


class Journal:
    """The EA journal of one run; ``server`` holds the EA's server-clock times."""

    def __init__(self, frame: pd.DataFrame) -> None:
        self.frame = frame.reset_index(drop=True)
        self.server = pd.to_datetime(self.frame["time"].astype("int64"), unit="s")

    def events(self, event: str, reason: str | None = None) -> pd.DataFrame:
        rows = self.frame["event"] == event
        if reason is not None:
            rows &= self.frame["reason"].astype(str).str.startswith(reason)
        return self.frame[rows]

    def count(self, event: str, reason: str | None = None) -> int:
        return len(self.events(event, reason))


@dataclass(frozen=True, slots=True)
class Scenario:
    name: str
    covers: str  # requirement ids, e.g. "RK-01"
    description: str
    check: Check
    limits: EaLimits = field(default_factory=EaLimits)
    config: Callable[[str, str], str | None] | None = None  # (base text, symbol) -> file
    blackout: str | None = None
    kill_switch: bool = False
    state: str | None = None
    clear_halt: bool = False
    deposit: float = DEPOSIT


@dataclass(frozen=True, slots=True)
class ScenarioResult:
    scenario: Scenario
    failures: list[str]
    events: dict[str, int]

    @property
    def passed(self) -> bool:
        return not self.failures


class EaTestFiles(Protocol):
    def prepare(self, stem: str) -> None:
        """Remove the files of scenario ``stem`` and the shared blackout and kill switch."""
        ...

    def clear_shared(self) -> None:
        """Remove the shared blackout list and kill switch; journals stay for inspection."""
        ...

    def write_config(self, name: str, text: str) -> None: ...

    def write_blackout(self, text: str) -> None: ...

    def set_kill_switch(self) -> None: ...

    def write_state(self, stem: str, text: str) -> None: ...

    def read_journal(self, stem: str) -> pd.DataFrame | None: ...


# ---------------------------------------------------------------------- configurations


def _version(symbol: str) -> StrategyVersion:
    return StrategyVersion(
        id=0,
        family="trend",
        symbol=symbol,
        semver="1.0.0",
        params=dict(PARAMS),
        config_hash=config_hash("trend", symbol, PARAMS),
        snapshot_id=0,
        study_id=0,
        code_version="ea-test",
        ea_min_version=EA_MIN_VERSION,
        state=State.APPROVED,  # lets every mode render; nothing is registered
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def _config(
    symbol: str,
    *,
    mode: Mode = Mode.TESTER,
    account: int | None = None,
    expires: datetime = datetime(2099, 1, 1, tzinfo=UTC),
) -> str:
    return render_config(_version(symbol), mode=mode, account_login=account, expires_utc=expires)


def _resign(text: str, edit: Callable[[list[str]], list[str]]) -> str:
    """Edit the lines above the checksum and sign the file again."""
    lines = edit(text.splitlines()[:-1])
    return "".join(f"{line}\n" for line in [*lines, f"checksum_sha256={checksum(lines)}"])


def _replace(old: str, new: str) -> Callable[[str, str], str]:
    return lambda text, _symbol: _resign(text, lambda ls: [new if ln == old else ln for ln in ls])


def _other_symbol(text: str, symbol: str) -> str:
    other = "GBPUSD" if symbol != "GBPUSD" else "EURUSD"
    return _resign(
        text, lambda ls: [f"symbol={other}" if ln.startswith("symbol=") else ln for ln in ls]
    )


def _tampered(text: str, _symbol: str) -> str:
    return text.replace("rule.tp.mult=3\n", "rule.tp.mult=4\n")


# ---------------------------------------------------------------------- checks


def _halted(reason: str) -> Check:
    def check(j: Journal) -> list[str]:
        failures = []
        if j.count("halted", reason) == 0:
            got = ", ".join(j.events("halted")["reason"].astype(str)) or "none"
            failures.append(f"expected halted ({reason}), got halted: {got}")
        if j.count("order_sent") or j.count("deal_in"):
            failures.append("orders were sent by a halted EA")
        return failures

    return check


def _no_orders(reason: str) -> Check:
    def check(j: Journal) -> list[str]:
        failures = []
        if j.count("rejected", reason) == 0:
            failures.append(f"no entry was rejected for {reason}")
        if j.count("order_sent") or j.count("deal_in"):
            failures.append(f"orders were sent despite {reason}")
        return failures

    return check


def _clean(j: Journal) -> list[str]:
    failures = []
    for event in ("order_failed", "close_failed", "halted", "error"):
        if j.count(event):
            failures.append(f"{j.count(event)} {event} event(s)")
    return failures


def _baseline(j: Journal) -> list[str]:
    failures = _clean(j)
    if j.count("config_ok") != 1:
        return [*failures, "configuration was not accepted"]
    detail = str(j.events("config_ok")["detail"].iloc[0])
    magic = next((p.split("=", 1)[1] for p in detail.split() if p.startswith("magic=")), "")
    if not magic.startswith("230"):
        failures.append(f"RK-11 magic {magic!r} outside the FX Lab range")
    sent = j.events("order_sent")
    if sent.empty:
        failures.append("no order was sent: the scenario period has no trade")
    if (sent["sl"] <= 0).any():
        failures.append("RK-08: an order went out without a stop-loss")
    wrong_side = ((sent["direction"] > 0) & (sent["sl"] >= sent["price"])) | (
        (sent["direction"] < 0) & (sent["sl"] <= sent["price"])
    )
    if wrong_side.any():
        failures.append("RK-08: a stop-loss is on the wrong side of the price")
    if (sent["volume"] > 0.01 + 1e-9).any():
        failures.append("RK-05: an order above 0.01 lot")
    deals = j.frame[j.frame["event"].isin(["deal_in", "deal_out"])]
    open_positions = (deals["event"] == "deal_in").astype(int) - (deals["event"] == "deal_out")
    if (open_positions.cumsum() > 1).any():
        failures.append("RK-04: more than one position open at a time")
    return failures


def _max_lot(j: Journal) -> list[str]:
    sent = j.events("order_sent")
    failures = _clean(j)
    if sent.empty:
        failures.append("no order was sent")
    elif not (sent["volume"].round(2) == 0.01).all():
        failures.append(f"RK-05: volumes {sorted(set(sent['volume']))} with a 10,000 USD account")
    return failures


def _daily_loss(j: Journal) -> list[str]:
    blocks = j.events("daily_block")
    if blocks.empty:
        return ["RK-02 never blocked the day"]
    failures = []
    days = j.server.dt.date
    for idx in blocks.index:
        later = j.frame.index > idx
        same_day = days == days[idx]
        if ((j.frame["event"] == "order_sent") & later & same_day).any():
            failures.append(f"RK-02: an order was sent on {days[idx]} after the daily block")
    return failures


def _drawdown(j: Journal) -> list[str]:
    halts = j.events("halted", "max_drawdown")
    if halts.empty:
        return ["RK-03 never halted"]
    halt = halts.index[0]
    failures = []
    warnings = j.events("dd_warning").index
    if not len(warnings) or warnings[0] > halt:
        failures.append("RK-03a: no warning before the halt")
    after = j.frame[j.frame.index > halt]
    if after["event"].isin(["order_sent", "deal_in"]).any():
        failures.append("RK-03: orders after the halt")
    if ((after["event"] == "deal_out") & (after["reason"] == "end")).any():
        failures.append("RK-03: the position stayed open until the end of the test")
    return failures


def _friday(j: Journal) -> list[str]:
    failures = []
    if j.count("rejected", "weekend_block") == 0:
        failures.append("no entry was rejected for weekend_block")
    sent = j.events("order_sent").index
    if (j.server[sent].dt.day_of_week == FRIDAY).any():
        failures.append("RK-09: an order was sent on a Friday")
    return failures


def _spread(j: Journal) -> list[str]:
    failures = []
    rejected = j.events("rejected", "spread_too_wide")
    if rejected.empty:
        failures.append("no entry was rejected for spread_too_wide")
    spreads = rejected["detail"].astype(str).str.extract(r"spread=(\d+)")[0].astype(float)
    if (spreads <= 0).any():
        failures.append("RK-06: a spread within the limit was rejected")
    return failures


def _blackout_invalid(j: Journal) -> list[str]:
    failures = _no_orders("blackout_invalid")(j)
    if j.count("error", "blackout_invalid") == 0:
        failures.append("the malformed blackout file was not reported")
    return failures


def _restored_halt(j: Journal) -> list[str]:
    failures = _halted("max_drawdown")(j)
    if j.count("state_restored") == 0:
        failures.append("the saved state was not restored")
    return failures


def _cleared_halt(j: Journal) -> list[str]:
    failures = []
    if j.count("halt_cleared") == 0:
        failures.append("the saved halt was not cleared")
    if j.count("deal_in") == 0:
        failures.append("no trade after the halt was cleared")
    return failures


_HALTED_STATE = (
    "peak_equity=100.00\nday=0\nday_start_equity=100.00\ndaily_blocked=0\nhalted=1\n"
    "halt_reason=max_drawdown\ndd_warned=1\nlast_bar=0\n"
)


def _limits(**changes: Any) -> EaLimits:
    return dataclasses.replace(EaLimits(), **changes)


def _expired(_text: str, symbol: str) -> str:
    return _config(symbol, expires=datetime(2001, 1, 1, tzinfo=UTC))


def _live(_text: str, symbol: str) -> str:
    return _config(symbol, mode=Mode.LIVE, account=1)


def _other_account(_text: str, symbol: str) -> str:
    return _config(symbol, account=1)


def _unknown_rule(text: str, _symbol: str) -> str:
    return _resign(text, lambda lines: [*lines, "rule.martingale=2"])


def scenarios() -> list[Scenario]:
    """Every EA scenario: configuration errors (6.1, 6.3) and each RK limit (6.2)."""
    halted_state = _HALTED_STATE
    return [
        Scenario("baseline", "RK-04, RK-05, RK-08, RK-11", "every order checked", _baseline),
        Scenario(
            "config_missing", "6.1", "strategy file absent", _halted("config_missing"),
            config=lambda _t, _s: None,
        ),
        Scenario(
            "checksum_mismatch", "6.1", "a rule changed after signing",
            _halted("checksum_mismatch"), config=_tampered,
        ),
        Scenario("expired", "FR-82", "expiry in the past", _halted("expired"), config=_expired),
        Scenario(
            "schema_version", "6.1", "unknown schema version", _halted("schema_version"),
            config=_replace("schema_version=1", "schema_version=2"),
        ),
        Scenario(
            "symbol_mismatch", "6.1", "file for another symbol", _halted("symbol_mismatch"),
            config=_other_symbol,
        ),
        Scenario(
            "unknown_rule", "FR-23", "a rule the library does not have",
            _halted("config_unknown_line"), config=_unknown_rule,
        ),
        Scenario(
            "no_stop_loss", "FR-23, RK-08", "SL multiple of 0", _halted("rule_invalid"),
            config=_replace("rule.sl.mult=1.5", "rule.sl.mult=0"),
        ),
        Scenario(
            "live_in_tester", "RK-12", "live file on a tester account", _halted("account_mode"),
            config=_live,
        ),
        Scenario(
            "wrong_account", "RK-12, FR-81", "file tied to another account",
            _halted("account_login"), config=_other_account,
        ),
        Scenario(
            "risk_per_trade", "RK-01", "0.1% risk: 0.01 lot is too much",
            _no_orders("risk_too_high"), limits=_limits(risk_fraction=0.001),
        ),
        Scenario(
            "daily_loss", "RK-02", "0.1% daily loss limit", _daily_loss,
            limits=_limits(daily_loss_limit=0.001),
        ),
        Scenario(
            "max_drawdown", "RK-03, RK-03a", "2% drawdown limit, 1% warning", _drawdown,
            limits=_limits(max_drawdown=0.02, drawdown_warning=0.01),
        ),
        Scenario(
            "max_lot", "RK-05", "a 10,000 USD account stays at 0.01 lot", _max_lot,
            deposit=10_000.0,
        ),
        Scenario(
            "max_spread", "RK-06", "no spread allowed", _spread,
            limits=_limits(max_spread_points=0),
        ),
        Scenario(
            "sl_too_close", "RK-08", "minimum SL of 100,000 points", _no_orders("sl_too_close"),
            limits=_limits(min_sl_points=100_000),
        ),
        Scenario(
            "friday_block", "RK-09", "no entries on Fridays", _friday,
            limits=_limits(friday_block_hours=24),
        ),
        Scenario(
            "blackout", "RK-10", "one window over the whole period", _no_orders("blackout"),
            blackout="2000.01.01 00:00,2099.01.01 00:00,test\n",
        ),
        Scenario(
            "blackout_invalid", "RK-10", "malformed blackout file", _blackout_invalid,
            blackout="not a window\n",
        ),
        Scenario(
            "kill_switch", "RK-13", "flag file present", _no_orders("kill_switch"),
            kill_switch=True,
        ),
        Scenario(
            "state_halted", "6.1 StateStore, RK-03", "a saved halt is restored", _restored_halt,
            state=halted_state,
        ),
        Scenario(
            "state_cleared", "RK-03", "a person clears the saved halt", _cleared_halt,
            state=halted_state, clear_halt=True,
        ),
    ]  # fmt: skip


# ---------------------------------------------------------------------- service


class EaTestService:
    def __init__(self, tester: StrategyTesterPort | None, files: EaTestFiles) -> None:
        self._tester = tester
        self._files = files

    def run(
        self,
        symbol: str,
        start: date,
        end: date,
        *,
        only: Sequence[str] = (),
        progress: Callable[[Scenario], None] | None = None,
    ) -> list[ScenarioResult]:
        """Run the scenarios (all, or those named in ``only``) and check their journals."""
        if self._tester is None:
            raise EaTestError("the MT5 Strategy Tester is not configured")
        if end <= start:
            raise EaTestError("the test period is empty")
        chosen = [s for s in scenarios() if not only or s.name in only]
        unknown = set(only) - {s.name for s in chosen}
        if unknown:
            raise EaTestError(f"unknown scenario(s): {', '.join(sorted(unknown))}")
        base = _config(symbol)
        results = []
        try:
            for scenario in chosen:
                if progress is not None:
                    progress(scenario)
                results.append(self._run_one(scenario, symbol, start, end, base))
        finally:
            self._files.clear_shared()
        return results

    def _run_one(
        self, scenario: Scenario, symbol: str, start: date, end: date, base: str
    ) -> ScenarioResult:
        assert self._tester is not None  # noqa: S101
        stem = f"scn_{scenario.name}"
        self._files.prepare(stem)
        text = base if scenario.config is None else scenario.config(base, symbol)
        if text is not None:
            self._files.write_config(f"{stem}.cfg", text)
        if scenario.blackout is not None:
            self._files.write_blackout(scenario.blackout)
        if scenario.kill_switch:
            self._files.set_kill_switch()
        if scenario.state is not None:
            self._files.write_state(stem, scenario.state)
        self._tester.run(
            StrategyTestJob(
                name=f"fxlab_ea_{scenario.name}",
                expert=TEMPLATE_EXPERT,
                symbol=symbol,
                from_date=start,
                to_date=end,
                inputs=template_inputs(
                    f"{stem}.cfg", scenario.limits, clear_halt=scenario.clear_halt
                ),
                deposit=scenario.deposit,
            )
        )
        frame = self._files.read_journal(stem)
        if frame is None or frame.empty:
            return ScenarioResult(scenario, ["the EA wrote no journal (did it start?)"], {})
        journal = Journal(frame)
        events = journal.frame["event"].value_counts().to_dict()
        return ScenarioResult(
            scenario, scenario.check(journal), {str(k): int(v) for k, v in events.items()}
        )
