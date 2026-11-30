from __future__ import annotations

from pathlib import Path

from pytestqt.qtbot import QtBot

from fxlab import bootstrap
from fxlab.ui.main_window import WINDOW_TITLE, MainWindow


def test_main_window_starts_empty(qtbot: QtBot, config_file: Path) -> None:
    ctx = bootstrap.start(config_file)
    try:
        window = MainWindow(ctx)
        qtbot.addWidget(window)
        window.show()
        qtbot.waitExposed(window)
        assert window.windowTitle().startswith(WINDOW_TITLE)
    finally:
        ctx.close()
