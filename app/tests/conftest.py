from __future__ import annotations

import importlib.util
import logging
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from fxlab.config import CONFIG_ENV_VAR

if importlib.util.find_spec("MetaTrader5") is None:
    # Linux/macOS (NFR-10): the gateway module still imports; tests swap in their own fake
    # for its ``mt5`` attribute. The constants are the ones it reads at import time.
    _stub = ModuleType("MetaTrader5")
    _stub.ACCOUNT_MARGIN_MODE_RETAIL_NETTING = 0  # type: ignore[attr-defined]
    _stub.ACCOUNT_MARGIN_MODE_EXCHANGE = 1  # type: ignore[attr-defined]
    _stub.ACCOUNT_MARGIN_MODE_RETAIL_HEDGING = 2  # type: ignore[attr-defined]
    sys.modules["MetaTrader5"] = _stub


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
