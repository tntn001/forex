"""``fxlab`` command line entry point (FR-99). Times are printed in UTC."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, time
from pathlib import Path

import fxlab
from fxlab import bootstrap
from fxlab.backtest.parity import MAX_PNL_DIFF, MIN_MATCH
from fxlab.cli import ea as ea_cli
from fxlab.cli import registry as registry_cli
from fxlab.cli import research as research_cli
from fxlab.cli import track as track_cli
from fxlab.config import CONFIG_ENV_VAR, ConfigError
from fxlab.domain.server_time import server_utc_offset
from fxlab.export.package import ExportError
from fxlab.indicators.parity import TOLERANCE
from fxlab.marketdata.ports import GatewayError
from fxlab.registry.lifecycle import TransitionError
from fxlab.research.optimize import ResearchCancelled
from fxlab.research.walkforward import WalkForwardError
from fxlab.services.ea_tests import EaTestError
from fxlab.services.indicator_parity import ParityError
from fxlab.services.market_data import MarketDataError, MarketDataService
from fxlab.services.market_terms import ResearchInputError
from fxlab.services.registry import RegistryError
from fxlab.services.research import ResearchError
from fxlab.services.strategy_parity import StrategyParityError
from fxlab.services.tracking import TrackingError

# A handler returns the process exit code.
Handler = Callable[[bootstrap.AppContext, argparse.Namespace], int]


def _utc(value: datetime | None) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M Z") if value else "-"


def _day(text: str) -> datetime:
    return datetime.combine(date.fromisoformat(text), time(), tzinfo=UTC)


def _print_table(header: Sequence[str], rows: Sequence[Sequence[object]]) -> None:
    cells = [[str(c) for c in header], *([str(c) for c in row] for row in rows)]
    widths = [max(len(row[i]) for row in cells) for i in range(len(header))]
    for row in cells:
        print(
            "  ".join(
                c.rjust(w) if i else c.ljust(w)
                for i, (c, w) in enumerate(zip(row, widths, strict=True))
            )
        )


def _print_rows(rows: dict[str, str]) -> None:
    width = max(map(len, rows))
    for key, value in rows.items():
        print(f"{key:<{width}}  {value}")


# ---------------------------------------------------------------------- commands


def _info(ctx: bootstrap.AppContext, _args: argparse.Namespace) -> int:
    settings = ctx.settings
    _print_rows(
        {
            "version": str(ctx.code_version),
            "config file": str(settings.source_file) if settings.source_file else "(defaults)",
            "data dir": str(settings.paths.data_dir),
            "database": str(settings.paths.database_file),
            "log dir": str(settings.paths.log_dir),
            "schema revision": ctx.schema_revision() or "(none)",
        }
    )
    return 0


def _with_market_data(action: Callable[[MarketDataService, argparse.Namespace], None]) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        service = bootstrap.market_data_service(ctx)
        try:
            action(service, args)
        finally:
            service.close()
        return 0

    return handler


def _mt5_status(service: MarketDataService, _args: argparse.Namespace) -> None:
    status = service.terminal_status()
    expected = server_utc_offset(datetime.now(UTC))
    measured = status.measured_server_offset
    if measured is None:
        offset = f"expected {expected}; not measurable (market closed)"
    else:
        verdict = "OK" if measured == expected else "MISMATCH - check server time rule"
        offset = f"measured {measured}, expected {expected}: {verdict}"
    _print_rows(
        {
            "company": status.company,
            "server": status.server,
            "terminal build": str(status.terminal_build),
            "account currency": status.account_currency,
            "leverage": f"1:{status.leverage}",
            "balance": f"{status.balance:.2f}",
            "margin mode": status.margin_mode,
            "algo trading": "enabled" if status.algo_trading_enabled else "disabled",
            "server UTC offset": offset,
        }
    )


def _data_update(service: MarketDataService, args: argparse.Namespace) -> None:
    results = service.update(args.symbol)
    _print_table(
        ("symbol", "added", "revised", "terms changed", "first bar", "last bar"),
        [
            (
                r.symbol,
                r.added,
                r.revised,
                "yes" if r.spec_changed else "no",
                _utc(r.first_bar),
                _utc(r.last_bar),
            )
            for r in results
        ],
    )


def _data_status(service: MarketDataService, args: argparse.Namespace) -> None:
    _print_table(
        ("symbol", "bars", "first bar", "last bar"),
        [
            (r.symbol, r.bars, _utc(r.first_bar), _utc(r.last_bar))
            for r in service.status(args.symbol)
        ],
    )


def _data_spread(service: MarketDataService, args: argparse.Namespace) -> None:
    for profile in service.sample_spreads(args.symbol, args.days):
        period = f"{_utc(profile.from_utc)} .. {_utc(profile.to_utc)}"
        print(f"\n{profile.symbol}  ticks {period}  (spread in points)")
        _print_table(
            ("hour UTC", "ticks", "mean", "median", "p90", "p99", "max"),
            [
                (
                    f"{h.hour_utc:02d}",
                    h.ticks,
                    h.mean_points,
                    h.median_points,
                    h.p90_points,
                    h.p99_points,
                    h.max_points,
                )
                for h in profile.hours
            ],
        )


def _data_snapshot(service: MarketDataService, args: argparse.Namespace) -> None:
    result = service.create_snapshot(args.symbol, args.start, args.end)
    record = result.record
    _print_rows(
        {
            "snapshot": f"#{record.id}" + ("" if result.created else " (already existed)"),
            "content hash": record.content_hash,
            "range": f"{_utc(record.from_utc)} .. {_utc(record.to_utc)}",
            "bars": str(record.bars),
            "location": record.location,
        }
    )
    print()
    _print_table(
        (
            "symbol",
            "bars",
            "missing",
            "holiday",
            "dup",
            "bad OHLC",
            "jumps",
            "wkend gaps",
            "gap max pip",
            "gap p95 pip",
            "score",
        ),
        [
            (
                r.symbol,
                r.bars,
                r.missing_bars,
                r.holiday_bars,
                r.duplicate_bars,
                r.invalid_ohlc,
                r.price_jumps,
                r.weekend_gaps,
                r.weekend_gap_max_pips,
                r.weekend_gap_p95_pips,
                f"{r.score:.4f}",
            )
            for r in result.reports
        ],
    )


def _parity_indicators(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
    reports = bootstrap.indicator_parity_service(ctx).run(args.symbol)
    for report in reports:
        verdict = "PASS" if report.passed else "FAIL"
        print(
            f"\n{report.symbol}  {verdict}  bars exported {report.exported_bars}, "
            f"matched {report.matched_bars}, price mismatches {report.price_mismatches}"
        )
        _print_table(
            ("indicator", "bars", "max |diff|", "worst at", "result"),
            [
                (
                    c.column,
                    c.compared,
                    f"{c.max_abs_diff:.3e}",
                    _utc(c.worst_at.to_pydatetime()) if c.worst_at is not None else "-",
                    "ok" if c.passed else "FAIL",
                )
                for c in report.columns
            ],
        )
    passed = all(r.passed for r in reports)
    print(f"\nTolerance {TOLERANCE:g}: {'all indicators match MT5' if passed else 'MISMATCH'}")
    return 0 if passed else 1


def _parity_strategy(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
    service = bootstrap.strategy_parity_service(ctx, launch=not args.no_run)
    result = service.run(args.symbol, args.start, args.end, launch=not args.no_run)
    report = result.report
    print(
        f"{report.symbol}  {'PASS' if report.passed else 'FAIL'}  (G-4: entries and exits "
        f">= {MIN_MATCH:.0%}, PnL difference <= {MAX_PNL_DIFF:.0%})"
    )
    _print_rows(
        {
            "trades python / EA": f"{report.python_trades} / {report.ea_trades}",
            "entries matched": f"{report.matched_entries} ({report.entry_match:.1%})",
            "exits matched": f"{report.matched_exits} ({report.exit_match:.1%})",
            "net PnL python / EA": f"{report.python_pnl:.2f} / {report.ea_pnl:.2f} USD",
            "PnL difference": f"{report.pnl_diff:.1%}",
            "skipped python": str(result.python_skipped or "-"),
            "skipped EA": str(result.ea_skipped or "-"),
        }
    )
    if not report.mismatches.empty:
        print("\nTrades that differ (times UTC):")
        mismatches = report.mismatches
        times = {
            c: mismatches[c].dt.strftime("%Y-%m-%d %H:%M Z").fillna("-")
            for c in ("entry_time", "exit_time_py", "exit_time_ea")
        }
        _print_table(
            ("entry", "dir", "exit python", "exit EA", "pnl python", "pnl EA"),
            list(
                zip(
                    times["entry_time"],
                    mismatches["direction"],
                    times["exit_time_py"],
                    times["exit_time_ea"],
                    mismatches["net_pnl_py"].round(2),
                    mismatches["net_pnl_ea"].round(2),
                    strict=True,
                )
            ),
        )
    return 0 if report.passed else 1


# ---------------------------------------------------------------------- parser


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fxlab", description="FX Lab command line.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {fxlab.__version__}")
    parser.add_argument(
        "--config",
        type=Path,
        help=f"settings file (TOML). Defaults to ${CONFIG_ENV_VAR}, else built-in defaults.",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    commands.add_parser(
        "info", help="show version, paths and database schema revision"
    ).set_defaults(handler=_info)

    mt5 = commands.add_parser("mt5", help="MT5 terminal (read-only)")
    mt5_cmds = mt5.add_subparsers(dest="mt5_command", required=True, metavar="COMMAND")
    mt5_cmds.add_parser("status", help="account, terminal and server time check").set_defaults(
        handler=_with_market_data(_mt5_status)
    )

    data = commands.add_parser("data", help="H1 market data")
    data_cmds = data.add_subparsers(dest="data_command", required=True, metavar="COMMAND")
    symbols = argparse.ArgumentParser(add_help=False)
    symbols.add_argument(
        "-s", "--symbol", action="append", help="symbol (repeatable); default: all configured"
    )

    data_cmds.add_parser(
        "update", parents=[symbols], help="download closed H1 bars and symbol terms from MT5"
    ).set_defaults(handler=_with_market_data(_data_update))
    data_cmds.add_parser(
        "status", parents=[symbols], help="stored bar range per symbol"
    ).set_defaults(handler=_with_market_data(_data_status))

    spread = data_cmds.add_parser(
        "spread", parents=[symbols], help="spread by hour of day from recent MT5 ticks"
    )
    spread.add_argument("--days", type=int, help="days of ticks to sample (default from settings)")
    spread.set_defaults(handler=_with_market_data(_data_spread))

    snapshot = data_cmds.add_parser(
        "snapshot",
        parents=[symbols],
        help="freeze stored bars into a hashed snapshot + quality report",
    )
    snapshot.add_argument("--from", dest="start", type=_day, help="first day (YYYY-MM-DD, UTC)")
    snapshot.add_argument(
        "--to", dest="end", type=_day, help="end day, exclusive (YYYY-MM-DD, UTC)"
    )
    snapshot.set_defaults(handler=_with_market_data(_data_snapshot))

    parity = commands.add_parser("parity", help="checks against MT5")
    parity_cmds = parity.add_subparsers(dest="parity_command", required=True, metavar="COMMAND")
    parity_cmds.add_parser(
        "indicators",
        parents=[symbols],
        help="compare Python indicators with the FxLabExportIndicators export (FR-25)",
    ).set_defaults(handler=_parity_indicators)
    strategy = parity_cmds.add_parser(
        "strategy",
        help="run FxLabSpikeEA in the MT5 Strategy Tester and compare with Python (G-4)",
    )
    strategy.add_argument("-s", "--symbol", required=True, help="symbol, e.g. EURUSD")
    strategy.add_argument(
        "--from",
        dest="start",
        type=date.fromisoformat,
        required=True,
        help="first day (YYYY-MM-DD, server time, as in the tester)",
    )
    strategy.add_argument(
        "--to",
        dest="end",
        type=date.fromisoformat,
        required=True,
        help="end day, exclusive (YYYY-MM-DD, server time)",
    )
    strategy.add_argument(
        "--no-run",
        action="store_true",
        help="compare the existing EA export instead of launching the tester",
    )
    strategy.set_defaults(handler=_parity_strategy)

    research_cli.add_commands(commands, _print_table, _print_rows)
    registry_cli.add_commands(commands, _print_table, _print_rows)
    ea_cli.add_commands(commands, _print_table)
    track_cli.add_commands(commands, _print_table, _print_rows)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        ctx = bootstrap.start(args.config)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        code: int = args.handler(ctx, args)
    except (
        GatewayError,
        MarketDataError,
        ParityError,
        StrategyParityError,
        ResearchError,
        ResearchInputError,
        WalkForwardError,
        RegistryError,
        TransitionError,
        ExportError,
        EaTestError,
        TrackingError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, ResearchCancelled):
        print("cancelled", file=sys.stderr)
        return 130
    finally:
        ctx.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
