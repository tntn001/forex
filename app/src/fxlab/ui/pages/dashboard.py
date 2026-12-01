"""Dashboard (FR-90): MT5 connection, running jobs, alerts, Live/Demo versions and their PnL."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fxlab import bootstrap
from fxlab.marketdata.ports import TerminalStatus
from fxlab.registry.lifecycle import State
from fxlab.ui.jobs import JobControl
from fxlab.ui.pages.base import Page
from fxlab.ui.session import Session
from fxlab.ui.widgets import DataTable, local_time, number, rows_html

SHOWN_STATES = (State.LIVE, State.APPROVED, State.DEMO_FORWARD, State.SUSPENDED)


def _terminal_status(ctx: bootstrap.AppContext) -> TerminalStatus:
    service = bootstrap.market_data_service(ctx)
    try:
        return service.terminal_status()
    finally:
        service.close()


class DashboardPage(Page):
    title = "Dashboard"

    def __init__(self, session: Session, parent: QWidget | None = None) -> None:
        super().__init__(session, parent)
        layout = QVBoxLayout(self)

        mt5_box = QGroupBox("MT5 terminal (read-only)")
        mt5_layout = QHBoxLayout(mt5_box)
        self.mt5_label = QLabel("Not checked yet.")
        self.mt5_label.setWordWrap(True)
        self.check_button = QPushButton("Check connection")
        self.check_button.clicked.connect(self.check_mt5)
        mt5_layout.addWidget(self.mt5_label, 1)
        mt5_layout.addWidget(self.check_button)
        layout.addWidget(mt5_box)

        row = QHBoxLayout()
        jobs_box = QGroupBox("Running jobs")
        jobs_layout = QVBoxLayout(jobs_box)
        self.jobs_table = DataTable()
        jobs_layout.addWidget(self.jobs_table)
        row.addWidget(jobs_box, 1)
        tracking_box = QGroupBox("Shadow tracking")
        tracking_layout = QVBoxLayout(tracking_box)
        self.tracking_label = QLabel()
        self.tracking_label.setWordWrap(True)
        tracking_layout.addWidget(self.tracking_label)
        tracking_layout.addStretch(1)
        row.addWidget(tracking_box, 1)
        layout.addLayout(row)

        versions_box = QGroupBox("Live, approved and demo versions (paper record)")
        versions_layout = QVBoxLayout(versions_box)
        self.versions_table = DataTable()
        versions_layout.addWidget(self.versions_table)
        layout.addWidget(versions_box, 1)

        alerts_box = QGroupBox("Open alerts (they only suggest an action, FR-54)")
        alerts_layout = QVBoxLayout(alerts_box)
        self.alerts_table = DataTable()
        alerts_layout.addWidget(self.alerts_table)
        layout.addWidget(alerts_box, 1)

        session.jobs.changed.connect(self._show_jobs)
        self._show_jobs()

    def check_mt5(self) -> None:
        ctx = self.session.ctx

        def job(_control: JobControl) -> TerminalStatus:
            return _terminal_status(ctx)

        self.mt5_label.setText("Checking ...")
        self.run(
            "MT5 connection check",
            job,
            self._show_mt5,
            key="mt5-status",
            on_error=lambda message: self.mt5_label.setText(f"Not connected: {message}"),
            changes_data=False,
            error_dialog=False,
        )

    def _show_mt5(self, status: TerminalStatus) -> None:
        self.mt5_label.setText(
            rows_html(
                {
                    "server": f"{status.server} ({status.company})",
                    "terminal build": str(status.terminal_build),
                    "account": f"{status.account_currency}, 1:{status.leverage}, "
                    f"balance {status.balance:.2f}, {status.margin_mode}",
                    "algo trading": "enabled" if status.algo_trading_enabled else "disabled",
                }
            )
        )

    def _show_jobs(self) -> None:
        self.jobs_table.set_rows(
            ("job", "started (local)", "progress"),
            [
                (
                    job.name,
                    local_time(job.started_at, seconds=True),
                    f"{job.progress[0]}/{job.progress[1]}" if job.progress else "-",
                )
                for job in self.session.jobs.running()
            ],
        )

    def refresh(self) -> None:
        ctx = self.session.ctx
        tracking = bootstrap.tracking_service(ctx)
        registry = bootstrap.registry_service(ctx)
        runs = tracking.runs(1)
        if runs:
            last = runs[0]
            text = f"Last run #{last.id} at {local_time(last.started_at)}: {last.status}" + (
                f" ({last.error})" if last.error else ""
            )
        else:
            text = "No tracking run yet. Start one on the Tracking screen."
        self.tracking_label.setText(text)

        rows: list[tuple[Any, ...]] = []
        for v in registry.versions():
            if v.state not in SHOWN_STATES:
                continue
            paper = tracking.paper(v.id)
            pnl = float(paper["net_pnl"].sum()) if not paper.empty else 0.0
            rows.append(
                (f"#{v.id}", v.strategy_id, v.semver, str(v.state), len(paper), number(pnl))
            )
        self.versions_table.set_rows(
            ("version", "strategy", "semver", "state", "paper trades", "paper PnL USD"), rows
        )
        alerts = tracking.alerts(open_only=True)
        self.alerts_table.set_rows(
            ("id", "created (local)", "severity", "message", "suggestion"),
            [(a.id, local_time(a.created_at), a.severity, a.message, a.suggestion) for a in alerts],
        )
