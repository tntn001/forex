"""Smoke tests of the desktop UI (section 12): every screen and the main flows, offscreen.

Dialogs are answered by the test; MT5 is the in-memory fake gateway.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot
from test_registry_service import _pass
from test_research_service import BARS, SEARCH, SHORT, ctx  # noqa: F401 - the shared fixture
from test_research_service import _service as research_service

from fakes import FakeGateway, utc
from fxlab import bootstrap
from fxlab.export.package import Mode
from fxlab.infra.storage.market_repository import SqlMarketDataRepository
from fxlab.infra.storage.parquet import ParquetBarStore, ParquetSnapshotStore
from fxlab.infra.storage.registry_repository import SqlRegistryRepository
from fxlab.infra.storage.tracking_repository import SqlTrackingRepository
from fxlab.registry.lifecycle import Channel, Gate, State
from fxlab.services.market_data import MarketDataService
from fxlab.tracking.alerts import AlertCandidate, Severity
from fxlab.ui import widgets
from fxlab.ui.main_window import WINDOW_TITLE, MainWindow
from fxlab.ui.pages import data as data_page
from fxlab.ui.pages import registry as registry_page

JOB_TIMEOUT_MS = 60_000


@dataclass
class Dialogs:
    """Answers the UI's dialogs and records what they showed."""

    confirm: bool = True
    reason: str | None = "a reason"
    asked: list[tuple[str, str, str | None]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    infos: list[str] = field(default_factory=list)

    def ask_reason(
        self, _parent: Any, title: str, summary: str, *, confirm_text: Any = None
    ) -> Any:
        self.asked.append((title, summary, confirm_text))
        return self.reason

    def ask_confirm(self, _parent: Any, title: str, text: str) -> bool:
        self.asked.append((title, text, None))
        return self.confirm


@pytest.fixture
def dialogs(monkeypatch: pytest.MonkeyPatch) -> Dialogs:
    d = Dialogs()
    monkeypatch.setattr(widgets, "ask_reason", d.ask_reason)
    monkeypatch.setattr(widgets, "ask_confirm", d.ask_confirm)
    monkeypatch.setattr(widgets, "show_error", lambda _p, _t, text: d.errors.append(text))
    monkeypatch.setattr(widgets, "show_info", lambda _p, _t, text: d.infos.append(text))
    return d


@pytest.fixture
def fake_mt5(monkeypatch: pytest.MonkeyPatch) -> None:
    def service(context: bootstrap.AppContext) -> MarketDataService:
        root = context.settings.paths.market_data_dir
        return MarketDataService(
            gateway=FakeGateway({"EURUSD": BARS}),
            bars=ParquetBarStore(root),
            snapshots=ParquetSnapshotStore(root),
            repository=SqlMarketDataRepository(context.engine),
            settings=context.settings.data.model_copy(update={"symbols": ("EURUSD",)}),
            code_version="test",
        )

    monkeypatch.setattr(bootstrap, "market_data_service", service)


@pytest.fixture
def window(
    qtbot: QtBot,
    ctx: bootstrap.AppContext,  # noqa: F811
    dialogs: Dialogs,
    fake_mt5: None,
) -> Iterator[MainWindow]:
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.show()
    qtbot.waitExposed(w)
    yield w
    w.session.jobs.cancel_all()
    w.session.jobs.wait(JOB_TIMEOUT_MS)


def idle(qtbot: QtBot, w: MainWindow) -> None:
    qtbot.waitUntil(lambda: not w.session.jobs.running(), timeout=JOB_TIMEOUT_MS)


def test_every_screen_opens(qtbot: QtBot, window: MainWindow, dialogs: Dialogs) -> None:
    assert window.windowTitle().startswith(WINDOW_TITLE)
    assert [p.title for p in window.pages] == [
        "Dashboard", "Data", "Pair screening", "Research", "Registry", "Tracking", "Settings"
    ]  # fmt: skip
    for page in window.pages:
        window.show_page(page)
        assert window.stack.currentWidget() is page
        idle(qtbot, window)
    assert dialogs.errors == []
    assert "Test-Demo" in window.dashboard.mt5_label.text()  # checked at start


def test_dashboard_reports_a_failed_mt5_check_inline(
    qtbot: QtBot, window: MainWindow, dialogs: Dialogs, monkeypatch: pytest.MonkeyPatch
) -> None:
    idle(qtbot, window)

    def broken(_ctx: bootstrap.AppContext) -> MarketDataService:
        raise RuntimeError("terminal not running")

    monkeypatch.setattr(bootstrap, "market_data_service", broken)
    window.dashboard.check_button.click()
    idle(qtbot, window)
    assert "terminal not running" in window.dashboard.mt5_label.text()
    assert dialogs.errors == []  # no dialog at start-up when MT5 is closed


def test_data_screen_updates_and_snapshots(
    qtbot: QtBot, window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = window.data
    window.show_page(page)
    idle(qtbot, window)
    assert page.snapshots_table.row_count() == 1
    page.snapshots_table.selectRow(0)
    page._show_quality()
    assert page.quality_table.cell(0, 0) == "EURUSD"
    assert page.stored_table.row_count() == len(window.session.ctx.settings.data.symbols)

    page.update_button.click()
    idle(qtbot, window)
    assert page.note.text().startswith("Updated: EURUSD")

    monkeypatch.setattr(data_page.SnapshotDialog, "exec", lambda _self: QDialog.DialogCode.Accepted)
    page.snapshot_button.click()
    idle(qtbot, window)
    assert "already existed" in page.note.text()  # same bars, same hash


def test_screening_and_research_flow(qtbot: QtBot, window: MainWindow, dialogs: Dialogs) -> None:
    screening = window.screening
    window.show_page(screening)
    screening.run_button.click()
    idle(qtbot, window)
    assert screening.history_table.row_count() == 1
    assert screening.ranking_table.cell(0, 1) == "EURUSD"

    research = window.research
    window.show_page(research)
    form = research.form
    form.method.setCurrentIndex(1)
    form.count.setValue(4)
    form.seed.setValue(3)
    form.workers.setValue(1)
    form.is_months.setValue(6)
    form.oos_months.setValue(3)
    form.min_trades.setValue(3)
    research.run_button.click()
    assert not research.run_button.isEnabled()
    idle(qtbot, window)
    assert research.run_button.isEnabled()
    assert research.studies_table.row_count() == 1
    assert research.studies_table.cell(0, 4) == "completed"
    research.studies_table.selectRow(0)
    research._show_selected()
    assert research.windows_table.row_count() > 0
    assert research.equity.point_count() > 0
    assert research.trades_table.row_count() > 0

    research.version_button.click()
    assert "created as Draft" in dialogs.infos[-1]
    research.version_button.click()
    assert "already holds" in dialogs.errors[-1]

    dialogs.confirm = False
    research.holdout_button.click()
    assert not window.session.jobs.running()  # declined: the holdout stays unseen
    dialogs.confirm = True
    research.holdout_button.click()
    idle(qtbot, window)
    assert "now locked" in dialogs.infos[-1]
    research.holdout_button.click()
    idle(qtbot, window)
    assert "cannot be run again" in dialogs.errors[-1]


def test_research_can_be_cancelled(qtbot: QtBot, window: MainWindow, dialogs: Dialogs) -> None:
    research = window.research
    window.show_page(research)
    research.form.workers.setValue(1)
    research.form.is_months.setValue(6)
    research.form.oos_months.setValue(3)
    research.run_button.click()  # full grid: long enough to cancel
    research.cancel_button.click()
    idle(qtbot, window)
    assert research.run_button.isEnabled()
    assert research.studies_table.cell(0, 4) == "cancelled"
    assert dialogs.errors == ["ResearchCancelled"]


def _version(window: MainWindow) -> int:
    context = window.session.ctx
    study = research_service(context).run_study("EURUSD", walk_forward=SHORT, search=SEARCH)
    registry = bootstrap.registry_service(context)
    return registry.create_from_study(study.study_id, actor="t", channel=Channel.CLI).id


def test_registry_lifecycle_and_human_sign_off(  # noqa: PLR0915
    qtbot: QtBot, window: MainWindow, dialogs: Dialogs, monkeypatch: pytest.MonkeyPatch
) -> None:
    version_id = _version(window)
    context = window.session.ctx
    page = window.registry
    window.show_page(page)
    assert page.versions_table.select_key(version_id)
    page._show_selected()
    assert page.promote_button.text() == "Promote to Validated ..."
    assert not page.suspend_button.isEnabled()

    page.gate_combo.setCurrentIndex(0)  # G-1
    page.evaluate_button.click()
    idle(qtbot, window)
    assert page.gates_table.cell(0, 1) == "PASS"
    page.gates_table.selectRow(0)
    page._show_checks()
    assert page.checks_table.row_count() > 0

    page.promote_button.click()
    assert page.selected() is not None
    assert page.selected().state is State.VALIDATED  # type: ignore[union-attr]

    _pass(context, version_id, Gate.G2, Gate.G3, Gate.G4)
    page.refresh()
    page.promote_button.click()  # ParityPassed
    page.promote_button.click()  # DemoForward
    assert page.selected().state is State.DEMO_FORWARD  # type: ignore[union-attr]

    page.gate_combo.setCurrentIndex(4)  # G-5 from the tracking: no EA journal yet
    page.evaluate_button.click()
    idle(qtbot, window)
    assert page.gates_table.cell(page.gates_table.row_count() - 1, 1) == "FAIL"
    page.promote_button.click()
    assert "G-5" in dialogs.errors[-1]

    _pass(context, version_id, Gate.G5)
    page.refresh()
    dialogs.reason = None
    page.promote_button.click()  # sign-off cancelled
    assert page.selected().state is State.DEMO_FORWARD  # type: ignore[union-attr]
    dialogs.reason = "eight clean weeks"
    page.promote_button.click()
    title, summary, confirm = dialogs.asked[-1]
    assert "FR-72" in title
    assert confirm == f"APPROVED #{version_id}"
    assert "G-5 PASS" in summary
    assert page.selected().state is State.APPROVED  # type: ignore[union-attr]
    entry = SqlRegistryRepository(context.engine).audit(version_id)[-1]
    assert (entry.channel, entry.reason) == (Channel.UI, "eight clean weeks")
    assert "gates" in entry.details

    page.promote_button.click()
    assert dialogs.asked[-1][2] == f"LIVE #{version_id}"
    assert page.selected().state is State.LIVE  # type: ignore[union-attr]

    monkeypatch.setattr(registry_page.ExportDialog, "exec", lambda _s: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(
        registry_page.ExportDialog, "values", lambda _s: (Mode.LIVE, 12345678, True)
    )
    page.export_button.click()
    assert "Package written" in dialogs.infos[-1]
    deployed = context.settings.mt5.common_files_dir / "fxapp" / "strategies"
    assert [p.name for p in deployed.iterdir()] == ["trend_eurusd_1.0.0.cfg"]

    page.suspend_button.click()
    assert page.selected().state is State.SUSPENDED  # type: ignore[union-attr]
    page.rollback_button.click()
    assert dialogs.asked[-1][2] == f"LIVE #{version_id}"
    assert page.selected().state is State.LIVE  # type: ignore[union-attr]
    page.audit_all.setChecked(True)
    assert page.audit_table.row_count() >= 10


def test_registry_g4_dialog_and_acceptance(
    qtbot: QtBot, window: MainWindow, dialogs: Dialogs, monkeypatch: pytest.MonkeyPatch
) -> None:
    idle(qtbot, window)
    version_id = _version(window)
    page = window.registry
    window.show_page(page)
    page.versions_table.select_key(version_id)
    page._show_selected()
    monkeypatch.setattr(registry_page.ParityDialog, "exec", lambda _s: QDialog.DialogCode.Rejected)
    page.gate_combo.setCurrentIndex(3)
    page.evaluate_button.click()
    assert not window.session.jobs.running()  # cancelled in the dialog

    monkeypatch.setattr(registry_page.ParityDialog, "exec", lambda _s: QDialog.DialogCode.Accepted)
    page.evaluate_button.click()  # no EA export in the test folder: the job reports it
    idle(qtbot, window)
    assert dialogs.errors
    assert not page.accept_button.isEnabled()


def test_tracking_screen(qtbot: QtBot, window: MainWindow, dialogs: Dialogs) -> None:
    version_id = _version(window)
    page = window.tracking
    window.show_page(page)
    assert page.tracked_table.row_count() == 0
    assert page.add_combo.currentData() == version_id
    page.add_button.click()
    assert page.tracked_table.row_count() == 1

    page.update_bars.setChecked(False)
    page.run_button.click()
    idle(qtbot, window)
    assert page.runs_table.cell(0, 3) == "ok"

    page.tracked_table.selectRow(0)
    page.load_report()
    idle(qtbot, window)
    assert "paper trades" in page.report.text()

    page.watch_button.setChecked(True)
    qtbot.waitUntil(lambda: page.runs_table.row_count() == 2, timeout=JOB_TIMEOUT_MS)
    assert page.watch_button.text() == "Stop watch"
    page.watch_button.setChecked(False)
    idle(qtbot, window)
    assert page.watch_button.isEnabled()
    assert page.watch_button.text().startswith("Start watch")
    assert dialogs.errors == []


def test_alerts_can_be_acknowledged(window: MainWindow, dialogs: Dialogs) -> None:
    store = SqlTrackingRepository(window.session.ctx.engine)
    alert = AlertCandidate("tracking_error", Severity.WARNING, "k", "something", "look")
    store.add_alerts(None, [alert], utc(2026, 12, 1))
    page = window.tracking
    window.show_page(page)
    assert page.alerts_table.row_count() == 1
    page.alerts_table.selectRow(0)
    page.ack_button.click()
    assert page.alerts_table.row_count() == 0
    page.show_all.setChecked(True)
    assert page.alerts_table.row_count() == 1
    assert dialogs.errors == []


def test_settings_screen_saves_with_audit(
    window: MainWindow, dialogs: Dialogs, tmp_path: Path
) -> None:
    page = window.settings
    window.show_page(page)
    commission = page.editors["costs"]["commission_per_lot_side"]
    commission.widget.setValue(3.0)  # type: ignore[attr-defined]
    page.editors["data"]["symbols"].widget.setText("eurusd, gbpusd")  # type: ignore[attr-defined]
    page.save_button.click()
    assert dialogs.errors == []
    settings = window.session.ctx.settings
    assert settings.costs.commission_per_lot_side == 3.0
    assert settings.data.symbols == ("EURUSD", "GBPUSD")
    assert settings.source_file is not None
    assert "commission_per_lot_side = 3.0" in settings.source_file.read_text(encoding="utf-8")
    entry = SqlRegistryRepository(window.session.ctx.engine).audit(None)[-1]
    assert entry.action == "settings_changed"
    assert set(entry.details["changes"]) == {"costs.commission_per_lot_side", "data.symbols"}

    page.save_button.click()
    assert dialogs.errors[-1] == "nothing changed"
    page.editors["gates"]["g2_mc_limit"].widget.setValue(5.0)  # type: ignore[attr-defined]
    page.save_button.click()
    assert "Invalid settings" in dialogs.errors[-1]
    page.reset_button.click()
    assert page.editors["gates"]["g2_mc_limit"].value() == pytest.approx(0.3)

    page.editors["paths"]["data_dir"].widget.setText(str(tmp_path / "elsewhere"))  # type: ignore[attr-defined]
    page.save_button.click()
    assert "after a restart" in dialogs.infos[-1]
    assert window.session.ctx.settings.paths.data_dir != tmp_path / "elsewhere"


def test_closing_with_a_running_job_asks(
    qtbot: QtBot, window: MainWindow, dialogs: Dialogs
) -> None:
    idle(qtbot, window)
    window.research.form.workers.setValue(1)
    window.research.run_button.click()  # full grid
    dialogs.confirm = False
    assert not window.close()
    dialogs.confirm = True
    assert window.close()
    assert not window.session.jobs.running() or window.session.jobs.wait(JOB_TIMEOUT_MS)


def test_reason_dialog_needs_a_reason_and_the_confirmation(qtbot: QtBot) -> None:
    dialog = widgets.ReasonDialog(None, "Approve", "<b>summary</b>", confirm_text="APPROVED #1")
    qtbot.addWidget(dialog)
    ok = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
    assert not ok.isEnabled()
    dialog.reason.setPlainText("  ")
    assert not ok.isEnabled()
    dialog.reason.setPlainText("clean demo")
    assert not ok.isEnabled()  # the confirmation text is still missing
    dialog.confirm.setText("APPROVED #2")
    assert not ok.isEnabled()
    dialog.confirm.setText("APPROVED #1")
    assert ok.isEnabled()
    assert dialog.value() == "clean demo"
    plain = widgets.ReasonDialog(None, "Suspend", "text")
    qtbot.addWidget(plain)
    plain.reason.setPlainText("drawdown")
    assert plain.buttons.button(plain.buttons.StandardButton.Ok).isEnabled()


def test_formatting() -> None:
    assert widgets.local_time(None) == "-"
    assert widgets.local_time(float("nan")) == "-"
    assert widgets.local_time(pd.NaT) == "-"
    assert widgets.local_time("2026-12-01T10:00:00+00:00").startswith("2026-12-0")
    assert widgets.number(None) == "-"
    assert widgets.number(float("inf")) == "inf"
    assert widgets.number(0.256, 1, pct=True) == "25.6%"
    assert widgets.number("x") == "x"
    assert widgets.num(float("nan")).sort == float("-inf")
    assert widgets.params_text({"fast": 21.0}) == "fast=21"
    assert widgets.params_text(None) == "-"
    assert "&lt;b&gt;" in widgets.rows_html({"k": "<b>"})
