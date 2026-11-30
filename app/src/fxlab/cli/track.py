"""``fxlab track`` commands (M8): shadow tracking, journal reconciliation, alerts.

Times are printed in UTC. Nothing here changes a version, an EA or the terminal: alerts only
suggest an action (FR-54).
"""

from __future__ import annotations

import argparse
import getpass
import math
import signal
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from fxlab import bootstrap
from fxlab.services.tracking import RunReport, VersionStatus

Handler = Callable[[bootstrap.AppContext, argparse.Namespace], int]
PrintTable = Callable[[Sequence[str], Sequence[Sequence[object]]], None]
PrintRows = Callable[[dict[str, str]], None]


def _num(value: float | None, digits: int = 2) -> str:
    if value is None or math.isnan(value):
        return "-"
    return f"{value:.{digits}f}"


def _utc(value: Any) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "-"
    try:
        return f"{value.astimezone(UTC):%Y-%m-%d %H:%M}"
    except (AttributeError, ValueError):
        return "-"


def _records(frame: Any) -> list[dict[str, Any]]:
    return [{str(k): v for k, v in r.items()} for r in frame.to_dict("records")]


def _summary(report: RunReport, print_table: PrintTable) -> None:
    stamp = f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC"
    print(f"tracking run #{report.run_id} at {stamp}: {'ok' if report.ok else 'FAILED'}")
    if report.update_error:
        print(f"  market data update failed: {report.update_error}")
    for version_id, error in report.errors.items():
        print(f"  version #{version_id}: {error}")
    if report.versions:
        print_table(
            ("version", "since", "paper", "open", "exp R", "win", "DD %", "EA fills", "diff",
             "new alerts"),
            [_row(s) for s in report.versions],
        )  # fmt: skip


def _row(s: VersionStatus) -> tuple[object, ...]:
    rec = s.reconciliation
    return (
        f"#{s.version.id} {s.version.strategy_id} {s.version.semver}",
        _utc(s.tracked.started_at),
        s.paper_trades,
        "yes" if s.open_trade else "no",
        _num(s.record.expectancy_r, 3),
        _num(s.record.win_rate),
        _num(s.record.max_drawdown_pct, 1),
        f"{rec.matched} matched" if rec.since else "no journal",
        f"{rec.paper_only}/{rec.ea_only}" if rec.since else "-",
        s.new_alerts,
    )


def track_run(print_table: PrintTable) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        report = bootstrap.tracking_service(ctx).run(update=not args.no_update)
        _summary(report, print_table)
        return 0 if report.ok else 1

    return handler


def track_watch(print_table: PrintTable) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        stop = {"flag": False}

        def request_stop(_signum: int, _frame: object) -> None:
            stop["flag"] = True

        previous = signal.signal(signal.SIGINT, request_stop)
        print("tracking after every H1 close; Ctrl+C stops", file=sys.stderr)
        try:
            bootstrap.tracking_service(ctx).watch(
                should_stop=lambda: stop["flag"],
                sleep=time.sleep,
                on_run=lambda report: _summary(report, print_table),
                update=not args.no_update,
            )
        finally:
            signal.signal(signal.SIGINT, previous)
        print("stopped", file=sys.stderr)
        return 0

    return handler


