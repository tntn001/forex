from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from fxlab.config import CONFIG_ENV_VAR, ConfigError, Settings, load_settings


def test_defaults_without_file(tmp_path: Path) -> None:
    settings = load_settings()
    assert settings.source_file is None
    assert settings.paths.data_dir == tmp_path / "localappdata" / "FxLab"
    assert settings.paths.database_file.name == "fxlab.db"
    assert settings.logging.level == "INFO"


def test_relative_data_dir_resolves_against_config_folder(config_file: Path) -> None:
    settings = load_settings(config_file)
    assert settings.source_file == config_file.resolve()
    assert settings.paths.data_dir == (config_file.parent / "data").resolve()
    assert settings.logging.console is False


def test_env_var_used_when_no_explicit_path(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(CONFIG_ENV_VAR, str(config_file))
    assert load_settings().source_file == config_file.resolve()


def test_absolute_data_dir_kept(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    path = tmp_path / "fxlab.toml"
    path.write_text(f'[paths]\ndata_dir = "{target.as_posix()}"\n', encoding="utf-8")
    assert load_settings(path).paths.data_dir == target.resolve()


@pytest.mark.parametrize(
    "content",
    [
        "[paths]\nunknown = 1\n",
        '[logging]\nlevel = "VERBOSE"\n',
        "[logging]\nfile_max_bytes = 0\n",
        "not toml = = =\n",
    ],
)
def test_invalid_file_rejected(tmp_path: Path, content: str) -> None:
    path = tmp_path / "fxlab.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_settings(path)


def test_missing_file_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_settings(tmp_path / "missing.toml")


def test_settings_are_immutable() -> None:
    settings = Settings()
    with pytest.raises(ValidationError, match="frozen"):
        settings.logging.level = "DEBUG"  # type: ignore[misc]
