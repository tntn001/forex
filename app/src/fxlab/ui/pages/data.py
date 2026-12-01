"""Data (FR-91): symbols and their stored history, MT5 updates, spreads, snapshots and quality."""

from __future__ import annotations

from datetime import UTC, date, datetime, time

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from fxlab import bootstrap
from fxlab.services.market_data import SnapshotResult, SpreadProfile, StoredRange, UpdateResult
from fxlab.ui.jobs import JobControl
from fxlab.ui.pages.base import Page
from fxlab.ui.session import Session
from fxlab.ui.widgets import DataTable, local_time, number


class SnapshotDialog(QDialog):
    """Optional first and end day (UTC) of a new snapshot; empty means all stored bars."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Create snapshot")
        form = QFormLayout(self)
        self.use_range = QCheckBox("Limit to a period (UTC days)")
        self.start = QDateEdit(QDate.currentDate().addYears(-10))
        self.end = QDateEdit(QDate.currentDate())
        for edit in (self.start, self.end):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("yyyy-MM-dd")
            edit.setEnabled(False)
        self.use_range.toggled.connect(self.start.setEnabled)
        self.use_range.toggled.connect(self.end.setEnabled)
        form.addRow(self.use_range)
        form.addRow("First day", self.start)
        form.addRow("End day (exclusive)", self.end)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def period(self) -> tuple[datetime | None, datetime | None]:
        if not self.use_range.isChecked():
            return None, None
        return _utc_day(self.start.date()), _utc_day(self.end.date())


def _utc_day(value: QDate) -> datetime:
    return datetime.combine(date(value.year(), value.month(), value.day()), time(), tzinfo=UTC)


class DataPage(Page):
    title = "Data"

    def __init__(self, session: Session, parent: QWidget | None = None) -> None:
        super().__init__(session, parent)
        layout = QVBoxLayout(self)
        buttons = QHBoxLayout()
        self.update_button = QPushButton("Update bars from MT5")
        self.update_button.clicked.connect(self.update_bars)
        self.spread_button = QPushButton("Sample spreads")
        self.spread_button.clicked.connect(self.sample_spreads)
        self.snapshot_button = QPushButton("Create snapshot ...")
        self.snapshot_button.clicked.connect(self.create_snapshot)
        for button in (self.update_button, self.spread_button, self.snapshot_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        splitter = QSplitter(Qt.Orientation.Vertical)
        stored_box = QGroupBox("Stored H1 history (configured symbols)")
        stored_layout = QVBoxLayout(stored_box)
        self.stored_table = DataTable()
        stored_layout.addWidget(self.stored_table)
        splitter.addWidget(stored_box)

        snapshots_box = QGroupBox("Snapshots (immutable, hashed)")
        snapshots_layout = QVBoxLayout(snapshots_box)
        self.snapshots_table = DataTable()
        self.snapshots_table.clicked.connect(lambda _index: self._show_quality())
        snapshots_layout.addWidget(self.snapshots_table)
        splitter.addWidget(snapshots_box)

        quality_box = QGroupBox("Quality report of the selected snapshot")
        quality_layout = QVBoxLayout(quality_box)
        self.quality_table = DataTable()
        quality_layout.addWidget(self.quality_table)
        splitter.addWidget(quality_box)
        layout.addWidget(splitter, 1)

    # ------------------------------------------------------------------ reads

    def refresh(self) -> None:
        ctx = self.session.ctx
        snapshots = bootstrap.catalog_service(ctx).snapshots()
        self.snapshots_table.set_rows(
            ("id", "hash", "symbols", "from (local)", "to (local)", "bars", "created (local)"),
            [
                (
                    s.id,
                    s.content_hash[:12],
                    ", ".join(s.symbols),
                    local_time(s.from_utc),
                    local_time(s.to_utc),
                    s.bars,
                    local_time(s.created_at),
                )
                for s in snapshots
            ],
            keys=[s.id for s in snapshots],
        )
        self._show_quality()

        def job(_control: JobControl) -> list[StoredRange]:
            return bootstrap.catalog_service(ctx).stored_ranges()

        self.run(
            "Read stored history",
            job,
            self._show_ranges,
            key="stored-ranges",
            changes_data=False,
            quiet=True,
        )

    def _show_ranges(self, ranges: list[StoredRange]) -> None:
        self.stored_table.set_rows(
            ("symbol", "bars", "first bar (local)", "last bar (local)"),
            [(r.symbol, r.bars, local_time(r.first_bar), local_time(r.last_bar)) for r in ranges],
        )

    def _show_quality(self) -> None:
        snapshot_id = self.snapshots_table.selected_key()
        reports = (
            [] if snapshot_id is None else bootstrap.catalog_service(self.session.ctx)
            .quality_reports(snapshot_id)
        )  # fmt: skip
        self.quality_table.set_rows(
            ("symbol", "bars", "missing", "holiday", "dup", "bad OHLC", "jumps", "weekend gaps",
             "gap max pip", "gap p95 pip", "score"),
            [(r.symbol, r.bars, r.missing_bars, r.holiday_bars, r.duplicate_bars, r.invalid_ohlc,
              r.price_jumps, r.weekend_gaps, number(r.weekend_gap_max_pips, 1),
              number(r.weekend_gap_p95_pips, 1), number(r.score, 4)) for r in reports],
        )  # fmt: skip

    # ------------------------------------------------------------------ MT5 jobs

    def update_bars(self) -> None:
        ctx = self.session.ctx

        def job(_control: JobControl) -> list[UpdateResult]:
            service = bootstrap.market_data_service(ctx)
            try:
                return service.update()
            finally:
                service.close()

        def done(results: list[UpdateResult]) -> None:
            self.note.setText(
                "Updated: "
                + "; ".join(f"{r.symbol} +{r.added} bars, {r.revised} revised"
                            + (", terms changed" if r.spec_changed else "") for r in results)
            )  # fmt: skip

        self.run("Market data update", job, done, key="mt5-data")

    def sample_spreads(self) -> None:
        ctx = self.session.ctx

        def job(_control: JobControl) -> list[SpreadProfile]:
            service = bootstrap.market_data_service(ctx)
            try:
                return service.sample_spreads()
            finally:
                service.close()

        def done(profiles: list[SpreadProfile]) -> None:
            self.note.setText(
                "Spread profiles stored: "
                + "; ".join(f"{p.symbol} median {number(_median(p), 1)} points" for p in profiles)
            )

        self.run("Spread sampling", job, done, key="mt5-data")

    def create_snapshot(self) -> None:
        dialog = SnapshotDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        start, end = dialog.period()
        ctx = self.session.ctx

        def job(_control: JobControl) -> SnapshotResult:
            service = bootstrap.market_data_service(ctx)
            try:
                return service.create_snapshot(None, start, end)
            finally:
                service.close()

        def done(result: SnapshotResult) -> None:
            r = result.record
            state = "created" if result.created else "already existed"
            self.note.setText(f"Snapshot #{r.id} {r.content_hash[:12]} {state}, {r.bars} bars.")

        self.run("Snapshot", job, done, key="mt5-data")


def _median(profile: SpreadProfile) -> float:
    values = sorted(h.median_points for h in profile.hours)
    return values[len(values) // 2] if values else float("nan")
