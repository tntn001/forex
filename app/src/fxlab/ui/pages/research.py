"""Research (FR-93): new walk-forward studies, their results, the one-time holdout, versions."""

from __future__ import annotations

from typing import Any

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from fxlab import bootstrap
from fxlab.research.optimize import default_workers
from fxlab.research.walkforward import WalkForwardConfig
from fxlab.rules.families import FAMILIES
from fxlab.services.research import HoldoutReport, SearchSpec, StoredStudy, StudyReport
from fxlab.ui import widgets
from fxlab.ui.charts import EquityChart
from fxlab.ui.jobs import Job, JobControl
from fxlab.ui.pages.base import Page
from fxlab.ui.pages.screening import snapshot_choices
from fxlab.ui.session import CHANNEL, Session
from fxlab.ui.trades import show_trades
from fxlab.ui.widgets import DataTable, local_day, local_time, num, number, params_text

_WF = WalkForwardConfig()
STUDY_KEY = "study"


class StudyForm(QGroupBox):
    """The inputs of a new study (defaults: the CLI's)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("New study", parent)
        form = QFormLayout(self)
        self.symbol = QComboBox()
        self.family = QComboBox()
        self.family.addItems(sorted(FAMILIES))
        self.snapshot = QComboBox()
        self.method = QComboBox()
        self.method.addItems(["full grid", "random sample"])
        self.count = QSpinBox()
        self.count.setRange(1, 1_000_000)
        self.count.setValue(200)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2**31 - 1)
        self.workers = QSpinBox()
        self.workers.setRange(1, 256)
        self.workers.setValue(default_workers())
        self.holdout = QDoubleSpinBox()
        self.holdout.setRange(0.05, 0.5)
        self.holdout.setSingleStep(0.05)
        self.holdout.setValue(_WF.holdout_fraction)
        self.is_months = QSpinBox()
        self.is_months.setRange(1, 240)
        self.is_months.setValue(_WF.is_months)
        self.oos_months = QSpinBox()
        self.oos_months.setRange(1, 120)
        self.oos_months.setValue(_WF.oos_months)
        self.anchored = QCheckBox("anchored in-sample (default: rolling)")
        self.min_trades = QSpinBox()
        self.min_trades.setRange(1, 10_000)
        self.min_trades.setValue(_WF.min_is_trades)
        form.addRow("Symbol", self.symbol)
        form.addRow("Strategy family", self.family)
        form.addRow("Snapshot", self.snapshot)
        form.addRow("Search", self.method)
        form.addRow("Random sets", self.count)
        form.addRow("Random seed", self.seed)
        form.addRow("Worker processes", self.workers)
        form.addRow("Holdout share", self.holdout)
        form.addRow("IS months", self.is_months)
        form.addRow("OOS months", self.oos_months)
        form.addRow("", self.anchored)
        form.addRow("Minimum IS trades", self.min_trades)
        self.method.currentIndexChanged.connect(self._method_changed)
        self._method_changed()

    def _method_changed(self) -> None:
        random = self.method.currentIndex() == 1
        self.count.setEnabled(random)
        self.seed.setEnabled(random)

    def search(self) -> SearchSpec:
        if self.method.currentIndex() == 1:
            return SearchSpec(method="random", count=self.count.value(), seed=self.seed.value())
        return SearchSpec()

    def walk_forward(self) -> WalkForwardConfig:
        return WalkForwardConfig(
            holdout_fraction=self.holdout.value(),
            is_months=self.is_months.value(),
            oos_months=self.oos_months.value(),
            anchored=self.anchored.isChecked(),
            min_is_trades=self.min_trades.value(),
        )


class ResearchPage(Page):
    title = "Research"

    def __init__(self, session: Session, parent: QWidget | None = None) -> None:
        super().__init__(session, parent)
        layout = QHBoxLayout(self)
        left = QVBoxLayout()
        self.form = StudyForm()
        left.addWidget(self.form)
        run_row = QHBoxLayout()
        self.run_button = QPushButton("Run study")
        self.run_button.clicked.connect(self.run_study)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_study)
        run_row.addWidget(self.run_button)
        run_row.addWidget(self.cancel_button)
        left.addLayout(run_row)
        self.progress = QProgressBar()
        self.progress.setFormat("no study running")
        self.progress.setValue(0)
        left.addWidget(self.progress)
        left.addStretch(1)
        layout.addLayout(left)

        splitter = QSplitter(Qt.Orientation.Vertical)
        studies_box = QGroupBox("Studies")
        studies_layout = QVBoxLayout(studies_box)
        self.studies_table = DataTable()
        self.studies_table.clicked.connect(lambda _index: self._show_selected())
        studies_layout.addWidget(self.studies_table)
        actions = QHBoxLayout()
        self.holdout_button = QPushButton("Run holdout (once) ...")
        self.holdout_button.clicked.connect(self.run_holdout)
        self.version_button = QPushButton("Create version from candidate")
        self.version_button.clicked.connect(self.create_version)
        actions.addWidget(self.holdout_button)
        actions.addWidget(self.version_button)
        actions.addStretch(1)
        studies_layout.addLayout(actions)
        splitter.addWidget(studies_box)

        self.tabs = QTabWidget()
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.tabs.addTab(self.summary, "Summary")
        self.windows_table = DataTable()
        self.tabs.addTab(self.windows_table, "Windows")
        self.equity = EquityChart()
        self.tabs.addTab(self.equity, "OOS equity")
        self.trades_table = DataTable()
        self.tabs.addTab(self.trades_table, "OOS trades")
        splitter.addWidget(self.tabs)
        layout.addWidget(splitter, 1)
        self._studies: dict[int, StoredStudy] = {}
        self._job: Job | None = None

    # ------------------------------------------------------------------ reads

    def refresh(self) -> None:
        ctx = self.session.ctx
        symbol = self.form.symbol.currentText()
        self.form.symbol.clear()
        self.form.symbol.addItems(list(ctx.settings.data.symbols))
        if symbol:
            self.form.symbol.setCurrentText(symbol)
        snapshot_choices(self.form.snapshot, ctx)
        studies = bootstrap.catalog_service(ctx).studies()
        self._studies = {s.id: s for s in studies}
        self.studies_table.set_rows(
            ("id", "created (local)", "symbol", "family", "status", "trials", "OOS trades",
             "OOS PF", "OOS net USD", "OOS max DD %"),
            [(s.id, local_time(s.created_at), s.symbol, s.strategy_family, s.status, s.n_trials,
              (s.oos_metrics or {}).get("trades"), num((s.oos_metrics or {}).get("profit_factor")),
              num((s.oos_metrics or {}).get("net_profit")),
              num((s.oos_metrics or {}).get("max_drawdown_pct"), 1)) for s in studies],
            keys=[s.id for s in studies],
        )  # fmt: skip
        self._show_selected()

    def selected_study(self) -> StoredStudy | None:
        return self._studies.get(self.studies_table.selected_key())

    def _show_selected(self) -> None:
        study = self.selected_study()
        completed = study is not None and study.status == "completed"
        self.holdout_button.setEnabled(completed)
        self.version_button.setEnabled(completed)
        if study is None:
            self.summary.setText("Select a study.")
            self.windows_table.set_rows((), [])
            self.equity.show_equity(pd.Series(dtype=float), "")
            show_trades(self.trades_table, pd.DataFrame())
            return
        self.summary.setText(widgets.rows_html(_summary(study)))
        if not completed:
            self.windows_table.set_rows((), [])
            self.equity.show_equity(pd.Series(dtype=float), "")
            show_trades(self.trades_table, pd.DataFrame())
            return
        _, windows = bootstrap.research_service(self.session.ctx).study(study.id)
        self.windows_table.set_rows(
            ("window", "IS from", "OOS from", "OOS to", "parameters", "IS score", "IS trades",
             "OOS trades", "OOS PF", "OOS net USD"),
            [(w["idx"], local_day(w["is_from"]), local_day(w["oos_from"]), local_day(w["oos_to"]),
              params_text(w["best_params"]), num(w["is_score"]),
              (w["is_metrics"] or {}).get("trades"), w["oos_metrics"]["trades"],
              num(w["oos_metrics"]["profit_factor"]), num(w["oos_metrics"]["net_profit"]))
             for w in windows],
        )  # fmt: skip
        catalog = bootstrap.catalog_service(self.session.ctx)
        equity = catalog.study_frame(study.id, "oos_equity")
        series = (
            equity.set_index("time_utc")["equity"] if not equity.empty else pd.Series(dtype=float)
        )
        self.equity.show_equity(series, f"Study #{study.id} joined OOS equity (USD)")
        show_trades(self.trades_table, catalog.study_frame(study.id, "oos_trades"))

    # ------------------------------------------------------------------ actions

    def run_study(self) -> None:
        ctx = self.session.ctx
        symbol = self.form.symbol.currentText()
        family = self.form.family.currentText()
        snapshot = self.form.snapshot.currentData()
        workers = self.form.workers.value()
        try:
            search = self.form.search()
            walk_forward = self.form.walk_forward()
        except ValueError as exc:
            widgets.show_error(self, "Study", str(exc))
            return

        def job(control: JobControl) -> StudyReport:
            return bootstrap.research_service(ctx).run_study(
                symbol,
                family=family,
                walk_forward=walk_forward,
                search=search,
                snapshot=snapshot,
                workers=workers,
                progress=control.progress,
                should_stop=control.cancelled,
            )

        def progress(done: int, total: int) -> None:
            self.progress.setFormat("%v / %m parameter sets")
            self.progress.setMaximum(total)
            self.progress.setValue(done)

        def finished(report: StudyReport) -> None:
            self._running(False)
            self.studies_table.select_key(report.study_id)
            self._show_selected()

        self._job = self.run(
            f"Study {symbol} {family}",
            job,
            finished,
            key=STUDY_KEY,
            on_progress=progress,
            on_error=lambda _message: self._running(False),
        )
        if self._job is not None:
            self._running(True)

    def _running(self, running: bool) -> None:
        self.run_button.setEnabled(not running)
        self.cancel_button.setEnabled(running)
        if not running:
            self._job = None

    def cancel_study(self) -> None:
        if self._job is not None:
            self._job.control.cancel()
            self.session.notify("Study: cancelling after the current parameter sets")

    def run_holdout(self) -> None:
        study = self.selected_study()
        if study is None:
            return
        if not widgets.ask_confirm(
            self,
            "Run holdout",
            f"Run the holdout of study #{study.id} ({study.symbol}, "
            f"{params_text(study.final_params)})?\n\n"
            "The holdout of a candidate can be run only ONCE (FR-44). After this run it is "
            "marked as seen for good. Do not run it just to test.",
        ):
            return
        ctx = self.session.ctx

        def job(_control: JobControl) -> HoldoutReport:
            return bootstrap.research_service(ctx).run_holdout(study.id)

        def done(report: HoldoutReport) -> None:
            m = report.metrics
            widgets.show_info(
                self,
                "Holdout",
                f"Holdout of study #{study.id} (now locked): {m.trades} trades, "
                f"PF {number(m.profit_factor)}, expectancy {number(m.expectancy_r, 3)} R, "
                f"max DD {number(m.max_drawdown_pct, 1)}%, net {number(m.net_profit)} USD"
                + (" (halted)" if m.halted else ""),
            )

        self.run("Holdout run", job, done, key=f"holdout-{study.id}")

    def create_version(self) -> None:
        study = self.selected_study()
        if study is None:
            return
        version = self.attempt(
            "Create version",
            lambda: bootstrap.registry_service(self.session.ctx).create_from_study(
                study.id, actor=self.session.actor, channel=CHANNEL
            ),
        )
        if version is not None:
            widgets.show_info(
                self,
                "Create version",
                f"Version #{version.id} {version.strategy_id} {version.semver} created as "
                f"{version.state}. Continue on the Registry screen.",
            )


def _summary(study: StoredStudy) -> dict[str, str]:
    rows = {
        "study": f"#{study.id} {study.symbol} {study.strategy_family} ({study.status})",
        "snapshot": f"#{study.snapshot_id}",
        "code version": study.code_version,
    }
    if study.error:
        rows["error"] = study.error
    if study.status != "completed":
        return rows
    oos: dict[str, Any] = study.oos_metrics or {}
    summary: dict[str, Any] = study.summary or {}
    hit = summary.get("dd_limit_hit_at")
    rows |= {
        "parameter sets tried": str(study.n_trials),
        "OOS joined (100 USD)": (
            f"{oos.get('trades')} trades, PF {number(oos.get('profit_factor'))}, "
            f"expectancy {number(oos.get('expectancy_r'), 3)} R, "
            f"net {number(oos.get('net_profit'))} USD, "
            f"max DD {number(oos.get('max_drawdown_pct'), 1)}%"
        ),
        "RK-03 drawdown limit hit": local_day(hit) if hit else "never",
        "profitable OOS windows": number(summary.get("profitable_oos_share"), 0, pct=True),
        "OOS / IS efficiency": number(summary.get("oos_is_efficiency")),
        "net at 2x costs": f"{number(summary.get('oos_net_profit_2x_costs'))} USD",
        "holdout": f"{local_day(study.holdout_from)} .. {local_day(study.holdout_to)} (locked)",
        "candidate (final IS)": (
            f"{params_text(study.final_params)}  score {number(study.final_score)}"
        ),
    }
    return rows
