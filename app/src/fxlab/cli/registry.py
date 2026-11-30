"""``fxlab version`` commands (M6): registry, gates, lifecycle, audit and export.

The CLI acts as the operating-system user on channel ``cli``. Human-only lifecycle steps
(Approved, Live) are refused here; they belong to the UI (FR-72).
"""

from __future__ import annotations

import argparse
import getpass
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date
from typing import Any

from fxlab import bootstrap
from fxlab.export.package import Mode
from fxlab.registry.lifecycle import Channel, Gate, State
from fxlab.services.registry import RegistryService

Handler = Callable[[bootstrap.AppContext, argparse.Namespace], int]
PrintTable = Callable[[Sequence[str], Sequence[Sequence[object]]], None]
PrintRows = Callable[[dict[str, str]], None]
CHANNEL = Channel.CLI


def _actor() -> str:
    return getpass.getuser()


def _params(params: Mapping[str, float]) -> str:
    return " ".join(f"{k}={v:g}" for k, v in params.items())


def _value(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.4g}"
    return "-" if value is None else str(value)


def _service(ctx: bootstrap.AppContext) -> RegistryService:
    return bootstrap.registry_service(ctx)


def _gate(text: str) -> Gate:
    normalized = text.upper().replace("-", "")
    for gate in Gate:
        if gate.name == normalized:
            return gate
    raise argparse.ArgumentTypeError(f"unknown gate {text!r} (G1..G4)")


def version_create(print_rows: PrintRows) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        v = _service(ctx).create_from_study(args.study, actor=_actor(), channel=CHANNEL)
        print_rows(
            {
                "version": f"#{v.id}  {v.strategy_id} {v.semver}",
                "state": str(v.state),
                "parameters": _params(v.params),
                "config hash": v.config_hash,
            }
        )
        return 0

    return handler


def version_list(print_table: PrintTable) -> Handler:
    def handler(ctx: bootstrap.AppContext, _args: argparse.Namespace) -> int:
        print_table(
            ("id", "strategy", "version", "state", "study", "parameters", "created UTC"),
            [
                (
                    v.id,
                    v.strategy_id,
                    v.semver,
                    v.state,
                    v.study_id,
                    _params(v.params),
                    f"{v.created_at.astimezone(UTC):%Y-%m-%d %H:%M}",
                )
                for v in _service(ctx).versions()
            ],
        )
        return 0

    return handler


def version_show(print_table: PrintTable, print_rows: PrintRows) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        service = _service(ctx)
        v = service.version(args.version_id)
        print_rows(
            {
                "version": f"#{v.id}  {v.strategy_id} {v.semver}",
                "state": str(v.state),
                "parameters": _params(v.params),
                "config hash": v.config_hash,
                "study / snapshot": f"#{v.study_id} / #{v.snapshot_id}",
                "code version": v.code_version,
            }
        )
        results = service.gate_results(v.id)
        if results:
            print()
            print_table(
                ("gate", "result", "evaluated UTC", "by", "accepted because"),
                [
                    (
                        r.gate,
                        "PASS" if r.passed else "FAIL",
                        f"{r.evaluated_at.astimezone(UTC):%Y-%m-%d %H:%M}",
                        r.actor,
                        r.override_reason or "-",
                    )
                    for r in results
                ],
            )
        return 0

    return handler


def version_gate(print_table: PrintTable) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        period = None
        if args.start or args.end:
            if not (args.start and args.end):
                print("error: --from and --to go together", file=sys.stderr)
                return 2
            period = (args.start, args.end)
        result = _service(ctx).evaluate(
            args.version_id,
            args.gate,
            actor=_actor(),
            channel=CHANNEL,
            launch=not args.no_run,
            period=period,
        )
        print(f"{result.gate}  {'PASS' if result.passed else 'FAIL'}")
        print_table(
            ("check", "value", "needs", "result"),
            [(c.name, _value(c.value), c.limit, "ok" if c.ok else "FAIL") for c in result.checks],
        )
        return 0 if result.passed else 1

    return handler


