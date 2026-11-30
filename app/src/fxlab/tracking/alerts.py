"""Degradation and operation alerts (FR-52, FR-54, RK-03a).

Alerts only describe what was seen and suggest an action; nothing here changes a strategy
version or an EA. Each alert has a key: the same condition raises one alert, not one per run.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from fxlab.tracking.expectation import Expectation
from fxlab.tracking.reconcile import Reconciliation

SUGGEST_REVIEW = (
    "Review the version; consider suspending it or a re-optimisation. Nothing was changed."
)
SUGGEST_EA = "Check the terminal and the EA journal. Nothing was changed."


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class AlertCandidate:
    kind: str
    severity: Severity
    key: str  # unique per condition and version
    message: str
    suggestion: str


@dataclass(frozen=True, slots=True)
class PaperRecord:
    trades: int
    expectancy_r: float
    win_rate: float
    max_drawdown_pct: float  # closed-trade equity


def degradation(
    version_id: int, record: PaperRecord, expected: Expectation | None, *, min_trades: int
) -> list[AlertCandidate]:
    """FR-52: paper metrics outside the OOS bands, or a drawdown beyond the Monte Carlo."""
    if expected is None:
        return []
    alerts = []
    tag = f"v{version_id}"
    if record.max_drawdown_pct > expected.max_drawdown_pct:
        alerts.append(
            AlertCandidate(
                "drawdown_beyond_mc",
                Severity.CRITICAL,
                f"{tag}:drawdown_beyond_mc",
                f"version #{version_id}: paper drawdown {record.max_drawdown_pct:.1f}% is beyond "
                f"the Monte Carlo {expected.max_drawdown_pct:.1f}% for {record.trades} trades",
                SUGGEST_REVIEW,
            )
        )
    if record.trades < min_trades:
        return alerts
    for kind, value, band, unit in (
        ("expectancy_below_band", record.expectancy_r, expected.expectancy_r, " R"),
        ("win_rate_below_band", record.win_rate, expected.win_rate, ""),
    ):
        if value < band.low:
            alerts.append(
                AlertCandidate(
                    kind,
                    Severity.WARNING,
                    f"{tag}:{kind}",
                    f"version #{version_id}: paper {kind.split('_below')[0].replace('_', ' ')} "
                    f"{value:.3f}{unit} is below the OOS band [{band.low:.3f}, {band.high:.3f}] "
                    f"over {record.trades} trades",
                    SUGGEST_REVIEW,
                )
            )
    return alerts


_EA_EVENTS = {
    "halted": ("ea_halted", Severity.CRITICAL),
    "dd_warning": ("ea_drawdown_warning", Severity.WARNING),  # RK-03a
    "daily_block": ("ea_daily_block", Severity.INFO),
    "order_failed": ("ea_order_failed", Severity.WARNING),
    "close_failed": ("ea_close_failed", Severity.CRITICAL),
    "error": ("ea_error", Severity.WARNING),
}


def from_journal(version_id: int, stem: str, journal: pd.DataFrame) -> list[AlertCandidate]:
    """One alert per EA event that needs a person's attention."""
    alerts = []
    for _, row in journal[journal["event"].isin(list(_EA_EVENTS))].iterrows():
        kind, severity = _EA_EVENTS[str(row["event"])]
        when = row["time"]
        alerts.append(
            AlertCandidate(
                kind,
                severity,
                f"v{version_id}:{stem}:{row['line']}",
                f"version #{version_id} EA {row['event']} at {when:%Y-%m-%d %H:%M} UTC: "
                f"{row['reason']} {row['detail']}".strip(),
                SUGGEST_EA,
            )
        )
    return alerts


def from_reconciliation(version_id: int, rec: Reconciliation) -> list[AlertCandidate]:
    """FR-53: signals the EA and the app disagree on."""
    alerts = []
    for _, row in rec.trades[rec.trades["status"] != "matched"].iterrows():
        bar = row["entry_bar"]
        what = "the EA did not trade" if row["status"] == "paper_only" else "the app has no signal"
        alerts.append(
            AlertCandidate(
                "signal_mismatch",
                Severity.WARNING,
                f"v{version_id}:{row['status']}:{bar:%Y%m%d%H}:{int(row['direction'])}",
                f"version #{version_id}: entry {int(row['direction']):+d} at {bar:%Y-%m-%d %H:%M} "
                f"UTC: {what}",
                SUGGEST_EA,
            )
        )
    return alerts
