"""Main window: a screen list on the left, the screens on the right (section 5.11)."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QStackedWidget,
    QWidget,
)

from fxlab.bootstrap import AppContext
from fxlab.ui import widgets
from fxlab.ui.pages.base import Page
from fxlab.ui.pages.dashboard import DashboardPage
from fxlab.ui.pages.data import DataPage
from fxlab.ui.pages.registry import RegistryPage
from fxlab.ui.pages.research import ResearchPage
from fxlab.ui.pages.screening import ScreeningPage
from fxlab.ui.pages.settings import SettingsPage
from fxlab.ui.pages.tracking import TrackingPage
from fxlab.ui.session import Session

WINDOW_TITLE = "FX Lab"
CLOSE_WAIT_MS = 30_000  # a running pass gets this long to stop when the window closes


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = Session(ctx, self)
        self.setWindowTitle(f"{WINDOW_TITLE} {ctx.code_version}")
        self.resize(1400, 860)

        self.nav = QListWidget()
        self.nav.setFixedWidth(170)
        self.stack = QStackedWidget()
        self.dashboard = DashboardPage(self.session)
        self.data = DataPage(self.session)
        self.screening = ScreeningPage(self.session)
        self.research = ResearchPage(self.session)
        self.registry = RegistryPage(self.session)
        self.tracking = TrackingPage(self.session)
        self.settings = SettingsPage(self.session)
        self.pages: list[Page] = [
            self.dashboard,
            self.data,
            self.screening,
            self.research,
            self.registry,
            self.tracking,
            self.settings,
        ]
        for page in self.pages:
            self.nav.addItem(page.title)
            self.stack.addWidget(page)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.addWidget(self.nav)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.jobs_label = QLabel()
        self.statusBar().addPermanentWidget(self.jobs_label)
        self.statusBar().addPermanentWidget(QLabel(f"Data: {ctx.settings.paths.data_dir}"))
        self.session.message.connect(lambda text: self.statusBar().showMessage(text, 10_000))
        self.session.jobs.changed.connect(self._jobs_changed)
        self._jobs_changed()
        QTimer.singleShot(0, self._on_start)

    def show_page(self, page: Page) -> None:
        self.nav.setCurrentRow(self.pages.index(page))

    def _on_start(self) -> None:
        self.dashboard.check_mt5()
        if self.session.ctx.settings.tracking.watch_on_start:
            self.tracking.start_watch()

    def _jobs_changed(self) -> None:
        count = len(self.session.jobs.running())
        self.jobs_label.setText(f"{count} job(s) running" if count else "idle")

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        jobs = self.session.jobs.running()
        if jobs and not widgets.ask_confirm(
            self,
            WINDOW_TITLE,
            "Still running: "
            + ", ".join(j.name for j in jobs)
            + ".\n\nStop them and quit? A study is marked cancelled; a Strategy Tester run "
            "keeps the terminal busy until it ends.",
        ):
            event.ignore()
            return
        self.session.jobs.cancel_all()
        self.session.jobs.wait(CLOSE_WAIT_MS)
        event.accept()
