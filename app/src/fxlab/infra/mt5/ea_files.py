"""Files FxTemplateEA reads and writes: Common/Files/fxapp/tester in the tester, fxapp otherwise.

The EA uses ``fxapp/tester`` whenever it runs in the tester and ``fxapp`` otherwise, so the
scenario files written here can never reach an EA on a demo or live chart.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

LIVE_DIR = Path("fxapp")
TESTER_DIR = LIVE_DIR / "tester"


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
        return read_journal_csv(self._root / "journal" / f"{stem}.csv")


class EaJournals:
    """Journals of EAs on demo or live charts (Common/Files/fxapp/journal), read-only."""

    def __init__(self, common_files_dir: Path) -> None:
        self._dir = common_files_dir / LIVE_DIR / "journal"

    def read(self, stem: str) -> pd.DataFrame | None:
        return read_journal_csv(self._dir / f"{stem}.csv")


def read_journal_csv(path: Path) -> pd.DataFrame | None:
    """An EA journal (times in server seconds), or None if there is none yet."""
    if not path.is_file():
        return None
    return pd.read_csv(path, dtype={"reason": str, "detail": str}, keep_default_na=False)
