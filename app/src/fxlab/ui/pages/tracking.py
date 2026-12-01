"""Tracking (FR-95): runs, paper trades against the OOS expectation, EA reconciliation, alerts.

Alerts only suggest an action (FR-54); nothing here changes a version, an EA or the terminal.
"""

from __future__ import annotations

import time

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from fxlab import bootstrap
from fxlab.registry.lifecycle import State
from fxlab.services.tracking import RunReport, VersionStatus
from fxlab.ui import widgets
from fxlab.ui.jobs import Job, JobControl
from fxlab.ui.pages.base import Page
from fxlab.ui.session import CHANNEL, Session
from fxlab.ui.trades import show_trades
from fxlab.ui.widgets import DataTable, local_time, num, number

WATCH_KEY = "tracking-watch"
RUN_KEY = "tracking-run"


def _band(low: float, high: float) -> str:
    return f"[{number(low, 3)}, {number(high, 3)}]"


def report_rows(s: VersionStatus) -> dict[str, str]:
    rec, exp = s.reconciliation, s.expected
    return {
        "version": f"#{s.version.id} {s.version.strategy_id} {s.version.semver} "
        f"({s.version.state})",
        "tracked since": local_time(s.tracked.started_at),
        "EA journal": f"fxapp/journal/{s.tracked.journal_stem}.csv",
        "paper trades": f"{s.paper_trades} closed" + (", 1 open" if s.open_trade else ""),
        "expectancy R": number(s.record.expectancy_r, 3)
        + (f"  OOS band {_band(exp.expectancy_r.low, exp.expectancy_r.high)}" if exp else ""),
        "win rate": number(s.record.win_rate)
        + (f"  OOS band {_band(exp.win_rate.low, exp.win_rate.high)}" if exp else ""),
        "max drawdown %": number(s.record.max_drawdown_pct, 1)
        + (f"  Monte Carlo limit {number(exp.max_drawdown_pct, 1)}" if exp else ""),
        "EA journal since": local_time(rec.since) if rec.since else "no journal yet",
        "reconciliation": f"{rec.matched} matched, {rec.paper_only} not traded by the EA, "
        f"{rec.ea_only} EA-only, {rec.exit_mismatches} exits differ",
        "entry diff / slippage": f"{number(rec.mean_entry_diff_points, 1)} / "
        f"{number(rec.mean_slippage_points, 1)} points (positive = EA worse)",
    }