def version_accept(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
    _service(ctx).accept_failed_gate(
        args.version_id, args.gate, actor=_actor(), channel=CHANNEL, reason=args.reason
    )
    print(f"version #{args.version_id}: failed {args.gate} accepted ({args.reason})")
    return 0


def _state_change(action: Callable[[RegistryService, argparse.Namespace], Any]) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        v = action(_service(ctx), args)
        print(f"version #{v.id}  {v.strategy_id} {v.semver}: now {v.state}")
        return 0

    return handler


def _promote(service: RegistryService, args: argparse.Namespace) -> Any:
    return service.promote(args.version_id, actor=_actor(), channel=CHANNEL, reason=args.reason)


def _to(target: State) -> Callable[[RegistryService, argparse.Namespace], Any]:
    def action(service: RegistryService, args: argparse.Namespace) -> Any:
        return service.transition(
            args.version_id, target, actor=_actor(), channel=CHANNEL, reason=args.reason
        )

    return action


def version_export(print_rows: PrintRows) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        paths = ctx.settings.paths
        deploy = ctx.settings.mt5.common_files_dir / "fxapp" / "strategies" if args.deploy else None
        result = _service(ctx).export(
            args.version_id,
            mode=args.mode,
            account_login=args.account,
            out_dir=paths.export_dir,
            actor=_actor(),
            channel=CHANNEL,
            deploy_dir=deploy,
        )
        print_rows(
            {
                "folder": str(result.folder),
                "files": ", ".join(result.files),
                "deployed to": str(result.deployed_to) if result.deployed_to else "-",
            }
        )
        return 0

    return handler


def version_audit(print_table: PrintTable) -> Handler:
    def handler(ctx: bootstrap.AppContext, args: argparse.Namespace) -> int:
        print_table(
            ("at UTC", "actor", "channel", "action", "version", "reason", "details"),
            [
                (
                    f"{e.at.astimezone(UTC):%Y-%m-%d %H:%M:%S}",
                    e.actor,
                    e.channel,
                    e.action,
                    e.version_id if e.version_id is not None else "-",
                    e.reason or "-",
                    " ".join(f"{k}={v}" for k, v in e.details.items()) or "-",
                )
                for e in _service(ctx).audit(args.version_id)
            ],
        )
        return 0

    return handler


def add_commands(commands: Any, print_table: PrintTable, print_rows: PrintRows) -> None:
    """Register ``version`` on the top-level subparsers."""
    version = commands.add_parser("version", help="strategy registry, gates and export (M6)")
    cmds = version.add_subparsers(dest="version_command", required=True, metavar="COMMAND")

    create = cmds.add_parser("create", help="new Draft version from a study's candidate")
    create.add_argument("--study", type=int, required=True, help="completed study id")
    create.set_defaults(handler=version_create(print_rows))

    cmds.add_parser("list", help="all versions").set_defaults(handler=version_list(print_table))

    show = cmds.add_parser("show", help="a version and its gate results")
    show.add_argument("version_id", type=int)
    show.set_defaults(handler=version_show(print_table, print_rows))

    gate = cmds.add_parser("gate", help="evaluate G1, G2, G3 or G4 and store the result")
    gate.add_argument("version_id", type=int)
    gate.add_argument("gate", type=_gate, help="G1 | G2 | G3 | G4")
    gate.add_argument(
        "--no-run", action="store_true", help="G4: compare the last EA export, no tester run"
    )
    gate.add_argument(
        "--from",
        dest="start",
        type=date.fromisoformat,
        help="G4 first day (server time; default: 2 years before the holdout)",
    )
    gate.add_argument(
        "--to", dest="end", type=date.fromisoformat, help="G4 end day, exclusive (server time)"
    )
    gate.set_defaults(handler=version_gate(print_table))

    accept = cmds.add_parser("accept", help="accept the newest failed G4 result, with a reason")
    accept.add_argument("version_id", type=int)
    accept.add_argument("gate", type=_gate)
    accept.add_argument("--reason", required=True)
    accept.set_defaults(handler=version_accept)

    for name, help_text, action, reason_required in (
        ("promote", "next lifecycle step if its gates passed", _promote, False),
        ("suspend", "stop a Live version", _to(State.SUSPENDED), True),
        ("retire", "retire a version for good", _to(State.RETIRED), True),
    ):
        cmd = cmds.add_parser(name, help=help_text)
        cmd.add_argument("version_id", type=int)
        cmd.add_argument("--reason", required=reason_required)
        cmd.set_defaults(handler=_state_change(action))

    export = cmds.add_parser("export", help="release package: .cfg, .set, report, manifest")
    export.add_argument("version_id", type=int)
    export.add_argument("--mode", type=Mode, choices=list(Mode), default=Mode.TESTER)
    export.add_argument("--account", type=int, help="account number (demo and live)")
    export.add_argument(
        "--deploy", action="store_true", help="also copy the .cfg to MT5 Common/Files/fxapp"
    )
    export.set_defaults(handler=version_export(print_rows))

    audit = cmds.add_parser("audit", help="audit log, oldest first")
    audit.add_argument("version_id", type=int, nargs="?", help="only this version")
    audit.set_defaults(handler=version_audit(print_table))
