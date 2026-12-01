"""Base class of the screens: refresh when shown, run jobs, report errors."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QWidget

from fxlab.ui import widgets
from fxlab.ui.jobs import EXPECTED_ERRORS, Job, JobControl
from fxlab.ui.session import Session


class Page(QWidget):
    title = ""

    def __init__(self, session: Session, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        session.data_changed.connect(self._data_changed)
        session.settings_changed.connect(self._data_changed)

    def refresh(self) -> None:
        """Reload what the screen shows (quick reads only; long ones go through ``run``)."""

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self.refresh()

    def _data_changed(self) -> None:
        if self.isVisible():
            self.refresh()

    def run(  # noqa: PLR0913 - one job and its callbacks
        self,
        name: str,
        fn: Callable[[JobControl], Any],
        on_done: Callable[[Any], None] | None = None,
        *,
        key: str | None = None,
        on_progress: Callable[[int, int], None] | None = None,
        on_partial: Callable[[Any], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        changes_data: bool = True,
        quiet: bool = False,
        error_dialog: bool = True,
    ) -> Job | None:
        """Start a background job; None (and a note) if the same job is already running.

        ``quiet``: a background read; no status line and no note when it already runs.
        """

        def done(result: Any) -> None:
            if not quiet:
                self.session.notify(f"{name}: done")
            if changes_data:
                self.session.data_changed.emit()
            if on_done is not None:
                on_done(result)

        def failed(message: str) -> None:
            self.session.notify(f"{name}: failed")
            if changes_data:  # a failed job may still have written (e.g. a cancelled study)
                self.session.data_changed.emit()
            if on_error is not None:
                on_error(message)
            if error_dialog:
                widgets.show_error(self, name, message)

        job = self.session.jobs.submit(
            name,
            fn,
            on_done=done,
            on_error=failed,
            on_progress=on_progress,
            on_partial=on_partial,
            key=key,
        )
        if job is None:
            if not quiet:
                widgets.show_info(self, name, f"{name} is already running.")
            return None
        if not quiet:
            self.session.notify(f"{name}: running")
        return job

    def attempt(self, title: str, action: Callable[[], Any]) -> Any:
        """Run a quick action on the UI thread; show expected errors instead of raising."""
        try:
            result = action()
        except EXPECTED_ERRORS as exc:
            widgets.show_error(self, title, str(exc) or type(exc).__name__)
            return None
        self.session.data_changed.emit()
        return result
