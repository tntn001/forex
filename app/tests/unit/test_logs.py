from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from fxlab.config import LoggingSettings
from fxlab.infra.logs import LOG_FILE_NAME, configure_logging


def _read_records(log_dir: Path) -> list[dict[str, Any]]:
    for handler in logging.getLogger().handlers:
        handler.flush()
    lines = (log_dir / LOG_FILE_NAME).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def test_json_lines_with_utc_timestamp_and_extra(tmp_path: Path) -> None:
    configure_logging(LoggingSettings(console=False), tmp_path)
    logging.getLogger("fxlab.test").info("hello %s", "world", extra={"symbol": "EURUSD"})

    [record] = _read_records(tmp_path)
    assert record["msg"] == "hello world"
    assert record["level"] == "INFO"
    assert record["logger"] == "fxlab.test"
    assert record["symbol"] == "EURUSD"
    assert datetime.fromisoformat(record["ts"]).utcoffset() == timedelta(0)


def test_exception_is_recorded(tmp_path: Path) -> None:
    configure_logging(LoggingSettings(console=False), tmp_path)
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        logging.getLogger("fxlab.test").exception("failed")
    [record] = _read_records(tmp_path)
    assert "RuntimeError: boom" in record["exc"]


def test_level_filter_and_reconfigure(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(LoggingSettings(level="WARNING"), tmp_path)
    configure_logging(LoggingSettings(level="WARNING"), tmp_path)  # replaces, does not stack
    assert len(logging.getLogger().handlers) == 2
    log = logging.getLogger("fxlab.test")
    log.info("hidden")
    log.warning("shown")
    assert [r["msg"] for r in _read_records(tmp_path)] == ["shown"]
    assert "WARNING fxlab.test: shown" in capsys.readouterr().err
