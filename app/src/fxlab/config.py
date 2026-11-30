"""Application settings, loaded from a TOML file and validated with pydantic.

Lookup order for the settings file:
1. the path given explicitly (``--config`` on the CLI),
2. the ``FXLAB_CONFIG`` environment variable,
3. none: built-in defaults are used.

Relative paths inside a settings file are resolved against the folder of that file,
so the result does not depend on the current working directory.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

CONFIG_ENV_VAR = "FXLAB_CONFIG"

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class ConfigError(Exception):
    """The settings file is missing, unreadable or invalid."""


def default_data_dir() -> Path:
    r"""Per-user data folder: ``%LOCALAPPDATA%\FxLab`` on Windows, ``~/.fxlab`` elsewhere."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "FxLab"
    return Path.home() / ".fxlab"


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PathsSettings(_Section):
    data_dir: Path = Field(default_factory=default_data_dir)

    @property
    def database_file(self) -> Path:
        return self.data_dir / "fxlab.db"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"


class LoggingSettings(_Section):
    level: LogLevel = "INFO"
    console: bool = True
    file_max_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    file_backup_count: int = Field(default=10, ge=1)


class Settings(_Section):
    paths: PathsSettings = Field(default_factory=PathsSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    source_file: Path | None = Field(default=None, exclude=True)


def resolve_config_path(explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit
    from_env = os.environ.get(CONFIG_ENV_VAR)
    return Path(from_env) if from_env else None


def load_settings(explicit: Path | None = None) -> Settings:
    """Load settings from the resolved TOML file, or return defaults when there is none."""
    path = resolve_config_path(explicit)
    if path is None:
        return Settings()

    path = path.resolve()
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"Settings file not found: {path}") from exc
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"Cannot read settings file {path}: {exc}") from exc

    try:
        settings = Settings.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"Invalid settings in {path}:\n{exc}") from exc

    data_dir = settings.paths.data_dir.expanduser()
    if not data_dir.is_absolute():
        data_dir = path.parent / data_dir
    return settings.model_copy(
        update={
            "paths": settings.paths.model_copy(update={"data_dir": data_dir.resolve()}),
            "source_file": path,
        }
    )
