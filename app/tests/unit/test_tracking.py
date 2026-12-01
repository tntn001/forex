"""Shadow tracking (M8): paper trades, expectation bands, reconciliation, alerts, service, CLI."""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from test_research_service import SEARCH, SHORT, ctx  # noqa: F401 - the shared fixture
from test_research_service import _service as research_service

from fakes import utc
from fxlab import bootstrap
from fxlab.cli.main import main
from fxlab.domain.server_time import utc_to_server
from fxlab.infra.mt5.ea_files import EaJournals
from fxlab.infra.storage.market_repository import SqlMarketDataRepository
from fxlab.infra.storage.parquet import ParquetBarStore
from fxlab.infra.storage.registry_repository import SqlRegistryRepository
from fxlab.infra.storage.research_repository import ParquetResearchArtifacts, SqlResearchRepository
from fxlab.infra.storage.tracking_repository import SqlTrackingRepository
from fxlab.registry.lifecycle import Channel
from fxlab.services.registry import RegistryService
from fxlab.services.tracking import CLOSE_DELAY, TrackingError, TrackingService
from fxlab.tracking.alerts import PaperRecord, Severity, degradation, from_journal
from fxlab.tracking.expectation import (
    Band,
    Expectation,
    ExpectationConfig,
    closed_trade_drawdown_pct,
    expectation,
)
from fxlab.tracking.reconcile import reconcile

POINT = 0.00001
JOURNAL_COLUMNS = [
    "time", "event", "direction", "ticket", "price", "volume", "sl", "tp", "reason", "detail",
]  # fmt: skip


def _paper(*entries: tuple[datetime, int, float, datetime | None, str | None]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "entry_time": pd.to_datetime([e[0] for e in entries], utc=True),
            "direction": [e[1] for e in entries],
            "entry_price": [e[2] for e in entries],
            "exit_time": pd.Series([e[3] for e in entries], dtype="datetime64[ns, UTC]"),
            "exit_price": [e[2] + 0.001 if e[3] else math.nan for e in entries],
            "exit_reason": [e[4] for e in entries],
        }
    )


def _journal(rows: list[tuple[datetime, str, int, float, str, str]]) -> pd.DataFrame:
    """(UTC time, event, direction, price, reason, detail), UTC times as the store keeps them."""
    return pd.DataFrame(
        {
            "line": range(1, len(rows) + 1),
            "time": pd.to_datetime([r[0] for r in rows], utc=True),
            "event": [r[1] for r in rows],
            "direction": [r[2] for r in rows],
            "price": [r[3] for r in rows],
            "reason": [r[4] for r in rows],
            "detail": [r[5] for r in rows],
        }
    )


# ---------------------------------------------------------------- expectation


def test_expectation_bands_hold_the_reference_record() -> None:
    r = [1.0, -1.0, 2.0, -1.0, 0.5] * 20
    pnl = [x * 2.5 for x in r]
    config = ExpectationConfig(simulations=2000)
    exp = expectation(r, pnl, trades=20, initial_capital=100.0, config=config)
    assert exp is not None
    assert exp.reference_trades == 100
    assert exp.expectancy_r.contains(0.3)
    assert exp.win_rate.contains(0.6)
    assert 0 < exp.max_drawdown_pct < 100
    again = expectation(r, pnl, trades=20, initial_capital=100.0, config=config)
    assert again == exp  # fixed seed
    assert expectation([], [], trades=5, initial_capital=100.0, config=config) is None
    assert expectation(r, pnl, trades=0, initial_capital=100.0, config=config) is None


def test_closed_trade_drawdown() -> None:
    assert closed_trade_drawdown_pct([], 100.0) == 0.0
    assert closed_trade_drawdown_pct([10.0, -22.0, 5.0], 100.0) == pytest.approx(20.0)
    assert closed_trade_drawdown_pct([5.0, 5.0], 100.0) == 0.0


# ---------------------------------------------------------------- alerts


