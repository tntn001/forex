"""EA release package (FR-80 to FR-82, section 8.3).

The strategy configuration is a flat ``key=value`` file (MQL5 has no standard JSON parser).
Its last line is ``checksum_sha256=<hex>``: the SHA-256 of every line above it, each line
ending in a single ``\\n``, encoded as ASCII. The EA recomputes it and halts on a mismatch.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from fxlab.registry.lifecycle import State
from fxlab.registry.versions import StrategyVersion, magic_number

SCHEMA_VERSION = 1
DEFAULT_EXPIRY = timedelta(days=90)  # FR-82 proposal: forces a periodic review
TEMPLATE_EXPERT = r"FxLab\FxTemplateEA.ex5"  # under MQL5/Experts


@dataclass(frozen=True, slots=True)
class EaLimits:
    """Hard limits of the template EA (section 6.2), its inputs; defaults as in the .mq5."""

    risk_fraction: float = 0.025  # RK-01
    daily_loss_limit: float = 0.05  # RK-02
    max_drawdown: float = 0.30  # RK-03
    drawdown_warning: float = 0.20  # RK-03a
    max_positions_ea: int = 1  # RK-04
    max_positions_account: int = 1
    max_lot: float = 0.01  # RK-05 (capital below 300 USD)
    max_spread_points: int = 20  # RK-06
    deviation_points: int = 10  # RK-07
    min_sl_points: int = 0  # RK-08, beyond the broker stop level
    friday_block_hours: int = 2  # RK-09
    commission_per_lot_side: float = 3.5


def template_inputs(
    config_name: str, limits: EaLimits, *, clear_halt: bool = False
) -> dict[str, float | int | str]:
    """FxTemplateEA inputs (names as in the .mq5) for the strategy file ``config_name``."""
    return {
        "InpConfig": config_name,
        "InpRiskFraction": limits.risk_fraction,
        "InpDailyLossLimit": limits.daily_loss_limit,
        "InpMaxDrawdown": limits.max_drawdown,
        "InpDrawdownWarning": limits.drawdown_warning,
        "InpMaxPositionsEa": limits.max_positions_ea,
        "InpMaxPositionsAccount": limits.max_positions_account,
        "InpMaxLot": limits.max_lot,
        "InpMaxSpreadPoints": limits.max_spread_points,
        "InpDeviationPoints": limits.deviation_points,
        "InpMinSlPoints": limits.min_sl_points,
        "InpFridayBlockHrs": limits.friday_block_hours,
        "InpCommissionSide": limits.commission_per_lot_side,
        "InpClearHalt": "true" if clear_halt else "false",
    }


class Mode(StrEnum):
    TESTER = "tester"
    DEMO = "demo"
    LIVE = "live"


class ExportError(Exception):
    """The version cannot be exported in the requested mode."""


_ALLOWED: Mapping[Mode, frozenset[State]] = {
    Mode.TESTER: frozenset(State) - {State.RETIRED},
    Mode.DEMO: frozenset({State.PARITY_PASSED, State.DEMO_FORWARD, State.APPROVED, State.LIVE}),
    Mode.LIVE: frozenset({State.APPROVED, State.LIVE}),  # FR-81
}

# Strategy rules per family, as the template EA reads them (section 8.3).
_TREND_RULES: tuple[tuple[str, str | None], ...] = (
    ("rule.entry=ema_cross", None),
    ("rule.entry.fast", "fast"),
    ("rule.entry.slow", "slow"),
    ("rule.filter=adx", None),
    ("rule.filter.adx_period", "adx_period"),
    ("rule.filter.adx_min", "adx_min"),
    ("rule.sl=atr", None),
    ("rule.sl.period", "atr_period"),
    ("rule.sl.mult", "sl_atr"),
    ("rule.tp=atr", None),
    ("rule.tp.mult", "tp_atr"),
)
_TREND_DEFAULTS = {"adx_period": 14.0, "atr_period": 14.0}


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def check_mode(version: StrategyVersion, mode: Mode, account_login: int | None) -> None:
    if version.state not in _ALLOWED[mode]:
        raise ExportError(f"a {version.state} version cannot be exported for {mode} (FR-81)")
    if mode is not Mode.TESTER and not account_login:
        raise ExportError(f"a {mode} configuration is tied to an account number (FR-81)")


def _rule_lines(version: StrategyVersion) -> list[str]:
    if version.family != "trend":
        raise ExportError(f"no EA rule mapping for family {version.family!r}")
    params = _TREND_DEFAULTS | version.params
    lines = []
    for key, name in _TREND_RULES:
        lines.append(key if name is None else f"{key}={_number(params[name])}")
    return lines


def checksum(lines: Sequence[str]) -> str:
    return hashlib.sha256("".join(f"{line}\n" for line in lines).encode("ascii")).hexdigest()


def render_config(
    version: StrategyVersion,
    *,
    mode: Mode,
    account_login: int | None,
    expires_utc: datetime,
) -> str:
    check_mode(version, mode, account_login)
    lines = [
        f"schema_version={SCHEMA_VERSION}",
        f"strategy_id={version.strategy_id}",
        f"strategy_version={version.semver}",
        f"config_hash={version.config_hash}",
        f"symbol={version.symbol}",
        "timeframe=H1",
        f"mode={mode}",
        f"account_login={account_login or 0}",
        f"expires_utc={expires_utc:%Y-%m-%dT%H:%M:%SZ}",
        f"magic={magic_number(version.family, version.symbol)}",
        f"ea_min_version={version.ea_min_version}",
        *_rule_lines(version),
    ]
    return "".join(f"{line}\n" for line in [*lines, f"checksum_sha256={checksum(lines)}"])


def render_set(inputs: Mapping[str, float | int | str]) -> str:
    """Strategy Tester input file (.set) lines; written UTF-16 with CRLF like MT5's own."""
    return "".join(f"{key}={value}\r\n" for key, value in inputs.items())


@dataclass(frozen=True, slots=True)
class PackageFile:
    name: str
    content: str
    encoding: str = "ascii"

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content.encode(self.encoding)).hexdigest()


def manifest(
    version: StrategyVersion,
    *,
    mode: Mode,
    created_at: datetime,
    files: Sequence[PackageFile],
    code_version: str,
) -> PackageFile:
    body = {
        "strategy_id": version.strategy_id,
        "strategy_version": version.semver,
        "version_id": version.id,
        "config_hash": version.config_hash,
        "mode": str(mode),
        "ea_min_version": version.ea_min_version,
        "created_at": created_at.isoformat(),
        "code_version": code_version,
        "files": {f.name: f.sha256 for f in files},
    }
    return PackageFile("manifest.json", json.dumps(body, indent=2) + "\n")
