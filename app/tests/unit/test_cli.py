from __future__ import annotations

from pathlib import Path

import pytest

import fxlab
from fxlab.cli.main import main
from fxlab.infra.storage.migrate import head_revision


def test_info_creates_database_and_reports_revision(
    config_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--config", str(config_file), "info"]) == 0
    out = capsys.readouterr().out
    data_dir = (config_file.parent / "data").resolve()
    assert str(data_dir) in out
    assert f"schema revision  {head_revision()}" in out
    assert (data_dir / "fxlab.db").is_file()
    assert (data_dir / "logs" / "fxlab.log").is_file()


def test_bad_config_exits_with_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--config", str(tmp_path / "missing.toml"), "info"]) == 2
    assert "Settings file not found" in capsys.readouterr().err


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert fxlab.__version__ in capsys.readouterr().out


def test_command_required() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main([])
    assert exit_info.value.code == 2
