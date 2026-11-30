"""Template EA (M7): inputs and config keys match the MQL5 source, scenario files and checks."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from fxlab import bootstrap
from fxlab.cli.main import main
from fxlab.export.package import EaLimits, checksum, template_inputs
from fxlab.infra.mt5 import ea_files
from fxlab.services.ea_tests import (
    JOURNAL_COLUMNS,
    EaTestError,
    EaTestService,
    Journal,
    scenarios,
)
from fxlab.services.strategy_parity import StrategyTestJob

EA_ROOT = Path(__file__).resolve().parents[3] / "ea"
EA_SOURCE = EA_ROOT / "Experts" / "FxLab" / "FxTemplateEA.mq5"
CONFIG_LOADER = EA_ROOT / "Include" / "FxLab" / "ConfigLoader.mqh"
START, END = date(2024, 1, 1), date(2024, 4, 1)

# ---------------------------------------------------------------------- the MQL5 side


def test_template_inputs_match_the_ea_inputs_and_defaults() -> None:
    source = EA_SOURCE.read_text(encoding="ascii")
    declared = dict(
        re.findall(r"^input\s+\w+\s+(Inp\w+)\s*=\s*([^;]+);", source, flags=re.MULTILINE)
    )
    inputs = template_inputs("x.cfg", EaLimits())
    assert set(inputs) == set(declared)
    for name, value in inputs.items():
        default = declared[name].strip().strip('"')
        if name == "InpConfig":
            assert default == ""
        elif isinstance(value, str):
            assert value == default, name
        else:
            assert float(value) == float(default), name


def test_ea_config_keys_match_the_exported_file() -> None:
    source = CONFIG_LOADER.read_text(encoding="ascii")
    block = source[source.index("g_cfg_keys[] =") : source.index("};", source.index("g_cfg_keys"))]
    ea_keys = re.findall(r'"([^"]+)"', block)
    text = scenarios_config_text()
    exported = []
    for line in text.splitlines()[:-1]:
        key, _, _value = line.partition("=")
        exported.append(line if key.startswith("rule.") and "." not in key[5:] else key)
    assert ea_keys == exported


def scenarios_config_text() -> str:
    files = _Files()
    service = EaTestService(_Tester(files, {}), files)
    service.run("EURUSD", START, END, only=["baseline"])
    return files.configs["scn_baseline.cfg"]


# ---------------------------------------------------------------------- fakes


class _Files:
    def __init__(self) -> None:
        self.configs: dict[str, str] = {}
        self.blackout: str | None = None
        self.kill_switch = False
        self.states: dict[str, str] = {}
        self.journals: dict[str, pd.DataFrame] = {}
        self.cleared = 0

    def prepare(self, stem: str) -> None:
        self.configs.pop(f"{stem}.cfg", None)
        self.journals.pop(stem, None)
        self.blackout = None
        self.kill_switch = False

    def clear_shared(self) -> None:
        self.cleared += 1

    def write_config(self, name: str, text: str) -> None:
        self.configs[name] = text

    def write_blackout(self, text: str) -> None:
        self.blackout = text

    def set_kill_switch(self) -> None:
        self.kill_switch = True

    def write_state(self, stem: str, text: str) -> None:
        self.states[stem] = text

    def read_journal(self, stem: str) -> pd.DataFrame | None:
        return self.journals.get(stem)


class _Tester:
    """Answers each run with a canned journal, recording what the EA would have seen."""

    def __init__(self, files: _Files, canned: dict[str, pd.DataFrame]) -> None:
        self.files = files
        self.canned = canned
        self.jobs: list[StrategyTestJob] = []
        self.seen: dict[str, dict[str, object]] = {}

    def run(self, job: StrategyTestJob) -> None:
        self.jobs.append(job)
        name = job.name.removeprefix("fxlab_ea_")
        self.seen[name] = {
            "blackout": self.files.blackout,
            "kill_switch": self.files.kill_switch,
            "state": self.files.states.get(f"scn_{name}"),
        }
        if name in self.canned:
            self.files.journals[f"scn_{name}"] = self.canned[name]


def _journal(rows: Sequence[tuple[str, str, int, str, str]]) -> pd.DataFrame:
    """Rows of (server time, event, direction, reason, detail); prices set for valid orders."""
    records = []
    for when, event, direction, reason, detail in rows:
        price = 1.1
        sl = price - direction * 0.001 if event in {"order_sent", "deal_in"} else 0.0
        records.append(
            {
                "time": int(pd.Timestamp(when).timestamp()),
                "event": event,
                "direction": direction,
                "ticket": 1,
                "price": price,
                "volume": 0.01 if event in {"order_sent", "deal_in", "deal_out"} else 0.0,
                "sl": sl,
                "tp": 0.0,
                "reason": reason,
                "detail": detail,
            }
        )
    return pd.DataFrame(records, columns=list(JOURNAL_COLUMNS))


CONFIG_OK = ("2024-01-02 00:00", "config_ok", 0, "", "strategy=trend_eurusd magic=230123456")
TRADE = [
    ("2024-01-03 10:00", "order_sent", 1, "", ""),
    ("2024-01-03 10:00", "deal_in", 1, "expert", ""),
    ("2024-01-03 15:00", "deal_out", -1, "sl", ""),
]


def _check(name: str, rows: Sequence[tuple[str, str, int, str, str]]) -> list[str]:
    scenario = next(s for s in scenarios() if s.name == name)
    return scenario.check(Journal(_journal(rows)))


# ---------------------------------------------------------------------- checks


def test_scenarios_are_unique_and_cover_every_limit() -> None:
    names = [s.name for s in scenarios()]
    assert len(names) == len(set(names))
    covered = " ".join(s.covers for s in scenarios())
    for rk in (1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13):  # RK-07: no slippage in the tester
        assert f"RK-{rk:02d}" in covered


def test_baseline_check() -> None:
    assert _check("baseline", [CONFIG_OK, *TRADE]) == []
    assert "no order was sent" in " ".join(_check("baseline", [CONFIG_OK]))
    two_open = [CONFIG_OK, *TRADE[:2], *TRADE[:2]]
    assert any("RK-04" in f for f in _check("baseline", two_open))
    bad_magic = ("2024-01-02 00:00", "config_ok", 0, "", "magic=4100101")
    assert any("RK-11" in f for f in _check("baseline", [bad_magic, *TRADE]))
    failed = ("2024-01-03 11:00", "order_failed", 1, "10006", "rejected")
    assert "1 order_failed event(s)" in _check("baseline", [CONFIG_OK, *TRADE, failed])


def test_halted_and_rejection_checks() -> None:
    halted = ("2024-01-02 00:00", "halted", 0, "checksum_mismatch", "")
    assert _check("checksum_mismatch", [halted]) == []
    assert _check("expired", [halted]) == [
        "expected halted (expired), got halted: checksum_mismatch"
    ]
    rejected = ("2024-01-03 10:00", "rejected", 1, "kill_switch", "")
    assert _check("kill_switch", [CONFIG_OK, rejected]) == []
    assert "orders were sent despite kill_switch" in _check("kill_switch", [rejected, *TRADE])


def test_daily_loss_check() -> None:
    block = ("2024-01-03 12:00", "daily_block", 0, "", "")
    same_day = ("2024-01-03 20:00", "order_sent", 1, "", "")
    next_day = ("2024-01-04 09:00", "order_sent", 1, "", "")
    assert _check("daily_loss", [CONFIG_OK, block, next_day]) == []
    assert _check("daily_loss", [CONFIG_OK]) == ["RK-02 never blocked the day"]
    assert len(_check("daily_loss", [CONFIG_OK, block, same_day])) == 1


def test_drawdown_check() -> None:
    warn = ("2024-01-03 11:00", "dd_warning", 0, "", "")
    halt = ("2024-01-03 12:00", "halted", 0, "max_drawdown", "")
    closed = ("2024-01-03 12:00", "deal_out", -1, "expert", "")
    assert _check("max_drawdown", [CONFIG_OK, *TRADE[:2], warn, halt, closed]) == []
    assert _check("max_drawdown", [CONFIG_OK, *TRADE[:2], halt, closed]) == [
        "RK-03a: no warning before the halt"
    ]
    left_open = ("2024-03-29 23:00", "deal_out", -1, "end", "")
    assert len(_check("max_drawdown", [warn, halt, ("2024-01-04", "order_sent", 1, "", ""),
                                       left_open])) == 2  # fmt: skip


def test_friday_spread_and_state_checks() -> None:
    friday = ("2024-01-05 10:00", "order_sent", 1, "", "")  # a Friday
    block = ("2024-01-05 09:00", "rejected", 1, "weekend_block", "")
    assert _check("friday_block", [block]) == []
    assert _check("friday_block", [block, friday]) == ["RK-09: an order was sent on a Friday"]
    wide = ("2024-01-03 22:00", "rejected", 1, "spread_too_wide", "spread=12")
    assert _check("max_spread", [wide]) == []
    zero = ("2024-01-03 22:00", "rejected", 1, "spread_too_wide", "spread=0")
    assert _check("max_spread", [zero]) == ["RK-06: a spread within the limit was rejected"]
    restored = ("2024-01-02 00:00", "state_restored", 0, "", "halted=1")
    halted = ("2024-01-02 00:00", "halted", 0, "max_drawdown", "")
    assert _check("state_halted", [restored, halted]) == []
    cleared = ("2024-01-02 00:00", "halt_cleared", 0, "max_drawdown", "")
    assert _check("state_cleared", [restored, cleared, *TRADE]) == []
    assert len(_check("state_cleared", [restored])) == 2


# ---------------------------------------------------------------------- service


def test_service_prepares_each_scenario() -> None:
    files = _Files()
    canned = {"baseline": _journal([CONFIG_OK, *TRADE])}
    tester = _Tester(files, canned)
    service = EaTestService(tester, files)
    results = service.run("EURUSD", START, END)
    by_name = {r.scenario.name: r for r in results}
    assert by_name["baseline"].passed
    assert by_name["baseline"].events["order_sent"] == 1
    assert by_name["expired"].failures == ["the EA wrote no journal (did it start?)"]
    assert files.cleared == 1
    # strategy files: signed, except the tampered one and the missing one
    for name, text in files.configs.items():
        lines = text.splitlines()
        signed = lines[-1] == f"checksum_sha256={checksum(lines[:-1])}"
        assert signed == (name != "scn_checksum_mismatch.cfg"), name
    assert "scn_config_missing.cfg" not in files.configs
    assert "expires_utc=2001-01-01T00:00:00Z" in files.configs["scn_expired.cfg"]
    assert "mode=live" in files.configs["scn_live_in_tester.cfg"]
    assert "rule.martingale=2" in files.configs["scn_unknown_rule.cfg"]
    assert "symbol=GBPUSD" in files.configs["scn_symbol_mismatch.cfg"]
    # what the EA saw when its run started
    assert tester.seen["kill_switch"]["kill_switch"] is True
    assert tester.seen["baseline"]["kill_switch"] is False
    assert str(tester.seen["blackout"]["blackout"]).startswith("2000.01.01 00:00,")
    assert "halted=1" in str(tester.seen["state_cleared"]["state"])
    jobs = {j.name: j for j in tester.jobs}
    cleared = jobs["fxlab_ea_state_cleared"]
    assert cleared.inputs["InpClearHalt"] == "true"
    assert cleared.inputs["InpConfig"] == "scn_state_cleared.cfg"
    assert jobs["fxlab_ea_max_lot"].deposit == 10_000.0
    assert jobs["fxlab_ea_risk_per_trade"].inputs["InpRiskFraction"] == 0.001
    assert {j.expert for j in tester.jobs} == {r"FxLab\FxTemplateEA.ex5"}


def test_service_errors() -> None:
    files = _Files()
    with pytest.raises(EaTestError, match="not configured"):
        EaTestService(None, files).run("EURUSD", START, END)
    service = EaTestService(_Tester(files, {}), files)
    with pytest.raises(EaTestError, match="empty"):
        service.run("EURUSD", END, START)
    with pytest.raises(EaTestError, match="unknown scenario"):
        service.run("EURUSD", START, END, only=["nope"])


def test_tester_files_round_trip(tmp_path: Path) -> None:
    files = ea_files.TesterEaFiles(tmp_path)
    root = tmp_path / "fxapp" / "tester"
    files.write_config("scn_a.cfg", "x=1\n")
    files.write_blackout("w\n")
    files.set_kill_switch()
    files.write_state("scn_a", "halted=1\n")
    journal = root / "journal" / "scn_a.csv"
    journal.parent.mkdir(parents=True)
    _journal([CONFIG_OK]).to_csv(journal, index=False)
    assert (root / "strategies" / "scn_a.cfg").read_bytes() == b"x=1\n"
    frame = files.read_journal("scn_a")
    assert frame is not None
    assert frame["detail"].iloc[0] == CONFIG_OK[4]
    assert files.read_journal("scn_b") is None
    files.clear_shared()
    assert not (root / "kill_switch").exists()
    assert not (root / "blackout.txt").exists()
    assert journal.exists()
    files.prepare("scn_a")
    assert not journal.exists()
    assert not (root / "state" / "scn_a.state").exists()
    assert not (root / "strategies" / "scn_a.cfg").exists()


def test_ea_commands(
    config_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    files = _Files()
    canned = {"baseline": _journal([CONFIG_OK, *TRADE])}
    service = EaTestService(_Tester(files, canned), files)
    monkeypatch.setattr(bootstrap, "ea_test_service", lambda _ctx: service)
    cfg = ["--config", str(config_file)]
    assert main([*cfg, "ea", "test", "--only", "baseline"]) == 0
    assert "1/1 scenarios passed" in capsys.readouterr().out
    assert main([*cfg, "ea", "test", "--only", "expired"]) == 1
    assert "wrote no journal" in capsys.readouterr().out
    assert main([*cfg, "ea", "test", "--only", "nope"]) == 1
    assert "unknown scenario" in capsys.readouterr().err
    assert main([*cfg, "ea", "list"]) == 0
    assert "kill_switch" in capsys.readouterr().out
