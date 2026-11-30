"""Files FxTemplateEA reads and writes in the Strategy Tester (MT5 Common/Files/fxapp/tester).

The EA uses ``fxapp/tester`` whenever it runs in the tester and ``fxapp`` otherwise, so the
scenario files written here can never reach an EA on a demo or live chart.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

TESTER_DIR = Path("fxapp") / "tester"


class TesterEaFiles:
    def __init__(self, common_files_dir: Path) -> None:
        self._root = common_files_dir / TESTER_DIR

    def _file(self, *parts: str) -> Path:
        path = self._root.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def prepare(self, stem: str) -> None:
        for folder, name in (
            ("strategies", f"{stem}.cfg"),
            ("journal", f"{stem}.csv"),
            ("state", f"{stem}.state"),
            ("state", f"{stem}.state.tmp"),
        ):
            (self._root / folder / name).unlink(missing_ok=True)
        self.clear_shared()

    def clear_shared(self) -> None:
        for name in ("blackout.txt", "kill_switch"):
            (self._root / name).unlink(missing_ok=True)

    def write_config(self, name: str, text: str) -> None:
        self._file("strategies", name).write_bytes(text.encode("ascii"))

    def write_blackout(self, text: str) -> None:
        self._file("blackout.txt").write_bytes(text.encode("ascii"))

    def set_kill_switch(self) -> None:
        self._file("kill_switch").write_bytes(b"")

    def write_state(self, stem: str, text: str) -> None:
        self._file("state", f"{stem}.state").write_bytes(text.encode("ascii"))

    def read_journal(self, stem: str) -> pd.DataFrame | None:
        path = self._root / "journal" / f"{stem}.csv"
        if not path.is_file():
            return None
        return pd.read_csv(path, dtype={"reason": str, "detail": str}, keep_default_na=False)
