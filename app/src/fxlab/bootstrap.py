"""Composition root: the only place where settings, logging and infrastructure are wired."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine

from fxlab.config import Settings, load_settings
from fxlab.infra.code_version import CodeVersion, get_code_version
from fxlab.infra.logs import configure_logging
from fxlab.infra.storage.db import create_sqlite_engine
from fxlab.infra.storage.migrate import current_revision, upgrade_to_head

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AppContext:
    settings: Settings
    engine: Engine
    code_version: CodeVersion

    def schema_revision(self) -> str | None:
        return current_revision(self.engine)

    def close(self) -> None:
        self.engine.dispose()


def start(config_path: Path | None = None) -> AppContext:
    """Load settings, set up logging, open the database and bring its schema up to date."""
    settings = load_settings(config_path)
    settings.paths.data_dir.mkdir(parents=True, exist_ok=True)
    configure_logging(settings.logging, settings.paths.log_dir)

    code_version = get_code_version()
    engine = create_sqlite_engine(settings.paths.database_file)
    upgrade_to_head(engine)

    log.info(
        "fxlab started",
        extra={
            "code_version": str(code_version),
            "config_file": str(settings.source_file) if settings.source_file else None,
            "data_dir": str(settings.paths.data_dir),
            "schema_revision": current_revision(engine),
        },
    )
    return AppContext(settings=settings, engine=engine, code_version=code_version)
