"""``fxlab-ui`` desktop entry point. The settings file comes from $FXLAB_CONFIG, else defaults."""

from __future__ import annotations

import multiprocessing
import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from fxlab import bootstrap
from fxlab.config import ConfigError
from fxlab.ui.main_window import WINDOW_TITLE, MainWindow


def main() -> int:
    multiprocessing.freeze_support()  # research worker processes in the packaged app (M10)
    app = QApplication(sys.argv)
    app.setApplicationName(WINDOW_TITLE)
    try:
        ctx = bootstrap.start()
    except ConfigError as exc:
        QMessageBox.critical(None, WINDOW_TITLE, str(exc))
        return 2
    try:
        window = MainWindow(ctx)
        window.show()
        return app.exec()
    finally:
        ctx.close()


if __name__ == "__main__":
    sys.exit(main())