def test_degradation_alerts() -> None:
    expected = Expectation(30, 200, Band(0.1, 0.5), Band(0.4, 0.6), max_drawdown_pct=25.0)
    fine = PaperRecord(30, 0.3, 0.5, 10.0)
    assert degradation(1, fine, expected, min_trades=10) == []
    assert degradation(1, fine, None, min_trades=10) == []
    bad = PaperRecord(30, 0.0, 0.3, 26.0)
    kinds = {a.kind: a for a in degradation(1, bad, expected, min_trades=10)}
    assert set(kinds) == {"drawdown_beyond_mc", "expectancy_below_band", "win_rate_below_band"}
    assert kinds["drawdown_beyond_mc"].severity is Severity.CRITICAL
    assert "Nothing was changed" in kinds["expectancy_below_band"].suggestion
    few = PaperRecord(5, -1.0, 0.0, 26.0)  # bands wait for min_trades, drawdown does not
    assert [a.kind for a in degradation(1, few, expected, min_trades=10)] == ["drawdown_beyond_mc"]


def test_journal_alerts() -> None:
    t = utc(2026, 12, 1, 10)
    journal = _journal(
        [
            (t, "init", 0, 0.0, "", ""),
            (t, "halted", 0, 0.0, "RK-02", "drawdown 31%"),
            (t, "daily_block", 0, 0.0, "RK-05", ""),
            (t, "deal_in", 1, 1.1, "", "position=1"),
        ]
    )
    alerts = from_journal(3, "trend_eurusd_1.0.0", journal)
    assert [(a.kind, a.severity) for a in alerts] == [
        ("ea_halted", Severity.CRITICAL),
        ("ea_daily_block", Severity.INFO),
    ]
    assert alerts[0].key == "v3:trend_eurusd_1.0.0:2"
    assert "RK-02 drawdown 31%" in alerts[0].message


# ---------------------------------------------------------------- reconciliation


def test_reconcile_matches_fills_and_prices() -> None:
    t0 = utc(2026, 12, 1, 8)
    paper = _paper(
        (t0, 1, 1.10000, t0 + timedelta(hours=3), "sl"),
        (t0 + timedelta(hours=5), -1, 1.10500, None, None),  # paper only
        (t0 + timedelta(hours=9), 1, 1.10300, None, None),  # too recent: may not be filled yet
    )
    journal = _journal(
        [
            (t0 - timedelta(minutes=5), "init", 0, 0.0, "", ""),
            (t0 + timedelta(seconds=1), "order_sent", 1, 1.10010, "", ""),
            (t0 + timedelta(seconds=2), "deal_in", 1, 1.10012, "", "position=7"),
            (t0 + timedelta(hours=3, minutes=10), "deal_out", -1, 1.10101, "sl", "position=7"),
            (t0 + timedelta(hours=7), "deal_in", -1, 1.10200, "", "position=8"),  # EA only
        ]
    )
    rec = reconcile(paper, journal, point=POINT, now=t0 + timedelta(hours=10))
    assert rec.since == t0 - timedelta(minutes=5)
    assert (rec.matched, rec.paper_only, rec.ea_only, rec.exit_mismatches) == (1, 1, 1, 0)
    assert rec.mean_entry_diff_points == pytest.approx(12.0)
    assert rec.mean_slippage_points == pytest.approx(2.0)
    assert list(rec.trades["status"]) == ["matched", "paper_only", "ea_only"]

    exit_late = journal.copy()
    exit_late.loc[3, "time"] = t0 + timedelta(hours=4, minutes=10)
    rec = reconcile(paper, exit_late, point=POINT, now=t0 + timedelta(hours=10))
    assert rec.exit_mismatches == 1


def test_reconcile_without_journal() -> None:
    paper = _paper((utc(2026, 12, 1, 8), 1, 1.1, None, None))
    rec = reconcile(paper, _journal([]), point=POINT, now=utc(2026, 12, 2))
    assert rec.since is None
    assert rec.trades.empty
    assert (rec.matched, rec.paper_only) == (0, 0)


# ---------------------------------------------------------------- service on real storage


def _service(context: bootstrap.AppContext, now: list[datetime]) -> TrackingService:
    return TrackingService(
        store=SqlTrackingRepository(context.engine),
        versions=SqlRegistryRepository(context.engine),
        studies=SqlResearchRepository(context.engine),
        artifacts=ParquetResearchArtifacts(context.settings.paths.research_dir),
        bars=ParquetBarStore(context.settings.paths.market_data_dir),
        catalog=SqlMarketDataRepository(context.engine),
        journals=EaJournals(context.settings.mt5.common_files_dir),
        updater=None,
        expectation_config=ExpectationConfig(simulations=500),
        clock=lambda: now[0],
    )


