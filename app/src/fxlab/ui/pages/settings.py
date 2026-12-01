"""Settings (FR-96): symbols, costs, gate thresholds, tracking schedule, terminal paths.

The form is built from the settings model, validated by it on save, written to the settings
file and recorded in the audit log (NFR-04). A changed data folder applies at the next start.
"""

from __future__ import annotations

import types
import typing
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ValidationError
from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from fxlab import bootstrap
from fxlab.config import Settings, default_config_path
from fxlab.services.settings import SettingsError
from fxlab.ui import widgets
from fxlab.ui.pages.base import Page
from fxlab.ui.session import CHANNEL, Session

SECTIONS = {
    "data": "Data (symbols, history, spreads)",
    "costs": "Costs",
    "gates": "Gate thresholds (section 9)",
    "screening": "Pair screening",
    "tracking": "Tracking schedule",
    "mt5": "MT5 terminal (read-only access)",
    "paths": "Folders",
    "logging": "Logging",
}


def _label(name: str) -> str:
    return name.replace("_", " ")


class FieldEditor:
    """One settings value and its widget."""

    def __init__(self, annotation: Any, value: Any) -> None:
        self.annotation = annotation
        self.optional = False
        origin = typing.get_origin(annotation)
        if origin in (typing.Union, types.UnionType):
            args = [a for a in typing.get_args(annotation) if a is not type(None)]
            self.optional, annotation = True, args[0]
            origin = typing.get_origin(annotation)
        self.kind = annotation
        self.widget: QWidget
        if annotation is bool:
            box = QCheckBox()
            box.setChecked(bool(value))
            self.widget = box
        elif annotation is int:
            spin = QSpinBox()
            spin.setRange(-(2**31), 2**31 - 1)
            spin.setValue(int(value))
            self.widget = spin
        elif annotation is float:
            dspin = QDoubleSpinBox()
            dspin.setDecimals(4)
            dspin.setRange(-1e9, 1e9)
            dspin.setValue(float(value))
            self.widget = dspin
        elif annotation is date:
            edit = QDateEdit(QDate(value.year, value.month, value.day))
            edit.setDisplayFormat("yyyy-MM-dd")
            edit.setCalendarPopup(True)
            self.widget = edit
        elif origin is Literal:
            combo = QComboBox()
            combo.addItems([str(a) for a in typing.get_args(annotation)])
            combo.setCurrentText(str(value))
            self.widget = combo
        elif origin is tuple:
            self.widget = QLineEdit(", ".join(value))
        elif origin is dict:
            self.widget = QLineEdit(", ".join(f"{k}={v:g}" for k, v in value.items()))
        else:  # str and Path
            self.widget = QLineEdit("" if value is None else str(value))

    def value(self) -> Any:  # noqa: PLR0911 - one return per widget kind
        w = self.widget
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, QSpinBox | QDoubleSpinBox):
            return w.value()
        if isinstance(w, QDateEdit):
            d = w.date()
            return date(d.year(), d.month(), d.day())
        if isinstance(w, QComboBox):
            return w.currentText()
        assert isinstance(w, QLineEdit)  # noqa: S101
        text = w.text().strip()
        origin = typing.get_origin(self.kind)
        if origin is tuple:
            return tuple(part.strip().upper() for part in text.split(",") if part.strip())
        if origin is dict:
            pairs = (part.split("=", 1) for part in text.split(",") if "=" in part)
            return {k.strip(): float(v) for k, v in pairs}
        if self.optional and not text:
            return None
        return Path(text) if self.kind is Path else text


class SettingsPage(Page):
    title = "Settings"

    def __init__(self, session: Session, parent: QWidget | None = None) -> None:
        super().__init__(session, parent)
        outer = QVBoxLayout(self)
        self.file_label = QLabel()
        self.file_label.setWordWrap(True)
        outer.addWidget(self.file_label)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._content = QWidget()
        self._form_layout = QVBoxLayout(self._content)
        scroll.setWidget(self._content)
        outer.addWidget(scroll, 1)
        buttons = QHBoxLayout()
        self.save_button = QPushButton("Save")
        self.save_button.clicked.connect(self.save)
        self.reset_button = QPushButton("Discard changes")
        self.reset_button.clicked.connect(self.load)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.reset_button)
        buttons.addStretch(1)
        outer.addLayout(buttons)
        self.editors: dict[str, dict[str, FieldEditor]] = {}
        self.load()

    def target_file(self) -> Path:
        return self.session.ctx.settings.source_file or default_config_path()

    def load(self) -> None:
        settings = self.session.ctx.settings
        self.file_label.setText(
            f"Settings file: {self.target_file()}"
            + ("" if settings.source_file else " (not written yet: built-in defaults apply)")
            + ". Changes are recorded in the audit log. Never enter MT5 passwords (NFR-06)."
        )
        while self._form_layout.count():
            item = self._form_layout.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
        self.editors = {}
        for section, title in SECTIONS.items():
            model: BaseModel = getattr(settings, section)
            box = QGroupBox(title)
            form = QFormLayout(box)
            editors = {}
            for name, info in type(model).model_fields.items():
                editor = FieldEditor(info.annotation, getattr(model, name))
                form.addRow(_label(name), editor.widget)
                editors[name] = editor
            self.editors[section] = editors
            self._form_layout.addWidget(box)
        self._form_layout.addStretch(1)

    def edited(self) -> Settings:
        """The settings as edited; raises ValidationError or ValueError when invalid."""
        current = self.session.ctx.settings
        raw: dict[str, Any] = current.model_dump(exclude={"source_file"})
        for section, editors in self.editors.items():
            raw[section] = {name: e.value() for name, e in editors.items()}
        return Settings.model_validate(raw)

    def save(self) -> None:
        current = self.session.ctx.settings
        try:
            new = self.edited()
        except (ValidationError, ValueError) as exc:
            widgets.show_error(self, "Settings", f"Invalid settings:\n{exc}")
            return
        try:
            saved = bootstrap.settings_service(self.session.ctx).save(
                current, new, self.target_file(), actor=self.session.actor, channel=CHANNEL
            )
        except SettingsError as exc:
            widgets.show_error(self, "Settings", str(exc))
            return
        if saved.paths.data_dir != current.paths.data_dir:
            widgets.show_info(
                self,
                "Settings",
                f"Saved to {saved.source_file}. The new data folder applies after a restart.",
            )
            return
        self.session.use_settings(saved)
        self.load()
        self.session.notify(f"settings saved to {saved.source_file}")
