"""Main window. Empty at M0; screens are added in M9."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QMainWindow, QWidget

from fxlab.bootstrap import AppContext

WINDOW_TITLE = "FX Lab"


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{WINDOW_TITLE} {ctx.code_version}")
        self.resize(1280, 800)
        self.statusBar().addPermanentWidget(QLabel(f"Data: {ctx.settings.paths.data_dir}"))
