"""Application settings, loaded from a TOML file and validated with pydantic.

Lookup order for the settings file:
1. the path given explicitly (``--config`` on the CLI),
2. the ``FXLAB_CONFIG`` environment variable,
3. ``fxlab.toml`` in the default per-user data folder, if it exists (the file the desktop
   app's Settings screen saves when no other file was given),
4. none: built-in defaults are used.

Relative paths inside a settings file are resolved against the folder of that file,
so the result does not depend on the current working directory.
"""

from __future__ import annotations

import os
import tomllib
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from fxlab.backtest.costs import DEFAULT_COMMISSION_PER_LOT_SIDE
from fxlab.registry.gates import GateThresholds
from fxlab.screening.ranking import ScreeningConfig

_SCREENING = ScreeningConfig()
_GATES = GateThresholds()

CONFIG_ENV_VAR = "FXLAB_CONFIG"
DEFAULT_CONFIG_NAME = "fxlab.toml"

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


class CostSettings(_Section):
    """Cost model inputs that are not read from MT5 (Q16: published Raw Spread commission)."""

    commission_per_lot_side: float = Field(default=DEFAULT_COMMISSION_PER_LOT_SIDE, ge=0)


class GateSettings(_Section):
    """Gate thresholds of section 9 (Q4: the proposals until the owner changes them)."""

    g2_min_profit_factor: float = Field(default=_GATES.g2_min_profit_factor, gt=0)
    g2_max_drawdown_pct: float = Field(default=_GATES.g2_max_drawdown_pct, gt=0, le=100)
    g2_mc_limit: float = Field(default=_GATES.g2_mc_limit, gt=0, le=1)
    g2_mc_trades: int = Field(default=_GATES.g2_mc_trades, ge=1)
    g2_mc_max_probability: float = Field(default=_GATES.g2_mc_max_probability, ge=0, le=1)
    g2_min_trades: int = Field(default=_GATES.g2_min_trades, ge=1)
    g2_min_profitable_windows: float = Field(default=_GATES.g2_min_profitable_windows, ge=0, le=1)
    g2_min_efficiency: float = Field(default=_GATES.g2_min_efficiency, ge=0)
    g3_min_profit_factor: float = Field(default=_GATES.g3_min_profit_factor, gt=0)
    g3_max_drawdown_pct: float = Field(default=_GATES.g3_max_drawdown_pct, gt=0, le=100)
    g4_min_match: float = Field(default=_GATES.g4_min_match, ge=0, le=1)
    g4_max_pnl_diff: float = Field(default=_GATES.g4_max_pnl_diff, ge=0)
    g5_min_weeks: float = Field(default=_GATES.g5_min_weeks, ge=0)
    g5_min_trades: int = Field(default=_GATES.g5_min_trades, ge=0)

    def to_thresholds(self) -> GateThresholds:
        return GateThresholds(**self.model_dump())


class TrackingSettings(_Section):
    """Shadow tracking schedule of the desktop app (M8): a pass after every H1 close."""

    watch_on_start: bool = False  # start the watch when the desktop app opens
    update_bars: bool = True  # each pass downloads new bars from MT5 first


class Settings(_Section):
    paths: PathsSettings = Field(default_factory=PathsSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    mt5: Mt5Settings = Field(default_factory=Mt5Settings)
    data: DataSettings = Field(default_factory=DataSettings)
    screening: ScreeningSettings = Field(default_factory=ScreeningSettings)
    costs: CostSettings = Field(default_factory=CostSettings)
    gates: GateSettings = Field(default_factory=GateSettings)
    tracking: TrackingSettings = Field(default_factory=TrackingSettings)
    source_file: Path | None = Field(default=None, exclude=True)


def default_config_path() -> Path:
    """Where the desktop app keeps its settings file when none was given."""
    return default_data_dir() / DEFAULT_CONFIG_NAME


def resolve_config_path(explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit
    from_env = os.environ.get(CONFIG_ENV_VAR)
    if from_env:
        return Path(from_env)
    default = default_config_path()
    return default if default.is_file() else None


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


# ---------------------------------------------------------------------- writing


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    if isinstance(value, date):
        return value.isoformat()  # a TOML local date, not a string
    if isinstance(value, Path):
        value = str(value)
    if isinstance(value, str):
        return "'" + value + "'" if "'" not in value and "\n" not in value else _basic(value)
    if isinstance(value, list | tuple):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    raise TypeError(f"cannot write {type(value).__name__} to TOML")


def _basic(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def _toml_key(key: str) -> str:
    return key if key.replace("_", "").replace("-", "").isalnum() else _basic(key)


def settings_toml(settings: Settings) -> str:
    """The settings as a TOML document that ``load_settings`` reads back to equal settings.

    Paths are written as absolute paths; ``None`` values (e.g. no terminal path) are left out.
    """
    lines = [
        "# FX Lab settings, written by the desktop app. Never put MT5 passwords here (NFR-06).",
    ]
    for section in (f for f in Settings.model_fields if f != "source_file"):
        model = getattr(settings, section)
        nested: dict[str, dict[str, Any]] = {}
        lines += ["", f"[{section}]"]
        for key, value in model.model_dump().items():
            if value is None:
                continue
            if isinstance(value, dict):
                nested[key] = value
                continue
            lines.append(f"{_toml_key(key)} = {_toml_value(value)}")
        for key, table in nested.items():
            lines += ["", f"[{section}.{_toml_key(key)}]"]
            lines += [f"{_toml_key(k)} = {_toml_value(v)}" for k, v in table.items()]
    return "\n".join(lines) + "\n"


def save_settings(settings: Settings, path: Path) -> Settings:
    """Write ``settings`` to ``path`` (atomically) and return them as loaded from there."""
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(settings_toml(settings), encoding="utf-8")
    temporary.replace(path)
    return load_settings(path)


def changed_values(old: Settings, new: Settings) -> dict[str, list[Any]]:
    """``section.key -> [old, new]`` for every setting that differs (for the audit log)."""
    before = old.model_dump(mode="json")
    after = new.model_dump(mode="json")
    changes: dict[str, list[Any]] = {}
    for section, values in after.items():
        for key, value in values.items():
            previous = before[section].get(key)
            if previous != value:
                changes[f"{section}.{key}"] = [previous, value]
    return changes
