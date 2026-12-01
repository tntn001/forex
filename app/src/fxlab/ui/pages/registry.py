"""Registry (FR-94): versions, gates, lifecycle steps with reasons, rollback, export, audit.

Approved and Live are reached only here (FR-72): the person reviews the newest gate results,
types a reason and the confirmation text, and the audit log keeps the metrics they saw.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from fxlab import bootstrap
from fxlab.export.package import Mode
from fxlab.registry.gates import GateResult
from fxlab.registry.lifecycle import NEXT, Gate, State, is_human_only
from fxlab.registry.versions import StrategyVersion
from fxlab.services.registry import ExportResult, RegistryError, StoredGate
from fxlab.ui import widgets
from fxlab.ui.jobs import JobControl
from fxlab.ui.pages.base import Page
from fxlab.ui.session import CHANNEL, Session
from fxlab.ui.widgets import DataTable, local_time, params_text

GATES = (Gate.G1, Gate.G2, Gate.G3, Gate.G4, Gate.G5)


def _qdate(value: date) -> QDate:
    return QDate(value.year, value.month, value.day)


def _pydate(value: QDate) -> date:
    return date(value.year(), value.month(), value.day())


class ParityDialog(QDialog):
    """G-4 options: launch the Strategy Tester or reuse the last EA export; the period."""

    def __init__(self, parent: QWidget | None, period: tuple[date, date]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Evaluate G-4 (MT5 parity)")
        form = QFormLayout(self)
        note = QLabel(
            "Launching runs the EA in the MT5 Strategy Tester. Close MT5 first: the tester "
            "shuts the terminal down when it is done. Default period: the two years before "
            "the holdout (never the holdout itself)."
        )
        note.setWordWrap(True)
        form.addRow(note)
        self.reuse = QCheckBox("Compare the last EA export, do not launch the tester")
        form.addRow(self.reuse)
        self.start = QDateEdit(_qdate(period[0]))
        self.end = QDateEdit(_qdate(period[1]))
        for edit in (self.start, self.end):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("yyyy-MM-dd")
        form.addRow("First day (server time)", self.start)
        form.addRow("End day, exclusive", self.end)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def period(self) -> tuple[date, date]:
        return _pydate(self.start.date()), _pydate(self.end.date())


class ExportDialog(QDialog):
    """FR-80..FR-83: mode, account number, and whether to deploy to MT5 Common/Files."""

    def __init__(self, parent: QWidget | None, version: StrategyVersion) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Export version #{version.id}")
        form = QFormLayout(self)
        self.mode = QComboBox()
        for mode in Mode:
            self.mode.addItem(mode.value, mode.value)
        self.account = QSpinBox()
        self.account.setRange(0, 2_000_000_000)
        self.account.setSpecialValueText("none")
        self.deploy = QCheckBox("Also copy the .cfg to MT5 Common/Files/fxapp/strategies")
        note = QLabel(
            "Live configurations need an Approved version and an account number (FR-81). "
            "The app never attaches the EA to a chart: that stays a manual step (FR-83)."
        )
        note.setWordWrap(True)
        form.addRow(note)
        form.addRow("Mode", self.mode)
        form.addRow("Account number", self.account)
        form.addRow(self.deploy)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self) -> tuple[Mode, int | None, bool]:
        mode = Mode(self.mode.currentData())  # Qt hands enum data back as str
        return mode, self.account.value() or None, self.deploy.isChecked()


def _latest(results: list[StoredGate]) -> dict[Gate, StoredGate]:
    latest: dict[Gate, StoredGate] = {}
    for r in results:
        latest[r.gate] = r
    return latest


def gate_summary(results: list[StoredGate]) -> str:
    latest = _latest(results)
    return " ".join(
        f"{g.value} {'pass' if latest[g].passed else 'FAIL'}" for g in GATES if g in latest
    )


def sign_off_html(version: StrategyVersion, target: State, results: list[StoredGate]) -> str:
    """What the person reviews before a human-only step (FR-72)."""
    lines = [
        f"<p><b>{version.state} &rarr; {target}</b> for version #{version.id} "
        f"{version.strategy_id} {version.semver}<br>parameters: {params_text(version.params)}</p>",
        "<p>Newest gate results:</p><ul>",
    ]
    for gate, r in sorted(_latest(results).items()):
        verdict = "PASS" if r.passed else "FAIL"
        if r.override_reason:
            verdict += f" (accepted: {r.override_reason})"
        checks = "; ".join(
            f"{c['name']} {_value(c['value'])} (needs {c['limit']})" for c in r.checks
        )
        lines.append(
            f"<li><b>{gate.value} {verdict}</b> {local_time(r.evaluated_at)}: {checks}</li>"
        )
    lines.append("</ul>")
    if target is State.LIVE:
        lines.append(
            "<p>Live means real money. After this step export a <i>live</i> configuration for "
            "the account and attach the EA to the chart yourself (FR-83).</p>"
        )
    return "".join(lines)


def _value(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.4g}"
    return "-" if value is None else str(value)


class RegistryPage(Page):
    title = "Registry"

    def __init__(self, session: Session, parent: QWidget | None = None) -> None:
        super().__init__(session, parent)
        layout = QVBoxLayout(self)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        versions_box = QGroupBox("Strategy versions")
        versions_layout = QVBoxLayout(versions_box)
        self.versions_table = DataTable()
        self.versions_table.clicked.connect(lambda _index: self._show_selected())
        versions_layout.addWidget(self.versions_table)
        splitter.addWidget(versions_box)

        detail = QWidget()
        detail_layout = QVBoxLayout(detail)
        self.info = QLabel("Select a version.")
        self.info.setWordWrap(True)
        detail_layout.addWidget(self.info)

        gate_row = QHBoxLayout()
        self.gate_combo = QComboBox()
        for gate in GATES:
            self.gate_combo.addItem(gate.value, gate.value)
        self.evaluate_button = QPushButton("Evaluate gate")
        self.evaluate_button.clicked.connect(self.evaluate_gate)
        self.accept_button = QPushButton("Accept failed G-4 ...")
        self.accept_button.clicked.connect(self.accept_gate)
        gate_row.addWidget(self.gate_combo)
        gate_row.addWidget(self.evaluate_button)
        gate_row.addWidget(self.accept_button)
        gate_row.addStretch(1)
        detail_layout.addLayout(gate_row)

        state_row = QHBoxLayout()
        self.promote_button = QPushButton("Promote")
        self.promote_button.clicked.connect(self.promote)
        self.suspend_button = QPushButton("Suspend ...")
        self.suspend_button.clicked.connect(lambda: self.change_state(State.SUSPENDED))
        self.rollback_button = QPushButton("Reactivate (rollback) ...")
        self.rollback_button.clicked.connect(self.rollback)
        self.retire_button = QPushButton("Retire ...")
        self.retire_button.clicked.connect(lambda: self.change_state(State.RETIRED))
        self.export_button = QPushButton("Export ...")
        self.export_button.clicked.connect(self.export)
        for button in (
            self.promote_button,
            self.suspend_button,
            self.rollback_button,
            self.retire_button,
            self.export_button,
        ):
            state_row.addWidget(button)
        state_row.addStretch(1)
        detail_layout.addLayout(state_row)

        lower = QSplitter(Qt.Orientation.Vertical)
        gates_box = QGroupBox("Gate results (newest last)")
        gates_layout = QVBoxLayout(gates_box)
        self.gates_table = DataTable()
        self.gates_table.clicked.connect(lambda _index: self._show_checks())
        gates_layout.addWidget(self.gates_table)
        lower.addWidget(gates_box)
        checks_box = QGroupBox("Checks of the selected result")
        checks_layout = QVBoxLayout(checks_box)
        self.checks_table = DataTable()
        checks_layout.addWidget(self.checks_table)
        lower.addWidget(checks_box)
        audit_box = QGroupBox("Audit log (append-only)")
        audit_layout = QVBoxLayout(audit_box)
        self.audit_all = QCheckBox("All entries (not only this version)")
        self.audit_all.toggled.connect(lambda _on: self._show_audit())
        audit_layout.addWidget(self.audit_all)
        self.audit_table = DataTable()
        audit_layout.addWidget(self.audit_table)
        lower.addWidget(audit_box)
        detail_layout.addWidget(lower, 1)
        splitter.addWidget(detail)
        splitter.setSizes([560, 840])
        layout.addWidget(splitter)
        self._versions: dict[int, StrategyVersion] = {}
        self._results: list[StoredGate] = []

    # ------------------------------------------------------------------ reads

    def refresh(self) -> None:
        service = bootstrap.registry_service(self.session.ctx)
        versions = service.versions()
        self._versions = {v.id: v for v in versions}
        self.versions_table.set_rows(
            ("id", "strategy", "version", "state", "gates", "created (local)"),
            [(v.id, v.strategy_id, v.semver, str(v.state), gate_summary(service.gate_results(v.id)),
              local_time(v.created_at)) for v in versions],
            keys=[v.id for v in versions],
        )  # fmt: skip
        self._show_selected()

    def selected(self) -> StrategyVersion | None:
        return self._versions.get(self.versions_table.selected_key())

    def _show_selected(self) -> None:
        v = self.selected()
        service = bootstrap.registry_service(self.session.ctx)
        self._results = [] if v is None else service.gate_results(v.id)
        self._update_buttons(v)
        if v is None:
            self.info.setText("Select a version.")
        else:
            self.info.setText(
                widgets.rows_html(
                    {
                        "version": f"#{v.id} {v.strategy_id} {v.semver} ({v.state})",
                        "parameters": params_text(v.params),
                        "config hash": v.config_hash,
                        "study / snapshot": f"#{v.study_id} / #{v.snapshot_id}",
                        "code / EA min": f"{v.code_version} / {v.ea_min_version}",
                    }
                )
            )
        self.gates_table.set_rows(
            ("gate", "result", "evaluated (local)", "by", "accepted because"),
            [(r.gate.value, "PASS" if r.passed else "FAIL", local_time(r.evaluated_at), r.actor,
              r.override_reason or "-") for r in self._results],
            keys=list(range(len(self._results))),
        )  # fmt: skip
        self._show_checks()
        self._show_audit()

    def _update_buttons(self, v: StrategyVersion | None) -> None:
        state = v.state if v else None
        target = NEXT.get(state) if state else None
        self.promote_button.setEnabled(target is not None)
        self.promote_button.setText(f"Promote to {target} ..." if target else "Promote")
        self.evaluate_button.setEnabled(v is not None and state is not State.RETIRED)
        latest = _latest(self._results).get(Gate.G4)
        self.accept_button.setEnabled(latest is not None and not latest.passed)
        self.suspend_button.setEnabled(state is State.LIVE)
        self.rollback_button.setEnabled(state is State.SUSPENDED)
        self.retire_button.setEnabled(state not in (None, State.LIVE, State.RETIRED))
        self.export_button.setEnabled(v is not None and state is not State.RETIRED)

    def _show_checks(self) -> None:
        index = self.gates_table.selected_key()
        checks = self._results[index].checks if index is not None else []
        self.checks_table.set_rows(
            ("check", "value", "needs", "result"),
            [(c["name"], _value(c["value"]), c["limit"], "ok" if c["ok"] else "FAIL")
             for c in checks],
        )  # fmt: skip

    def _show_audit(self) -> None:
        v = self.selected()
        if v is None and not self.audit_all.isChecked():
            entries = []
        else:
            version_id = None if self.audit_all.isChecked() or v is None else v.id
            entries = bootstrap.registry_service(self.session.ctx).audit(version_id)
        self.audit_table.set_rows(
            ("at (local)", "actor", "channel", "action", "version", "reason", "details"),
            [(local_time(e.at, seconds=True), e.actor, str(e.channel), e.action,
              e.version_id if e.version_id is not None else "-", e.reason or "-",
              _details(e.details)) for e in reversed(entries)],
        )  # fmt: skip

    # ------------------------------------------------------------------ gates

    def evaluate_gate(self) -> None:
        v = self.selected()
        if v is None:
            return
        gate = Gate(self.gate_combo.currentData())  # Qt hands enum data back as str
        ctx = self.session.ctx
        launch, period = True, None
        if gate is Gate.G4:
            try:
                default = bootstrap.registry_service(ctx).parity_period(v)
            except RegistryError as exc:
                widgets.show_error(self, "G-4", str(exc))
                return
            dialog = ParityDialog(self, default)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            launch, period = not dialog.reuse.isChecked(), dialog.period()
        actor = self.session.actor

        def job(_control: JobControl) -> GateResult:
            return bootstrap.registry_service(ctx).evaluate(
                v.id, gate, actor=actor, channel=CHANNEL, launch=launch, period=period
            )

        def done(result: GateResult) -> None:
            self.session.notify(
                f"version #{v.id}: {result.gate} {'PASS' if result.passed else 'FAIL'}"
            )

        self.run(f"Gate {gate.value} for version #{v.id}", job, done, key="gate")

    def accept_gate(self) -> None:
        v = self.selected()
        if v is None:
            return
        reason = widgets.ask_reason(
            self,
            "Accept failed G-4",
            f"Accept the newest failed G-4 result of version #{v.id} (accepted tester "
            "limitations). The acceptance and its reason go to the audit log.",
        )
        if reason is None:
            return
        self.attempt(
            "Accept failed G-4",
            lambda: bootstrap.registry_service(self.session.ctx).accept_failed_gate(
                v.id, Gate.G4, actor=self.session.actor, channel=CHANNEL, reason=reason
            ),
        )

    # ------------------------------------------------------------------ lifecycle

    def promote(self) -> None:
        v = self.selected()
        target = NEXT.get(v.state) if v else None
        if v is None or target is None:
            return
        reason: str | None = None
        if is_human_only(target):
            reason = widgets.ask_reason(
                self,
                f"{target}: human sign-off (FR-72)",
                sign_off_html(v, target, self._results),
                confirm_text=f"{target.value.upper()} #{v.id}",
            )
            if reason is None:
                return
        elif not widgets.ask_confirm(
            self, "Promote", f"Promote version #{v.id} from {v.state} to {target}?"
        ):
            return
        self.attempt(
            f"Promote to {target}",
            lambda: bootstrap.registry_service(self.session.ctx).transition(
                v.id, target, actor=self.session.actor, channel=CHANNEL, reason=reason
            ),
        )

    def change_state(self, target: State) -> None:
        v = self.selected()
        if v is None:
            return
        reason = widgets.ask_reason(
            self, f"{target}", f"Move version #{v.id} from {v.state} to {target}."
        )
        if reason is None:
            return
        self.attempt(
            f"{target}",
            lambda: bootstrap.registry_service(self.session.ctx).transition(
                v.id, target, actor=self.session.actor, channel=CHANNEL, reason=reason
            ),
        )

    def rollback(self) -> None:
        """FR-73: make an earlier approved version live again in one step."""
        v = self.selected()
        if v is None:
            return
        reason = widgets.ask_reason(
            self,
            "Reactivate (rollback)",
            sign_off_html(v, State.LIVE, self._results)
            + "<p>Another live version on this symbol is suspended (one live per symbol).</p>",
            confirm_text=f"LIVE #{v.id}",
        )
        if reason is None:
            return
        self.attempt(
            "Rollback",
            lambda: bootstrap.registry_service(self.session.ctx).rollback(
                v.id, actor=self.session.actor, channel=CHANNEL, reason=reason
            ),
        )

    # ------------------------------------------------------------------ export

    def export(self) -> None:
        v = self.selected()
        if v is None:
            return
        dialog = ExportDialog(self, v)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        mode, account, deploy = dialog.values()
        ctx = self.session.ctx
        deploy_dir = ctx.settings.mt5.common_files_dir / "fxapp" / "strategies" if deploy else None
        result: ExportResult | None = self.attempt(
            "Export",
            lambda: bootstrap.registry_service(ctx).export(
                v.id,
                mode=mode,
                account_login=account,
                out_dir=ctx.settings.paths.export_dir,
                actor=self.session.actor,
                channel=CHANNEL,
                deploy_dir=deploy_dir,
            ),
        )
        if result is not None:
            widgets.show_info(
                self,
                "Export",
                f"Package written to {result.folder}\nFiles: {', '.join(result.files)}"
                + (f"\nDeployed to {result.deployed_to}" if result.deployed_to else ""),
            )


def _details(details: dict[str, Any]) -> str:
    shown = {k: v for k, v in details.items() if k != "gates"}
    text = " ".join(f"{k}={v}" for k, v in shown.items())
    if "gates" in details:
        text += " (gate results at sign-off kept)"
    return text or "-"
