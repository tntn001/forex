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
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from fxlab.screening.ranking import ScreeningConfig

_SCREENING = ScreeningConfig()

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

    @property
    def market_data_dir(self) -> Path:
        return self.data_dir / "market"

    @property
    def research_dir(self) -> Path:
        return self.data_dir / "research"

    @property
    def export_dir(self) -> Path:
        return self.data_dir / "exports"


class LoggingSettings(_Section):
    level: LogLevel = "INFO"
    console: bool = True
    file_max_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    file_backup_count: int = Field(default=10, ge=1)


def default_mt5_common_files() -> Path:
    """MT5's shared ``Common/Files`` folder, readable by every terminal (FILE_COMMON)."""
    app_data = os.environ.get("APPDATA")
    base = Path(app_data) if app_data else Path.home() / "AppData" / "Roaming"
    return base / "MetaQuotes" / "Terminal" / "Common" / "Files"


class Mt5Settings(_Section):
    """Connection to a running MT5 terminal. Credentials are never stored here (FR-01)."""

    terminal_path: Path | None = None  # None: the terminal MT5 picks (the one already running)
    # App <-> EA exchange folder root (section 8); files live under its fxapp subfolder.
    common_files_dir: Path = Field(default_factory=default_mt5_common_files)
    timeout_ms: int = Field(default=60_000, gt=0)
    max_connect_attempts: int = Field(default=5, ge=1)  # FR-08, exponential backoff between tries


class DataSettings(_Section):
    symbols: tuple[str, ...] = ("EURUSD", "USDJPY", "AUDUSD", "GBPUSD")
    # Earlier than any broker history, so the first download takes everything available.
    history_start: date = date(2000, 1, 1)
    # FR-03: a bar counts as closed only this long after its close time.
    close_delay_seconds: int = Field(default=60, ge=0)
    # Bars re-read on each update, to pick up late corrections by the broker.
    overlap_hours: int = Field(default=24, ge=1)
    # FR-05: days of ticks sampled for the spread profile.
    spread_sample_days: int = Field(default=20, ge=1)


class ScreeningSettings(_Section):
    """Pair screening (section 5.2); the defaults are proposals until the owner sets them."""

    window_years: float = Field(default=_SCREENING.window_years, gt=0)
    min_quality_score: float = Field(default=_SCREENING.min_quality_score, ge=0, le=1)
    max_cost_ratio: float = Field(default=_SCREENING.max_cost_ratio, gt=0)
    min_feasible_signal_share: float = Field(
        default=_SCREENING.min_feasible_signal_share, ge=0, le=1
    )
    weights: dict[str, float] = Field(default_factory=lambda: dict(_SCREENING.weights))

    def to_config(self) -> ScreeningConfig:
        return ScreeningConfig(**self.model_dump())


class Settings(_Section):
    paths: PathsSettings = Field(default_factory=PathsSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    mt5: Mt5Settings = Field(default_factory=Mt5Settings)
    data: DataSettings = Field(default_factory=DataSettings)
    screening: ScreeningSettings = Field(default_factory=ScreeningSettings)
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
