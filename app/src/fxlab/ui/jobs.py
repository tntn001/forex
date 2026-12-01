"""Background jobs (FR-97): every long task runs on a worker thread, never on the UI thread.

A job is a function of a ``JobControl``. It reports progress and partial results, and checks
``cancelled()`` where it can stop. Its result or error comes back on the UI thread.
"""

from __future__ import annotations

import itertools
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from fxlab.export.package import ExportError
from fxlab.marketdata.ports import GatewayError
from fxlab.registry.lifecycle import TransitionError
from fxlab.research.optimize import ResearchCancelled
from fxlab.research.walkforward import WalkForwardError
from fxlab.services.ea_tests import EaTestError
from fxlab.services.market_data import MarketDataError
from fxlab.services.market_terms import ResearchInputError
from fxlab.services.registry import RegistryError
from fxlab.services.research import ResearchError
from fxlab.services.settings import SettingsError
from fxlab.services.strategy_parity import StrategyParityError
from fxlab.services.tracking import TrackingError

log = logging.getLogger(__name__)

# Errors a service raises on purpose: shown to the person as they are, without a traceback.
EXPECTED_ERRORS: tuple[type[Exception], ...] = (
    GatewayError,
    MarketDataError,
    StrategyParityError,
    ResearchError,
    ResearchInputError,
    ResearchCancelled,
    WalkForwardError,
    RegistryError,
    TransitionError,
    ExportError,
    EaTestError,
    TrackingError,
    SettingsError,
)


class JobControl:
    """Handed to the job function; safe to call from the worker thread."""

    def __init__(self, signals: _JobSignals) -> None:
        self._signals = signals
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def progress(self, done: int, total: int) -> None:
        self._signals.progress.emit(done, total)

    def partial(self, value: object) -> None:
        """A result before the end (e.g. one tracking run of a watch)."""
        self._signals.partial.emit(value)


class _JobSignals(QObject):
    progress = Signal(int, int)
    partial = Signal(object)
    finished = Signal(object)
    failed = Signal(str)


@dataclass(eq=False)
class Job:
    id: int
    name: str
    key: str | None
    started_at: datetime
    control: JobControl
    signals: _JobSignals = field(repr=False)
    progress: tuple[int, int] | None = None


class _Runnable(QRunnable):
    def __init__(self, job: Job, fn: Callable[[JobControl], Any]) -> None:
        super().__init__()
        self._job = job
        self._fn = fn

    def run(self) -> None:
        try:
            result = self._fn(self._job.control)
        except EXPECTED_ERRORS as exc:
            self._job.signals.failed.emit(str(exc) or type(exc).__name__)
        except Exception as exc:
            log.exception("job failed", extra={"job": self._job.name})
            self._job.signals.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self._job.signals.finished.emit(result)


class JobRunner(QObject):
    """Starts jobs on a thread pool and keeps the list of running ones (dashboard, FR-90)."""

    changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._jobs: dict[int, Job] = {}
        self._ids = itertools.count(1)

    def running(self) -> list[Job]:
        return list(self._jobs.values())

    def is_running(self, key: str) -> bool:
        return any(job.key == key for job in self._jobs.values())

    def submit(  # noqa: PLR0913 - one job and its callbacks
        self,
        name: str,
        fn: Callable[[JobControl], Any],
        *,
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        on_progress: Callable[[int, int], None] | None = None,
        on_partial: Callable[[Any], None] | None = None,
        key: str | None = None,
    ) -> Job | None:
        """Start ``fn`` on a worker thread; None if a job with the same ``key`` is running."""
        if key is not None and self.is_running(key):
            return None
        signals = _JobSignals(self)
        job = Job(next(self._ids), name, key, datetime.now(UTC), JobControl(signals), signals)

        def progress(done: int, total: int) -> None:
            job.progress = (done, total)
            if on_progress is not None:
                on_progress(done, total)

        def finished(result: object) -> None:
            self._end(job)
            if on_done is not None:
                on_done(result)

        def failed(message: str) -> None:
            self._end(job)
            if on_error is not None:
                on_error(message)

        signals.progress.connect(progress)
        if on_partial is not None:
            signals.partial.connect(on_partial)
        signals.finished.connect(finished)
        signals.failed.connect(failed)
        self._jobs[job.id] = job
        self.changed.emit()
        self._pool.start(_Runnable(job, fn))
        log.info("job started", extra={"job": name})
        return job

    def _end(self, job: Job) -> None:
        self._jobs.pop(job.id, None)
        job.signals.deleteLater()
        self.changed.emit()
        log.info("job ended", extra={"job": job.name})

    def cancel_all(self) -> None:
        for job in self._jobs.values():
            job.control.cancel()

    def wait(self, timeout_ms: int = -1) -> bool:
        """Block until every worker thread is idle (used when the window closes)."""
        return self._pool.waitForDone(timeout_ms)
