"""``fxlab`` command line entry point (FR-99)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import fxlab
from fxlab import bootstrap
from fxlab.config import CONFIG_ENV_VAR, ConfigError


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fxlab", description="FX Lab command line.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {fxlab.__version__}")
    parser.add_argument(
        "--config",
        type=Path,
        help=f"settings file (TOML). Defaults to ${CONFIG_ENV_VAR}, else built-in defaults.",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    commands.add_parser("info", help="show version, paths and database schema revision")
    return parser


def _info(ctx: bootstrap.AppContext) -> None:
    settings = ctx.settings
    rows = {
        "version": str(ctx.code_version),
        "config file": str(settings.source_file) if settings.source_file else "(defaults)",
        "data dir": str(settings.paths.data_dir),
        "database": str(settings.paths.database_file),
        "log dir": str(settings.paths.log_dir),
        "schema revision": ctx.schema_revision() or "(none)",
    }
    width = max(map(len, rows))
    for key, value in rows.items():
        print(f"{key:<{width}}  {value}")


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        ctx = bootstrap.start(args.config)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        if args.command == "info":
            _info(ctx)
    finally:
        ctx.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