class TrackingPage(Page):
    title = "Tracking"

    def __init__(self, session: Session, parent: QWidget | None = None) -> None:
        super().__init__(session, parent)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.update_bars = QCheckBox("Update bars from MT5 first")
        self.update_bars.setChecked(session.ctx.settings.tracking.update_bars)
        self.run_button = QPushButton("Run now")
        self.run_button.clicked.connect(self.run_now)
        self.watch_button = QPushButton("Start watch (after every H1 close)")
        self.watch_button.setCheckable(True)
        self.watch_button.toggled.connect(self._watch_toggled)
        controls.addWidget(self.update_bars)
        controls.addWidget(self.run_button)
        controls.addWidget(self.watch_button)
        controls.addSpacing(24)
        self.add_combo = QComboBox()
        self.add_button = QPushButton("Track version ...")
        self.add_button.clicked.connect(self.add_version)
        controls.addWidget(self.add_combo)
        controls.addWidget(self.add_button)
        controls.addStretch(1)
        layout.addLayout(controls)

        splitter = QSplitter(Qt.Orientation.Vertical)
        top = QSplitter(Qt.Orientation.Horizontal)
        runs_box = QGroupBox("Recent runs")
        runs_layout = QVBoxLayout(runs_box)
        self.runs_table = DataTable()
        runs_layout.addWidget(self.runs_table)
        top.addWidget(runs_box)
        tracked_box = QGroupBox("Tracked versions (select one to load its report)")
        tracked_layout = QVBoxLayout(tracked_box)
        self.tracked_table = DataTable()
        self.tracked_table.clicked.connect(lambda _index: self.load_report())
        tracked_layout.addWidget(self.tracked_table)
        top.addWidget(tracked_box)
        splitter.addWidget(top)

        self.tabs = QTabWidget()
        self.report = QLabel("Select a tracked version.")
        self.report.setWordWrap(True)
        self.report.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.tabs.addTab(self.report, "Paper vs expectation")
        self.reconciliation_table = DataTable()
        self.tabs.addTab(self.reconciliation_table, "EA reconciliation")
        self.paper_table = DataTable()
        self.tabs.addTab(self.paper_table, "Paper trades")
        splitter.addWidget(self.tabs)

        alerts_box = QGroupBox("Alerts (suggestions only, FR-54)")
        alerts_layout = QVBoxLayout(alerts_box)
        alert_controls = QHBoxLayout()
        self.show_all = QCheckBox("Include acknowledged")
        self.show_all.toggled.connect(lambda _on: self._show_alerts())
        self.ack_button = QPushButton("Acknowledge selected")
        self.ack_button.clicked.connect(self.acknowledge)
        alert_controls.addWidget(self.show_all)
        alert_controls.addWidget(self.ack_button)
        alert_controls.addStretch(1)
        alerts_layout.addLayout(alert_controls)
        self.alerts_table = DataTable()
        alerts_layout.addWidget(self.alerts_table)
        splitter.addWidget(alerts_box)
        layout.addWidget(splitter, 1)
        self._watch: Job | None = None

    # ------------------------------------------------------------------ reads

    def refresh(self) -> None:
        service = bootstrap.tracking_service(self.session.ctx)
        self.runs_table.set_rows(
            ("run", "started (local)", "finished (local)", "status", "error"),
            [(r.id, local_time(r.started_at), local_time(r.finished_at), r.status, r.error or "-")
             for r in service.runs(20)],
        )  # fmt: skip
        tracked = service.tracked()
        self.tracked_table.set_rows(
            ("version", "state", "since (local)", "EA journal", "added by"),
            [(f"#{v.id} {v.strategy_id} {v.semver}", str(v.state), local_time(t.started_at),
              f"{t.journal_stem}.csv", t.added_by + (f" ({t.reason})" if t.reason else ""))
             for v, t in tracked],
            keys=[v.id for v, _ in tracked],
        )  # fmt: skip
        tracked_ids = {v.id for v, _ in tracked}
        self.add_combo.clear()
        for v in bootstrap.registry_service(self.session.ctx).versions():
            if v.id not in tracked_ids and v.state is not State.RETIRED:
                self.add_combo.addItem(f"#{v.id} {v.strategy_id} {v.semver} ({v.state})", v.id)
        self.add_button.setEnabled(self.add_combo.count() > 0)
        self._show_alerts()

    def _show_alerts(self) -> None:
        alerts = bootstrap.tracking_service(self.session.ctx).alerts(
            open_only=not self.show_all.isChecked()
        )
        self.alerts_table.set_rows(
            ("id", "created (local)", "severity", "kind", "message", "suggestion", "acknowledged"),
            [(a.id, local_time(a.created_at), a.severity, a.kind, a.message, a.suggestion,
              f"{a.acknowledged_by} {local_time(a.acknowledged_at)}" if a.acknowledged_at else "-")
             for a in alerts],
            keys=[a.id for a in alerts],
        )  # fmt: skip

    def load_report(self) -> None:
        version_id = self.tracked_table.selected_key()
        if version_id is None:
            return
        ctx = self.session.ctx

        def job(_control: JobControl) -> tuple[VersionStatus, pd.DataFrame]:
            service = bootstrap.tracking_service(ctx)
            return service.status(version_id), service.paper(version_id)

        self.report.setText("Loading ...")
        self.run(f"Tracking report #{version_id}", job, self._show_report, key="tracking-report",
                 changes_data=False)  # fmt: skip

    def _show_report(self, result: tuple[VersionStatus, pd.DataFrame]) -> None:
        status, paper = result
        self.report.setText(widgets.rows_html(report_rows(status)))
        trades = status.reconciliation.trades
        rows = []
        for r in trades.to_dict("records"):
            reason = r.get("exit_reason")
            rows.append(
                (local_time(r.get("entry_bar")), "buy" if int(r["direction"]) > 0 else "sell",
                 r.get("status"), num(r.get("entry_price"), 5), num(r.get("ea_entry"), 5),
                 num(r.get("entry_diff_points"), 1), num(r.get("slippage_points"), 1),
                 reason if isinstance(reason, str) else "open")
            )  # fmt: skip
        self.reconciliation_table.set_rows(
            ("entry bar (local)", "dir", "status", "paper", "EA", "diff pt", "slip pt", "exit"),
            rows,
        )
        show_trades(self.paper_table, paper)

    # ------------------------------------------------------------------ actions

    def run_now(self) -> None:
        ctx = self.session.ctx
        update = self.update_bars.isChecked()

        def job(_control: JobControl) -> RunReport:
            return bootstrap.tracking_service(ctx).run(update=update)

        self.run("Tracking run", job, self._run_done, key=RUN_KEY)

    def _run_done(self, report: RunReport) -> None:
        self.session.notify(f"tracking run #{report.run_id}: {'ok' if report.ok else 'FAILED'}")

    def start_watch(self) -> None:
        if not self.watch_button.isChecked():
            self.watch_button.setChecked(True)  # starts through _watch_toggled

    def _watch_toggled(self, on: bool) -> None:
        if on and self._watch is None:
            ctx = self.session.ctx
            update = self.update_bars.isChecked()

            def job(control: JobControl) -> None:
                bootstrap.tracking_service(ctx).watch(
                    should_stop=control.cancelled,
                    sleep=time.sleep,
                    on_run=control.partial,
                    update=update,
                )

            def partial(report: RunReport) -> None:
                self._run_done(report)
                self.session.data_changed.emit()

            self._watch = self.run(
                "Tracking watch",
                job,
                lambda _r: self._watch_ended(),
                key=WATCH_KEY,
                on_partial=partial,
                on_error=lambda _m: self._watch_ended(),
            )
            if self._watch is None:
                self.watch_button.setChecked(False)
            else:
                self.watch_button.setText("Stop watch")
        elif not on and self._watch is not None:
            self._watch.control.cancel()
            self.watch_button.setEnabled(False)  # until the current pass ends

    def _watch_ended(self) -> None:
        self._watch = None
        self.watch_button.blockSignals(True)
        self.watch_button.setChecked(False)
        self.watch_button.blockSignals(False)
        self.watch_button.setEnabled(True)
        self.watch_button.setText("Start watch (after every H1 close)")

    def add_version(self) -> None:
        version_id = self.add_combo.currentData()
        if version_id is None:
            return
        reason = widgets.ask_reason(
            self,
            "Track version",
            f"Track version #{version_id} in shadow mode (paper trades only; its state does "
            "not change).",
        )
        if reason is None:
            return
        self.attempt(
            "Track version",
            lambda: bootstrap.tracking_service(self.session.ctx).add(
                version_id, actor=self.session.actor, reason=reason, channel=CHANNEL
            ),
        )

    def acknowledge(self) -> None:
        alert_id = self.alerts_table.selected_key()
        if alert_id is None:
            return
        self.attempt(
            "Acknowledge alert",
            lambda: bootstrap.tracking_service(self.session.ctx).acknowledge(
                alert_id, actor=self.session.actor
            ),
        )
