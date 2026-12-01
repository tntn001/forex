"""Saving the application settings from the UI (FR-96) with an audit entry (NFR-04)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from fxlab.config import Settings, changed_values, save_settings
from fxlab.registry.lifecycle import Channel
from fxlab.services.registry import AuditEntry

log = logging.getLogger(__name__)


class SettingsError(Exception):
    """The settings cannot be saved."""


class AuditSink(Protocol):
    def add_audit(self, entry: AuditEntry) -> None: ...


class SettingsService:
    def __init__(
        self,
        audit: AuditSink,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._audit = audit
        self._clock = clock

    def save(
        self,
        current: Settings,
        new: Settings,
        path: Path,
        *,
        actor: str,
        channel: Channel,
    ) -> Settings:
        """Write ``new`` to ``path`` and record every changed value in the audit log.

        Returns the settings as read back from the file. Changing the data folder takes
        effect at the next start, because the open database lives in the old one.
        """
        changes = changed_values(current, new)
        if not changes:
            raise SettingsError("nothing changed")
        try:
            saved = save_settings(new, path)
        except OSError as exc:
            raise SettingsError(f"cannot write {path}: {exc}") from exc
        self._audit.add_audit(
            AuditEntry(
                self._clock(),
                actor,
                channel,
                "settings_changed",
                None,
                details={"file": str(saved.source_file), "changes": changes},
            )
        )
        log.info("settings saved", extra={"file": str(path), "changed": sorted(changes)})
        return saved
