"""What every screen shares: the app context, the job runner and the person at the keyboard."""

from __future__ import annotations

import getpass
from dataclasses import replace

from PySide6.QtCore import QObject, Signal

from fxlab.bootstrap import AppContext
from fxlab.config import Settings
from fxlab.registry.lifecycle import Channel
from fxlab.ui.jobs import JobRunner

CHANNEL = Channel.UI  # FR-72: Approved and Live are reachable only from here


class Session(QObject):
    settings_changed = Signal()
    data_changed = Signal()  # something was written: screens reload what they show
    message = Signal(str)  # one line for the status bar

    def __init__(self, ctx: AppContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.jobs = JobRunner(self)
        self.actor = getpass.getuser()

    @property
    def ctx(self) -> AppContext:
        return self._ctx

    def use_settings(self, settings: Settings) -> None:
        """Apply saved settings; services are built per call, so they pick them up at once."""
        self._ctx = replace(self._ctx, settings=settings)
        self.settings_changed.emit()

    def notify(self, text: str) -> None:
        self.message.emit(text)
