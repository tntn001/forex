"""``fxlab screen`` and ``fxlab research`` commands (M5). Times are printed in UTC."""

from __future__ import annotations

import argparse
import math
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from fxlab import bootstrap
from fxlab.research.optimize import default_workers
from fxlab.research.walkforward import WalkForwardConfig
from fxlab.services.research import SearchSpec

Handler = Callable[[bootstrap.AppContext, argparse.Namespace], int]
PrintTable = Callable[[Sequence[str], Sequence[Sequence[object]]], None]
PrintRows = Callable[[dict[str, str]], None]
_WF = WalkForwardConfig()


def _day(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return f"{value.astimezone(UTC):%Y-%m-%d}"


def _num(value: Any, digits: int = 2, pct: bool = False) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "-"
    if isinstance(value, float) and math.isinf(value):
        return "inf"
    return f"{value * 100:.{digits}f}%" if pct else f"{value:.{digits}f}"


def _params(params: Mapping[str, float] | None) -> str:
    if not params:
        return "-"
    return " ".join(f"{k}={v:g}" for k, v in params.items())


class _Progress:
    """Prints "done/total" to stderr at most twice a second."""

    def __init__(self) -> None:
        self._last = 0.0

    def __call__(self, done: int, total: int) -> None:
        now = time.monotonic()
        if done == total or now - self._last >= 0.5:
            self._last = now
            end = "\n" if done == total else ""
            print(f"\r  parameter sets evaluated: {done}/{total}", end=end, file=sys.stderr)


def screen(print_table: PrintTable) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        report = bootstrap.screening_service(ctx).run(args.symbol, snapshot=args.snapshot)
        print(
            f"pair screening #{report.screening_id}  snapshot {report.snapshot.content_hash[:12]}"
            f"  window {_day(report.window_from)} .. {_day(report.window_to)}"
        )
        print_table(
            (
                "rank",
                "symbol",
                "score",
                "status",
                "cost/ATR",
                "feasible",
                "ATR %",
                "ATR CV",
                "switch/mo",
                "gap p95/ATR",
                "quality",
                "VR(24)",
                "Hurst",
                "trend %",
            ),
            [
                (
                    p.rank,
                    p.metrics.symbol,
                    _num(p.score),
                    "ok" if p.passed else ",".join(p.rejections),
                    _num(p.metrics.cost_ratio, 3),
                    _num(p.metrics.feasible_signal_share, 0, pct=True),
                    _num(p.metrics.atr_pct_median, 3),
                    _num(p.metrics.atr_cv_monthly),
                    _num(p.metrics.regime_switches_per_month, 0),
                    _num(p.metrics.weekend_gap_p95_atr),
                    _num(p.metrics.quality_score, 4),
                    _num(p.metrics.variance_ratio),
                    _num(p.metrics.hurst),
                    _num(p.metrics.trend_share, 0, pct=True),
                )
                for p in report.pairs
            ],
        )
        return 0

    return handler


def _show_study(
    ctx: bootstrap.AppContext, study_id: int, print_table: PrintTable, print_rows: PrintRows
) -> None:
    study, windows = bootstrap.research_service(ctx).study(study_id)
    print(
        f"study #{study.id}  {study.symbol}  {study.strategy_family}  {study.status}"
        + (f"  ({study.error})" if study.error else "")
    )
    if study.status != "completed":
        return
    print_table(
        (
            "win",
            "IS from",
            "OOS from",
            "OOS to",
            "parameters",
            "IS score",
            "IS n",
            "OOS n",
            "OOS PF",
            "OOS net",
        ),
        [
            (
                w["idx"],
                _day(w["is_from"]),
                _day(w["oos_from"]),
                _day(w["oos_to"]),
                _params(w["best_params"]),
                _num(w["is_score"]),
                (w["is_metrics"] or {}).get("trades", "-"),
                w["oos_metrics"]["trades"],
                _num(w["oos_metrics"]["profit_factor"]),
                _num(w["oos_metrics"]["net_profit"]),
            )
            for w in windows
        ],
    )
    oos = study.oos_metrics or {}
    summary = study.summary or {}
    print()
    print_rows(
        {
            "parameter sets tried": str(study.n_trials),
            "OOS joined (100 USD)": (
                f"{oos.get('trades')} trades, PF {_num(oos.get('profit_factor'))}, "
                f"expectancy {_num(oos.get('expectancy_r'), 3)} R, "
                f"net {_num(oos.get('net_profit'))} USD, "
                f"max DD {_num(oos.get('max_drawdown_pct'), 1)}%"
            ),
            "RK-03 drawdown limit hit": (
                _day(summary["dd_limit_hit_at"]) if summary.get("dd_limit_hit_at") else "never"
            ),
            "profitable OOS windows": _num(summary.get("profitable_oos_share"), 0, pct=True),
            "OOS / IS efficiency": _num(summary.get("oos_is_efficiency")),
            "holdout": f"{_day(study.holdout_from)} .. {_day(study.holdout_to)} (locked)",
            "candidate (final IS)": (
                f"{_params(study.final_params)}  score {_num(study.final_score)}"
            ),
        }
    )


def research_run(print_table: PrintTable, print_rows: PrintRows) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        search = SearchSpec(
            method="random" if args.random else "grid", count=args.random or 0, seed=args.seed
        )
        walk_forward = WalkForwardConfig(
            holdout_fraction=args.holdout,
            is_months=args.is_months,
            oos_months=args.oos_months,
            anchored=args.anchored,
            min_is_trades=args.min_trades,
        )
        report = bootstrap.research_service(ctx).run_study(
            args.symbol,
            family=args.family,
            walk_forward=walk_forward,
            search=search,
            snapshot=args.snapshot,
            workers=args.workers,
            progress=_Progress(),
        )
        _show_study(ctx, report.study_id, print_table, print_rows)
        return 0

    return handler


def research_show(print_table: PrintTable, print_rows: PrintRows) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        _show_study(ctx, args.study_id, print_table, print_rows)
        return 0

    return handler


def research_holdout(print_rows: PrintRows) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        if not args.confirm:
            print(
                "the holdout can be run only once per candidate (FR-44); add --confirm to run it",
                file=sys.stderr,
            )
            return 2
        report = bootstrap.research_service(ctx).run_holdout(args.study_id)
        m = report.metrics
        print(f"holdout of study #{report.study.id}  {report.study.symbol}  (run once, now locked)")
        print_rows(
            {
                "candidate": _params(report.study.final_params),
                "period": f"{_day(report.study.holdout_from)} .. {_day(report.study.holdout_to)}",
                "trades": str(m.trades),
                "profit factor": _num(m.profit_factor),
                "expectancy": f"{_num(m.expectancy_r, 3)} R / {_num(m.expectancy_money)} USD",
                "max drawdown": f"{_num(m.max_drawdown_pct, 1)}%",
                "net profit": f"{_num(m.net_profit)} USD" + (" (halted)" if m.halted else ""),
            }
        )
        return 0

    return handler


def add_commands(commands: Any, print_table: PrintTable, print_rows: PrintRows) -> None:
    """Register ``screen`` and ``research`` on the top-level subparsers."""
    screen_cmd = commands.add_parser("screen", help="rank pairs by tradability (FR-10..FR-16)")
    screen_cmd.add_argument("-s", "--symbol", action="append", help="symbol (repeatable)")
    screen_cmd.add_argument("--snapshot", help="snapshot hash prefix (default: newest)")
    screen_cmd.set_defaults(handler=screen(print_table))

    research = commands.add_parser("research", help="walk-forward studies and the holdout")
    cmds = research.add_subparsers(dest="research_command", required=True, metavar="COMMAND")
    run = cmds.add_parser("run", help="optimise and validate walk-forward (FR-40..FR-45)")
    run.add_argument("-s", "--symbol", required=True)
    run.add_argument("--family", default="trend", help="strategy family (default: trend)")
    run.add_argument("--snapshot", help="snapshot hash prefix (default: newest)")
    run.add_argument(
        "--random", type=int, metavar="N", help="random search of N sets (default: full grid)"
    )
    run.add_argument("--seed", type=int, default=0, help="random search seed")
    run.add_argument("--workers", type=int, default=default_workers(), help="processes")
    run.add_argument(
        "--holdout", type=float, default=_WF.holdout_fraction, help="holdout share of the bars"
    )
    run.add_argument("--is-months", type=int, default=_WF.is_months)
    run.add_argument("--oos-months", type=int, default=_WF.oos_months)
    run.add_argument("--anchored", action="store_true", help="anchored instead of rolling IS")
    run.add_argument("--min-trades", type=int, default=_WF.min_is_trades, help="minimum IS trades")
    run.set_defaults(handler=research_run(print_table, print_rows))

    show = cmds.add_parser("show", help="show a stored study")
    show.add_argument("study_id", type=int)
    show.set_defaults(handler=research_show(print_table, print_rows))

    holdout = cmds.add_parser("holdout", help="run the study's candidate on the holdout, once")
    holdout.add_argument("study_id", type=int)
    holdout.add_argument("--confirm", action="store_true", help="confirm the one-time run")
    holdout.set_defaults(handler=research_holdout(print_rows))
