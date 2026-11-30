"""Runs one MT5 Strategy Tester pass from the command line (terminal64.exe /config:<ini>).

The terminal must not be running: MT5 allows one instance per installation, and a second
launch only brings the running window forward. The tester uses the last account the terminal
logged into (no login or password is written anywhere, NFR-06) and the ini asks the terminal
to shut down when the test ends. Only files under MQL5/Profiles/Tester are written.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from fxlab.services.strategy_parity import StrategyParityError, StrategyTestJob

log = logging.getLogger(__name__)

TERMINAL_EXE = "terminal64.exe"
MODEL_ONE_MINUTE_OHLC = 1  # the G-4 tester mode
_ENCODING = "utf-16"  # MT5's own .ini/.set encoding (UTF-16 LE with BOM)


class StrategyTesterError(StrategyParityError):
    """The Strategy Tester could not be run."""


@dataclass(frozen=True, slots=True)
class TerminalInstall:
    exe: Path
    data_dir: Path


def find_terminal(terminal_exe: Path | None, terminals_root: Path) -> TerminalInstall:
    """Install and data folder of the terminal; data folders name their install in origin.txt."""
    candidates = []
    for origin in sorted(terminals_root.glob("*/origin.txt")):
        install = Path(origin.read_text(encoding=_ENCODING).strip())
        exe = install / TERMINAL_EXE
        if exe.is_file() and (terminal_exe is None or exe.resolve() == terminal_exe.resolve()):
            candidates.append(TerminalInstall(exe=exe, data_dir=origin.parent))
    if len(candidates) != 1:
        found = ", ".join(str(c.exe) for c in candidates) or "none"
        raise StrategyTesterError(
            f"cannot pick one MT5 terminal under {terminals_root} (found: {found}); "
            "set [mt5] terminal_path in the settings file"
        )
    return candidates[0]


def running_terminals() -> list[Path]:
    """Paths of terminal64.exe processes running now."""
    command = "(Get-Process terminal64 -ErrorAction SilentlyContinue).Path"
    result = subprocess.run(  # noqa: S603 - fixed command, no user input
        ["powershell", "-NoProfile", "-Command", command],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    return [Path(line) for line in result.stdout.splitlines() if line.strip()]


def _write(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\r\n".join(lines) + "\r\n", encoding=_ENCODING, newline="")


class StrategyTester:
    def __init__(
        self,
        install: TerminalInstall,
        timeout_s: float = 3600.0,
        running: Callable[[], list[Path]] = running_terminals,
        launch: Callable[[list[str], float], int] | None = None,
    ) -> None:
        self._install = install
        self._timeout = timeout_s
        self._running = running
        self._launch = launch or _launch

    def run(self, job: StrategyTestJob) -> None:
        exe = self._install.exe.resolve()
        if any(path.resolve() == exe for path in self._running()):
            raise StrategyTesterError(
                f"MT5 is running ({exe}); close it so the Strategy Tester can start, "
                "then run this command again"
            )
        folder = self._install.data_dir / "MQL5" / "Profiles" / "Tester"
        set_file = folder / f"{job.name}.set"
        ini_file = folder / f"{job.name}.ini"
        _write(set_file, [f"{key}={value}" for key, value in job.inputs.items()])
        _write(
            ini_file,
            [
                "[Tester]",
                f"Expert={job.expert}",
                f"ExpertParameters={set_file.name}",
                f"Symbol={job.symbol}",
                "Period=H1",
                f"Model={MODEL_ONE_MINUTE_OHLC}",
                "Optimization=0",
                f"FromDate={job.from_date:%Y.%m.%d}",
                f"ToDate={job.to_date:%Y.%m.%d}",
                "ForwardMode=0",
                f"Deposit={job.deposit:g}",
                f"Currency={job.currency}",
                f"Leverage=1:{job.leverage}",
                "ExecutionMode=0",
                "Visual=0",
                "ShutdownTerminal=1",
            ],
        )
        log.info("strategy tester started", extra={"job": job.name, "symbol": job.symbol})
        code = self._launch([str(exe), f"/config:{ini_file}"], self._timeout)
        log.info("strategy tester finished", extra={"job": job.name, "exit_code": code})


def _launch(command: list[str], timeout_s: float) -> int:
    try:
        return subprocess.run(command, check=False, timeout=timeout_s).returncode  # noqa: S603
    except subprocess.TimeoutExpired as exc:
        raise StrategyTesterError(
            f"Strategy Tester did not finish within {timeout_s:.0f} s"
        ) from exc