def _version(context: bootstrap.AppContext) -> int:
    study = research_service(context).run_study("EURUSD", walk_forward=SHORT, search=SEARCH)
    registry = RegistryService(
        store=SqlRegistryRepository(context.engine),
        studies=SqlResearchRepository(context.engine),
        artifacts=ParquetResearchArtifacts(context.settings.paths.research_dir),
        snapshots=SqlMarketDataRepository(context.engine),
        code_version="test",
        parity=lambda *_: pytest.fail("no parity here"),
    )
    return registry.create_from_study(study.study_id, actor="tester", channel=Channel.CLI).id


def _server_seconds(when: pd.Timestamp) -> int:
    return int(pd.Timestamp(utc_to_server(when.to_pydatetime())).value // 10**9)


def _write_journal(path: Path, rows: list[tuple[pd.Timestamp, str, int, float, str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(
        [
            (_server_seconds(t), event, d, 0, price, 0.01, 0.0, 0.0, reason, detail)
            for t, event, d, price, reason, detail in rows
        ],
        columns=JOURNAL_COLUMNS,
    )
    frame.to_csv(path, index=False)


def test_tracking_service(ctx: bootstrap.AppContext) -> None:  # noqa: F811, PLR0915
    version_id = _version(ctx)
    now = [utc(2017, 3, 1, 10, 30)]
    service = _service(ctx, now)
    assert service.tracked() == []  # a Draft is not tracked unless added
    with pytest.raises(TrackingError, match="reason"):
        service.add(version_id, actor="tester", reason=" ")
    with pytest.raises(TrackingError, match="no strategy version"):
        service.add(99, actor="tester", reason="x")
    tracked = service.add(version_id, actor="tester", reason="plumbing test")
    assert tracked.started_at == utc(2017, 3, 1, 11)
    assert tracked.journal_stem == "trend_eurusd_1.0.0"
    with pytest.raises(TrackingError, match="already tracked"):
        service.add(version_id, actor="tester", reason="again")
    audit = SqlRegistryRepository(ctx.engine).audit(version_id)
    assert audit[-1].action == "tracking_added"

    now[0] = utc(2018, 1, 1)
    report = service.run(update=True)  # no updater wired: stored bars only
    assert report.ok
    [status] = report.versions
    assert status.paper_trades > 0
    assert status.reconciliation.since is None
    paper = service.paper(version_id)
    assert len(paper) == status.paper_trades
    assert (paper["entry_time"] >= pd.Timestamp(tracked.started_at)).all()  # forward only

    first = paper.iloc[0]
    journal_file = (
        ctx.settings.mt5.common_files_dir / "fxapp" / "journal" / "trend_eurusd_1.0.0.csv"
    )
    ea_in = first["entry_time"] + timedelta(seconds=3)
    rows = [
        (pd.Timestamp(tracked.started_at), "init", 0, 0.0, "", ""),
        (ea_in, "deal_in", int(first["direction"]), float(first["entry_price"]), "", "position=1"),
        (ea_in + timedelta(minutes=1), "halted", 0, 0.0, "RK-02", "test"),
    ]
    _write_journal(journal_file, rows)
    status = service.status(version_id)
    assert status.new_journal_lines == 3
    rec = status.reconciliation
    assert rec.matched == 1
    assert rec.paper_only == status.paper_trades - 1
    assert rec.mean_entry_diff_points == pytest.approx(0.0)
    kinds = {a.kind for a in service.alerts()}
    assert {"ea_halted", "signal_mismatch"} <= kinds

    evidence = service.demo_evidence(version_id)  # G-5 input
    assert evidence.since == rec.since.isoformat() if rec.since else False
    assert evidence.ea_trades == 1
    assert evidence.critical_events == 1  # the "halted" line
    assert evidence.unreconciled == rec.paper_only + rec.ea_only + rec.exit_mismatches
    assert rec.since is not None
    assert evidence.weeks == pytest.approx((now[0] - rec.since) / timedelta(weeks=1))
    assert evidence.paper_trades == status.paper_trades
    assert evidence.expectancy_band_low is not None
    assert len(service.journal(version_id)) == 3
    with pytest.raises(TrackingError, match="not tracked"):
        service.journal(99)

    again = service.run(update=False)
    assert again.ok
    assert again.versions[0].new_alerts == 0  # same conditions: no new alerts
    assert again.versions[0].new_journal_lines == 0

    _write_journal(journal_file, rows[:1])  # replaced by a shorter file
    service.run(update=False)
    assert "journal_truncated" in {a.kind for a in service.alerts()}

    alert = service.alerts()[0]
    service.acknowledge(alert.id, actor="owner")
    with pytest.raises(TrackingError, match="no open alert"):
        service.acknowledge(alert.id, actor="owner")
    assert alert.id not in {a.id for a in service.alerts()}
    assert alert.id in {a.id for a in service.alerts(open_only=False)}
    runs = service.runs(10)
    assert [r.status for r in runs] == ["ok", "ok", "ok"]
    assert runs[0].details["versions"] == [version_id]


def test_failures_are_recorded_and_the_run_goes_on(ctx: bootstrap.AppContext) -> None:  # noqa: F811
    version_id = _version(ctx)
    now = [utc(2017, 3, 1, 10, 30)]
    service = _service(ctx, now)
    service.add(version_id, actor="tester", reason="test")

    def broken(_symbols: object) -> None:
        raise RuntimeError("terminal not running")

    service._updater = broken  # the updater is wired once in bootstrap
    now[0] = utc(2017, 6, 1)
    report = service.run()
    assert not report.ok
    assert report.update_error == "terminal not running"
    assert report.versions  # tracked on the stored bars anyway
    assert service.runs(1)[0].status == "failed"
    assert "tracking_error" in {a.kind for a in service.alerts()}


def test_watch_runs_after_each_hour_close(ctx: bootstrap.AppContext) -> None:  # noqa: F811
    version_id = _version(ctx)
    now = [utc(2017, 3, 1, 10, 30)]
    service = _service(ctx, now)
    service.add(version_id, actor="tester", reason="test")
    reports: list[bool] = []

    def sleep(seconds: float) -> None:
        now[0] += timedelta(seconds=max(seconds, 600))

    service.watch(
        should_stop=lambda: len(reports) >= 2,
        sleep=sleep,
        on_run=lambda r: reports.append(r.ok),
        update=False,
    )
    assert reports == [True, True]
    assert now[0] >= utc(2017, 3, 1, 11) + CLOSE_DELAY


# ---------------------------------------------------------------- CLI


def test_track_commands(
    ctx: bootstrap.AppContext,  # noqa: F811
    config_file: object,
    capsys: pytest.CaptureFixture[str],
) -> None:
    version_id = _version(ctx)
    cfg = ["--config", str(config_file)]
    assert main([*cfg, "track", "status"]) == 0
    assert "no version is tracked" in capsys.readouterr().out
    with pytest.raises(SystemExit):  # --reason is required
        main([*cfg, "track", "add", str(version_id)])
    capsys.readouterr()
    assert main([*cfg, "track", "add", str(version_id), "--reason", "plumbing"]) == 0
    assert "trend_eurusd_1.0.0.csv" in capsys.readouterr().out
    assert main([*cfg, "track", "add", str(version_id), "--reason", "again"]) == 1
    assert "already tracked" in capsys.readouterr().err
    assert main([*cfg, "track", "run", "--no-update"]) == 0
    assert "tracking run #1" in capsys.readouterr().out
    assert main([*cfg, "track", "report", str(version_id)]) == 0
    assert "no journal yet" in capsys.readouterr().out
    assert main([*cfg, "track", "status"]) == 0
    out = capsys.readouterr().out
    assert "plumbing" in out
    assert "ok" in out
    assert main([*cfg, "track", "alerts"]) == 0
    assert "no open alert" in capsys.readouterr().out
    assert main([*cfg, "track", "alerts", "--ack", "5"]) == 1
    assert "no open alert 5" in capsys.readouterr().err
    assert main([*cfg, "track", "report", "42"]) == 1
    assert "not tracked" in capsys.readouterr().err