def track_add(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
    tracked = bootstrap.tracking_service(ctx).add(
        args.version_id, actor=getpass.getuser(), reason=args.reason
    )
    print(
        f"version #{tracked.version_id} tracked from {_utc(tracked.started_at)} UTC; "
        f"EA journal fxapp/journal/{tracked.journal_stem}.csv"
    )
    return 0


def track_status(print_table: PrintTable, print_rows: PrintRows) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        service = bootstrap.tracking_service(ctx)
        runs = service.runs(args.runs)
        if runs:
            print_table(
                ("run", "started UTC", "finished UTC", "status", "error"),
                [(r.id, _utc(r.started_at), _utc(r.finished_at), r.status, r.error or "-")
                 for r in runs],
            )  # fmt: skip
        else:
            print("no tracking run yet")
        print()
        tracked = service.tracked()
        if not tracked:
            print("no version is tracked")
        for version, t in tracked:
            print_rows(
                {
                    "version": f"#{version.id} {version.strategy_id} {version.semver} "
                    f"({version.state})",
                    "tracked since": f"{_utc(t.started_at)} UTC",
                    "EA journal": f"fxapp/journal/{t.journal_stem}.csv",
                    "added by": t.added_by + (f" ({t.reason})" if t.reason else ""),
                }
            )
        return 0

    return handler


def track_report(print_table: PrintTable, print_rows: PrintRows) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        s = bootstrap.tracking_service(ctx).status(args.version_id)
        rec, exp = s.reconciliation, s.expected
        band = (lambda b: f"[{_num(b.low, 3)}, {_num(b.high, 3)}]") if exp else None
        print_rows(
            {
                "version": f"#{s.version.id} {s.version.strategy_id} {s.version.semver}",
                "tracked since": f"{_utc(s.tracked.started_at)} UTC",
                "paper trades": f"{s.paper_trades} closed" + (", 1 open" if s.open_trade else ""),
                "expectancy R": _num(s.record.expectancy_r, 3)
                + (f"  OOS band {band(exp.expectancy_r)}" if exp and band else ""),
                "win rate": _num(s.record.win_rate)
                + (f"  OOS band {band(exp.win_rate)}" if exp and band else ""),
                "max drawdown %": _num(s.record.max_drawdown_pct, 1)
                + (f"  Monte Carlo limit {_num(exp.max_drawdown_pct, 1)}" if exp else ""),
                "EA journal since": f"{_utc(rec.since)} UTC" if rec.since else "no journal yet",
                "reconciliation": f"{rec.matched} matched, {rec.paper_only} not traded by the "
                f"EA, {rec.ea_only} EA-only, {rec.exit_mismatches} exits differ",
                "entry diff / slippage": f"{_num(rec.mean_entry_diff_points, 1)} / "
                f"{_num(rec.mean_slippage_points, 1)} points (positive = EA worse)",
            }
        )
        if not rec.trades.empty:
            print()
            print_table(
                ("entry UTC", "dir", "status", "paper", "EA", "diff pt", "slip pt", "exit"),
                [
                    (_utc(r["entry_bar"]), int(r["direction"]), r["status"],
                     _num(r["entry_price"], 5), _num(r["ea_entry"], 5),
                     _num(r["entry_diff_points"], 1), _num(r["slippage_points"], 1),
                     r["exit_reason"] if isinstance(r["exit_reason"], str) else "open")
                    for r in _records(rec.trades)
                ],
            )  # fmt: skip
        return 0

    return handler


def track_alerts(print_table: PrintTable) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        service = bootstrap.tracking_service(ctx)
        if args.ack is not None:
            service.acknowledge(args.ack, actor=getpass.getuser())
            print(f"alert {args.ack} acknowledged")
            return 0
        rows = service.alerts(open_only=not args.all)
        if not rows:
            print("no open alert" if not args.all else "no alert")
            return 0
        print_table(
            ("id", "created UTC", "severity", "kind", "message", "suggestion", "acknowledged"),
            [(a.id, _utc(a.created_at), a.severity, a.kind, a.message, a.suggestion,
              f"{a.acknowledged_by} {_utc(a.acknowledged_at)}" if a.acknowledged_at else "-")
             for a in rows],
        )  # fmt: skip
        return 0

    return handler


def add_commands(commands: Any, print_table: PrintTable, print_rows: PrintRows) -> None:
    """Register ``track`` on the top-level subparsers."""
    track = commands.add_parser("track", help="shadow tracking and EA reconciliation (M8)")
    cmds = track.add_subparsers(dest="track_command", required=True, metavar="COMMAND")
    for name, help_text, factory in (
        ("run", "one tracking pass: data update, paper trades, journal, alerts", track_run),
        ("watch", "a tracking pass after every H1 close until Ctrl+C", track_watch),
    ):
        cmd = cmds.add_parser(name, help=help_text)
        cmd.add_argument(
            "--no-update", action="store_true", help="use stored bars (MT5 not needed)"
        )
        cmd.set_defaults(handler=factory(print_table))
    add = cmds.add_parser("add", help="track a version outside the tracked states (shadow)")
    add.add_argument("version_id", type=int)
    add.add_argument("--reason", required=True)
    add.set_defaults(handler=track_add)
    status = cmds.add_parser("status", help="recent runs and tracked versions")
    status.add_argument("--runs", type=int, default=10, help="runs to show")
    status.set_defaults(handler=track_status(print_table, print_rows))
    report = cmds.add_parser("report", help="paper vs expectation and EA reconciliation")
    report.add_argument("version_id", type=int)
    report.set_defaults(handler=track_report(print_table, print_rows))
    alerts = cmds.add_parser("alerts", help="open alerts; --ack ID acknowledges one")
    alerts.add_argument("--all", action="store_true", help="include acknowledged alerts")
    alerts.add_argument("--ack", type=int, metavar="ID")
    alerts.set_defaults(handler=track_alerts(print_table))
