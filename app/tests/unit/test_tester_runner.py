from __future__ import annotations

import subprocess
from datetime import date
from pathlib import Path

import pytest

from fxlab.infra.tester import runner
from fxlab.infra.tester.runner import (
    StrategyTester,
    StrategyTesterError,
    TerminalInstall,
    find_terminal,
)
from fxlab.services.strategy_parity import StrategyTestJob

JOB = StrategyTestJob(
    name="fxlab_parity_EURUSD",
    expert=r"FxLab\FxLabSpikeEA.ex5",
    symbol="EURUSD",
    from_date=date(2024, 1, 1),
    to_date=date(2024, 7, 1),
    inputs={"InpFast": 21, "InpSlAtr": 1.5, "InpRunTag": "parity"},
    deposit=100.0,
)


def make_install(root: Path, name: str, hash_dir: str) -> TerminalInstall:
    install = root / "Program Files" / name
    install.mkdir(parents=True)
    (install / "terminal64.exe").write_bytes(b"")
    data = root / "Terminal" / hash_dir
    data.mkdir(parents=True)
    (data / "origin.txt").write_text(str(install), encoding="utf-16")
    return TerminalInstall(exe=install / "terminal64.exe", data_dir=data)


def test_find_terminal(tmp_path: Path) -> None:
    terminals = tmp_path / "Terminal"
    with pytest.raises(StrategyTesterError, match="found: none"):
        find_terminal(None, terminals)
    first = make_install(tmp_path, "MT5 A", "AAA")
    assert find_terminal(None, terminals) == first
    second = make_install(tmp_path, "MT5 B", "BBB")
    (terminals / "Common").mkdir()  # no origin.txt: not a terminal data folder
    with pytest.raises(StrategyTesterError, match="terminal_path"):
        find_terminal(None, terminals)
    assert find_terminal(second.exe, terminals) == second


def test_run_writes_ini_and_set_then_launches(tmp_path: Path) -> None:
    install = make_install(tmp_path, "MT5", "AAA")
    calls: list[tuple[list[str], float]] = []

    def launch(command: list[str], timeout: float) -> int:
        calls.append((command, timeout))
        return 0

    StrategyTester(install, timeout_s=60, running=list, launch=launch).run(JOB)
    folder = install.data_dir / "MQL5" / "Profiles" / "Tester"
    ini = (folder / "fxlab_parity_EURUSD.ini").read_text(encoding="utf-16").splitlines()
    assert ini[0] == "[Tester]"
    for line in (
        r"Expert=FxLab\FxLabSpikeEA.ex5",
        "ExpertParameters=fxlab_parity_EURUSD.set",
        "Symbol=EURUSD",
        "Period=H1",
        "Model=1",
        "FromDate=2024.01.01",
        "ToDate=2024.07.01",
        "Deposit=100",
        "Leverage=1:100",
        "ShutdownTerminal=1",
    ):
        assert line in ini
    assert not any(line.startswith(("Login", "Password")) for line in ini)
    settings = (folder / "fxlab_parity_EURUSD.set").read_text(encoding="utf-16").splitlines()
    assert settings == ["InpFast=21", "InpSlAtr=1.5", "InpRunTag=parity"]
    command, timeout = calls[0]
    assert command == [str(install.exe.resolve()), f"/config:{folder / 'fxlab_parity_EURUSD.ini'}"]
    assert timeout == 60


def test_run_refuses_while_the_terminal_is_open(tmp_path: Path) -> None:
    install = make_install(tmp_path, "MT5", "AAA")
    tester = StrategyTester(
        install, running=lambda: [install.exe], launch=lambda c, t: pytest.fail("launched")
    )
    with pytest.raises(StrategyTesterError, match="close it"):
        tester.run(JOB)


def test_launch_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def slow(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd="terminal64.exe", timeout=1)

    monkeypatch.setattr(subprocess, "run", slow)
    with pytest.raises(StrategyTesterError, match="did not finish"):
        runner._launch(["terminal64.exe"], 1)


def test_running_terminals_parses_process_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    out = "C:\\MT5\\terminal64.exe\r\n\r\n"
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=out, stderr=""),
    )
    assert runner.running_terminals() == [Path("C:\\MT5\\terminal64.exe")]
