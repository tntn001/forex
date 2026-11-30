from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest

from fxlab.config import CONFIG_ENV_VAR


@pytest.fixture(autouse=True)
def _isolate_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Never touch the real per-user data folder or a developer's settings file."""
    monkeypatch.delenv(CONFIG_ENV_VAR, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))  # MT5 Common/Files lives here
    yield
    root = logging.getLogger()
    for handler in root.handlers[:]:
        root.removeHandler(handler)
        handler.close()


@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    path = tmp_path / "cfg" / "fxlab.toml"
    path.parent.mkdir()
    path.write_text('[paths]\ndata_dir = "data"\n\n[logging]\nconsole = false\n', encoding="utf-8")
    return path
