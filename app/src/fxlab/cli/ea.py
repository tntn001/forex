"""``fxlab ea test`` (M7): the FxTemplateEA scenarios in the MT5 Strategy Tester."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any

from fxlab import bootstrap
from fxlab.services.ea_tests import DEFAULT_FROM, DEFAULT_TO, Scenario, scenarios

Handler = Callable[[bootstrap.AppContext, argparse.Namespace], int]
PrintTable = Callable[[Sequence[str], Sequence[Sequence[object]]], None]


def _progress(scenario: Scenario) -> None:
    print(f"  running {scenario.name} ...", file=sys.stderr)


def ea_test(print_table: PrintTable) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        results = bootstrap.ea_test_service(ctx).run(
            args.symbol, args.start, args.end, only=args.only or (), progress=_progress
        )
        print_table(
            ("scenario", "covers", "result", "detail"),
            [
                (
                    r.scenario.name,
                    r.scenario.covers,
                    "PASS" if r.passed else "FAIL",
                    "; ".join(r.failures) or r.scenario.description,
                )
                for r in results
            ],
        )
        failed = sum(not r.passed for r in results)
        print(f"\n{len(results) - failed}/{len(results)} scenarios passed")
        return 1 if failed else 0

    return handler


def ea_list(print_table: PrintTable) -> Handler:
    def handler(_ctx: bootstrap.AppContext, _args: argparse.Namespace) -> int:
        print_table(
            ("scenario", "covers", "description"),
            [(s.name, s.covers, s.description) for s in scenarios()],
        )
        return 0

    return handler


def add_commands(commands: Any, print_table: PrintTable) -> None:
    """Register ``ea`` on the top-level subparsers."""
    ea = commands.add_parser("ea", help="template EA checks in the Strategy Tester (M7)")
    cmds = ea.add_subparsers(dest="ea_command", required=True, metavar="COMMAND")
    test = cmds.add_parser(
        "test", help="run the EA scenarios (config errors, every RK limit); close MT5 first"
    )
    test.add_argument("-s", "--symbol", default="EURUSD")
    test.add_argument(
        "--from", dest="start", type=date.fromisoformat, default=DEFAULT_FROM,
        help=f"first day, server time (default {DEFAULT_FROM})",
    )  # fmt: skip
    test.add_argument(
        "--to", dest="end", type=date.fromisoformat, default=DEFAULT_TO,
        help=f"end day, exclusive (default {DEFAULT_TO})",
    )  # fmt: skip
    test.add_argument("--only", action="append", metavar="NAME", help="one scenario (repeatable)")
    test.set_defaults(handler=ea_test(print_table))
    cmds.add_parser("list", help="the EA scenarios").set_defaults(handler=ea_list(print_table))
