"""Pair screening (FR-92): run a screening, the ranking with its component metrics, history."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from fxlab import bootstrap
from fxlab.services.catalog import ScreeningRecord
from fxlab.services.screening import ScreeningReport
from fxlab.ui.jobs import JobControl
from fxlab.ui.pages.base import Page
from fxlab.ui.session import Session
from fxlab.ui.widgets import DataTable, local_day, local_time, number

# (header, metric key, digits, percent)
METRIC_COLUMNS: tuple[tuple[str, str, int, bool], ...] = (
    ("cost/ATR", "cost_ratio", 3, False),
    ("feasible", "feasible_signal_share", 0, True),
    ("ATR %", "atr_pct_median", 3, False),
    ("ATR CV", "atr_cv_monthly", 2, False),
    ("switch/mo", "regime_switches_per_month", 0, False),
    ("gap p95/ATR", "weekend_gap_p95_atr", 2, False),
    ("quality", "quality_score", 4, False),
    ("VR(24)", "variance_ratio", 2, False),
    ("Hurst", "hurst", 2, False),
    ("trend %", "trend_share", 0, True),
    ("spread pt", "median_spread_points", 1, False),
    ("signals", "signals", 0, False),
)


def snapshot_choices(combo: QComboBox, ctx: bootstrap.AppContext) -> None:
    """Fill ``combo`` with "newest" plus every snapshot (data: hash or None)."""
    current = combo.currentData()
    combo.clear()
    combo.addItem("newest snapshot", None)
    for s in bootstrap.catalog_service(ctx).snapshots():
        combo.addItem(f"#{s.id} {s.content_hash[:12]} ({local_day(s.to_utc)})", s.content_hash)
    index = combo.findData(current)
    combo.setCurrentIndex(max(index, 0))


class ScreeningPage(Page):
    title = "Pair screening"

    def __init__(self, session: Session, parent: QWidget | None = None) -> None:
        super().__init__(session, parent)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Snapshot"))
        self.snapshot = QComboBox()
        controls.addWidget(self.snapshot)
        self.run_button = QPushButton("Run screening")
        self.run_button.clicked.connect(self.run_screening)
        controls.addWidget(self.run_button)
        controls.addStretch(1)
        layout.addLayout(controls)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        history_box = QGroupBox("History")
        history_layout = QVBoxLayout(history_box)
        self.history_table = DataTable()
        self.history_table.clicked.connect(lambda _index: self._show_selected())
        history_layout.addWidget(self.history_table)
        splitter.addWidget(history_box)
        ranking_box = QGroupBox("Ranking (passing pairs first; components: 1 = best)")
        ranking_layout = QVBoxLayout(ranking_box)
        self.window_label = QLabel()
        ranking_layout.addWidget(self.window_label)
        self.ranking_table = DataTable()
        ranking_layout.addWidget(self.ranking_table)
        splitter.addWidget(ranking_box)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 1)
        self._records: dict[int, ScreeningRecord] = {}

    def refresh(self) -> None:
        ctx = self.session.ctx
        snapshot_choices(self.snapshot, ctx)
        records = bootstrap.catalog_service(ctx).screenings()
        self._records = {r.id: r for r in records}
        self.history_table.set_rows(
            ("id", "run (local)", "snapshot", "best"),
            [
                (r.id, local_time(r.run_at), f"#{r.snapshot_id}",
                 r.pairs[0].symbol if r.pairs and r.pairs[0].passed else "-")
                for r in records
            ],
            keys=[r.id for r in records],
        )  # fmt: skip
        if self.history_table.selected_key() is None and records:
            self.history_table.select_key(records[0].id)
        self._show_selected()

    def _show_selected(self) -> None:
        record = self._records.get(self.history_table.selected_key())
        if record is None:
            self.window_label.setText("No screening yet.")
            self.ranking_table.set_rows((), [])
            return
        self.window_label.setText(
            f"Screening #{record.id}: window {local_day(record.window_from)} .. "
            f"{local_day(record.window_to)}, code {record.code_version}"
        )
        rows: list[list[Any]] = []
        for p in record.pairs:
            row: list[Any] = [
                p.rank,
                p.symbol,
                number(p.score),
                "ok" if p.passed else ", ".join(p.rejections),
            ]
            row += [
                number(p.metrics.get(key), digits, pct=pct)
                for _h, key, digits, pct in METRIC_COLUMNS
            ]
            row.append(" ".join(f"{k}={number(v, 2)}" for k, v in p.components.items()))
            rows.append(row)
        self.ranking_table.set_rows(
            ("rank", "symbol", "score", "status", *(h for h, *_ in METRIC_COLUMNS), "components"),
            rows,
        )

    def run_screening(self) -> None:
        ctx = self.session.ctx
        snapshot = self.snapshot.currentData()

        def job(_control: JobControl) -> ScreeningReport:
            return bootstrap.screening_service(ctx).run(snapshot=snapshot)

        def done(report: ScreeningReport) -> None:
            self.history_table.select_key(report.screening_id)

        self.run("Pair screening", job, done, key="screening")
