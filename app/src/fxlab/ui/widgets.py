"""Shared widgets, formatting and dialogs of the desktop UI.

Times are stored in UTC and shown in the computer's time zone (NFR-11). Dialogs go through
the module-level ``ask_*``/``show_*`` functions so that tests can answer them.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd
from PySide6.QtCore import QSortFilterProxyModel, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QTableView,
    QVBoxLayout,
    QWidget,
)

KEY_ROLE = Qt.ItemDataRole.UserRole + 1  # the object a table row stands for
SORT_ROLE = Qt.ItemDataRole.UserRole + 2


# ---------------------------------------------------------------------- formatting


def local_time(value: Any, *, seconds: bool = False) -> str:
    """A UTC time in the local time zone; '-' when missing."""
    if value is None or value is pd.NaT or (isinstance(value, float) and math.isnan(value)):
        return "-"
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if isinstance(value, pd.Timestamp):
        value = value.to_pydatetime()
    if not isinstance(value, datetime):
        return str(value)
    return value.astimezone().strftime("%Y-%m-%d %H:%M:%S" if seconds else "%Y-%m-%d %H:%M")


def local_day(value: Any) -> str:
    return local_time(value)[:10]


def number(value: Any, digits: int = 2, *, pct: bool = False) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool) or not isinstance(value, int | float):
        return str(value)
    if math.isnan(value):
        return "-"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    return f"{value * 100:.{digits}f}%" if pct else f"{value:.{digits}f}"


@dataclass(frozen=True, slots=True)
class Cell:
    """A table cell whose sort value differs from its text (e.g. a formatted number)."""

    text: str
    sort: Any


def num(value: Any, digits: int = 2, *, pct: bool = False) -> Cell:
    """A formatted number that sorts by value; missing values sort first."""
    finite = isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
    return Cell(number(value, digits, pct=pct), float(value) if finite else -math.inf)


def params_text(params: Mapping[str, float] | None) -> str:
    if not params:
        return "-"
    return " ".join(f"{k}={v:g}" for k, v in params.items())


# ---------------------------------------------------------------------- tables


class DataTable(QTableView):
    """Read-only sortable table. Each row can carry a key object (``selected_key``)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._model = QStandardItemModel(self)
        self._proxy = QSortFilterProxyModel(self)
        self._proxy.setSourceModel(self._model)
        self._proxy.setSortRole(SORT_ROLE)
        self.setModel(self._proxy)
        # rows stay in the order given until the person sorts by clicking a header
        self.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.setSortingEnabled(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.horizontalHeader().setStretchLastSection(True)

    def set_rows(
        self,
        headers: Sequence[str],
        rows: Sequence[Sequence[Any]],
        keys: Sequence[Any] | None = None,
    ) -> None:
        """Replace the content; keeps the selected key selected when it is still there."""
        selected = self.selected_key()
        self.setSortingEnabled(False)
        self._model.clear()
        self._model.setHorizontalHeaderLabels(list(headers))
        for i, row in enumerate(rows):
            items = []
            for value in row:
                text = value.text if isinstance(value, Cell) else value
                item = QStandardItem("-" if text is None else str(text))
                item.setData(_sort_value(value), SORT_ROLE)
                if isinstance(_sort_value(value), float | int):
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                items.append(item)
            if keys is not None and items:
                items[0].setData(keys[i], KEY_ROLE)
            self._model.appendRow(items)
        self.setSortingEnabled(True)
        self.resizeColumnsToContents()
        if selected is not None:
            self.select_key(selected)

    def row_count(self) -> int:
        return self._model.rowCount()

    def cell(self, row: int, column: int) -> str:
        """Text in the given view row and column (sorted order)."""
        return str(self._proxy.index(row, column).data())

    def selected_key(self) -> Any:
        rows = self.selectionModel().selectedRows() if self.selectionModel() else []
        if not rows:
            return None
        return self._proxy.index(rows[0].row(), 0).data(KEY_ROLE)

    def select_key(self, key: Any) -> bool:
        for row in range(self._proxy.rowCount()):
            if self._proxy.index(row, 0).data(KEY_ROLE) == key:
                self.selectRow(row)
                return True
        return False


def _sort_value(value: Any) -> Any:
    if isinstance(value, Cell):
        return value.sort
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int | float):
        return value
    return "" if value is None else str(value)


def frame_rows(frame: pd.DataFrame, formats: Mapping[str, Callable[[Any], Any]]) -> list[list[Any]]:
    """Rows of ``frame`` for the given columns, each through its formatter."""
    return [[fmt(record.get(col)) for col, fmt in formats.items()] for record in _records(frame)]


def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return [{str(k): v for k, v in r.items()} for r in frame.to_dict("records")]


def rows_label(rows: Mapping[str, str]) -> QLabel:
    """A two-column key/value block as one rich-text label."""
    label = QLabel(rows_html(rows))
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setWordWrap(True)
    return label


def rows_html(rows: Mapping[str, str]) -> str:
    cells = "".join(
        f"<tr><td style='padding-right:12px'><b>{_escape(k)}</b></td><td>{_escape(v)}</td></tr>"
        for k, v in rows.items()
    )
    return f"<table>{cells}</table>"


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------------- dialogs


class ReasonDialog(QDialog):
    """Asks for a reason; with ``confirm_text`` the person must also type that text (FR-72)."""

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        summary: str,
        *,
        confirm_text: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        text = QLabel(summary)
        text.setWordWrap(True)
        text.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(text)
        form = QFormLayout()
        self.reason = QPlainTextEdit()
        self.reason.setPlaceholderText("Why (stored in the audit log)")
        self.reason.setFixedHeight(80)
        form.addRow("Reason", self.reason)
        self._confirm_text = confirm_text
        self.confirm = QLineEdit()
        if confirm_text is not None:
            self.confirm.setPlaceholderText(confirm_text)
            form.addRow(f"Type {confirm_text} to confirm", self.confirm)
        layout.addLayout(form)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.reason.textChanged.connect(self._update)
        self.confirm.textChanged.connect(self._update)
        self._update()

    def _update(self) -> None:
        ok = bool(self.reason.toPlainText().strip())
        if self._confirm_text is not None:
            ok = ok and self.confirm.text().strip() == self._confirm_text
        button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        button.setEnabled(ok)

    def value(self) -> str:
        return self.reason.toPlainText().strip()


def ask_reason(
    parent: QWidget | None, title: str, summary: str, *, confirm_text: str | None = None
) -> str | None:
    """The reason the person typed, or None if they cancelled."""
    dialog = ReasonDialog(parent, title, summary, confirm_text=confirm_text)
    return dialog.value() if dialog.exec() == QDialog.DialogCode.Accepted else None


def ask_confirm(parent: QWidget | None, title: str, text: str) -> bool:
    answer = QMessageBox.question(
        parent,
        title,
        text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return answer == QMessageBox.StandardButton.Yes


def show_error(parent: QWidget | None, title: str, text: str) -> None:
    QMessageBox.warning(parent, title, text)


def show_info(parent: QWidget | None, title: str, text: str) -> None:
    QMessageBox.information(parent, title, text)
