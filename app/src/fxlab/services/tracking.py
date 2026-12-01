"""Shadow tracking use cases (M8): paper trades, EA journal import and reconciliation, alerts.

One ``run`` updates the market data of the tracked symbols, then for every tracked version
recomputes its paper trades since tracking started (FR-50), imports new EA journal lines,
reconciles them with the paper trades (FR-53), compares the paper record with the version's
OOS expectation (FR-51) and records alerts (FR-52). Alerts only suggest (FR-54): nothing here
changes a version, an EA or the terminal. A failure on one version is recorded and the run
goes on with the others (NFR-01); ``watch`` repeats the run after every H1 close.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import pandas as pd

from fxlab.backtest.costs import DEFAULT_COMMISSION_PER_LOT_SIDE
from fxlab.backtest.engine import BacktestConfig
from fxlab.domain.server_time import server_series_to_utc
from fxlab.marketdata.bars import TIME
from fxlab.registry.gates import DemoEvidence
from fxlab.registry.lifecycle import Channel, State
from fxlab.registry.versions import StrategyVersion
from fxlab.rules.families import FAMILIES
from fxlab.services.market_terms import SnapshotCatalog, cost_model
from fxlab.services.registry import ArtifactSource, AuditEntry, StudySource
from fxlab.tracking.alerts import (
    AlertCandidate,
    PaperRecord,
    Severity,
    degradation,
    from_journal,
    from_reconciliation,
)
from fxlab.tracking.expectation import (
    Expectation,
    ExpectationConfig,
    closed_trade_drawdown_pct,
    expectation,
)
from fxlab.tracking.paper import PaperRun, paper_trades
from fxlab.tracking.reconcile import Reconciliation, reconcile

log = logging.getLogger(__name__)

# FR-50: candidates (G-4 passed), demo and live versions are tracked without being added.
TRACKED_STATES = frozenset({State.PARITY_PASSED, State.DEMO_FORWARD, State.APPROVED, State.LIVE})
# G-5 "no RK breach": the drawdown halt (RK-03) and a position the EA could not close.
CRITICAL_EA_EVENTS = frozenset({"halted", "close_failed"})
CLOSE_DELAY = timedelta(seconds=90)  # after the hour: the bar is closed and stored (FR-03)
PAPER_COLUMNS = [
    "signal_time", "entry_time", "exit_time", "direction", "lots", "entry_price", "exit_price",
    "sl", "tp", "exit_reason", "commission", "execution_cost", "swap", "net_pnl", "r_multiple",
]  # fmt: skip
JOURNAL_FIELDS = [
    "line", "time", "event", "direction", "ticket", "price", "volume", "sl", "tp", "reason",
    "detail",
]  # fmt: skip


class TrackingError(Exception):
    """A tracking request cannot be carried out."""


@dataclass(frozen=True, slots=True)
class TrackedVersion:
    version_id: int
    started_at: datetime
    journal_stem: str
    added_by: str
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class StoredAlert:
    id: int
    created_at: datetime
    version_id: int | None
    kind: str
    severity: str
    message: str
    suggestion: str
    acknowledged_at: datetime | None
    acknowledged_by: str | None


@dataclass(frozen=True, slots=True)
class RunRecord:
    id: int
    started_at: datetime
    finished_at: datetime | None
    status: str
    error: str | None
    details: dict[str, Any]


class TrackingStore(Protocol):
    def tracked(self) -> list[TrackedVersion]: ...

    def add_tracking(self, tracked: TrackedVersion) -> None: ...

    def replace_paper(self, version_id: int, trades: pd.DataFrame) -> None: ...

    def paper(self, version_id: int) -> pd.DataFrame: ...

    def journal_lines(self, stem: str) -> int: ...

    def add_journal(self, stem: str, rows: pd.DataFrame) -> None: ...

    def journal(self, stem: str) -> pd.DataFrame: ...

    def add_alerts(
        self, version_id: int | None, alerts: Sequence[AlertCandidate], now: datetime
    ) -> int:
        """Store the alerts whose key is new; returns how many were new."""
        ...

    def alerts(self, *, open_only: bool) -> list[StoredAlert]: ...

    def acknowledge(self, alert_id: int, actor: str, now: datetime) -> bool: ...

    def start_run(self, now: datetime) -> int: ...

    def finish_run(
        self, run_id: int, now: datetime, status: str, error: str | None, details: dict[str, Any]
    ) -> None: ...

    def runs(self, limit: int) -> list[RunRecord]: ...


class VersionSource(Protocol):
    def versions(self) -> list[StrategyVersion]: ...

    def version(self, version_id: int) -> StrategyVersion | None: ...

    def add_audit(self, entry: AuditEntry) -> None: ...


class BarSource(Protocol):
    def read(
        self, symbol: str, start: datetime | None = None, end: datetime | None = None
    ) -> pd.DataFrame: ...


class JournalSource(Protocol):
    def read(self, stem: str) -> pd.DataFrame | None:
        """The EA journal CSV with server-second times, or None if absent."""
        ...


DataUpdater = Callable[[Sequence[str]], None]


@dataclass(frozen=True, slots=True)
class VersionStatus:
    version: StrategyVersion
    tracked: TrackedVersion
    paper_trades: int
    open_trade: bool
    record: PaperRecord
    expected: Expectation | None
    reconciliation: Reconciliation
    new_journal_lines: int
    new_alerts: int


@dataclass(frozen=True, slots=True)
class RunReport:
    run_id: int
    versions: list[VersionStatus] = field(default_factory=list)
    errors: dict[int, str] = field(default_factory=dict)
    update_error: str | None = None

    @property
    def ok(self) -> bool:
        return not self.errors and self.update_error is None


def default_stem(version: StrategyVersion) -> str:
    """The journal stem of the version's exported configuration (``<strategy>_<semver>``)."""
    return f"{version.strategy_id}_{version.semver}"


class TrackingService:
    def __init__(  # noqa: PLR0913 - explicit dependencies, wired once in bootstrap
        self,
        *,
        store: TrackingStore,
        versions: VersionSource,
        studies: StudySource,
        artifacts: ArtifactSource,
        bars: BarSource,
        catalog: SnapshotCatalog,
        journals: JournalSource,
        updater: DataUpdater | None = None,
        config: BacktestConfig | None = None,
        expectation_config: ExpectationConfig | None = None,
        commission_per_lot_side: float = DEFAULT_COMMISSION_PER_LOT_SIDE,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._store = store
        self._versions = versions
        self._studies = studies
        self._artifacts = artifacts
        self._bars = bars
        self._catalog = catalog
        self._journals = journals
        self._updater = updater
        self._config = config or BacktestConfig()
        self._expect = expectation_config or ExpectationConfig()
        self._commission = commission_per_lot_side
        self._clock = clock

    # ------------------------------------------------------------------ tracked set

    def _version(self, version_id: int) -> StrategyVersion:
        version = self._versions.version(version_id)
        if version is None:
            raise TrackingError(f"no strategy version {version_id}")
        return version

    def add(
        self, version_id: int, *, actor: str, reason: str, channel: Channel = Channel.CLI
    ) -> TrackedVersion:
        """Track a version outside the tracked states (shadow only: no state changes)."""
        version = self._version(version_id)
        if not reason.strip():
            raise TrackingError("adding a version to tracking needs a reason")
        if version.state is State.RETIRED:
            raise TrackingError(f"version #{version_id} is retired")
        if any(t.version_id == version_id for t in self._store.tracked()):
            raise TrackingError(f"version #{version_id} is already tracked")
        tracked = self._new_tracking(version, actor, reason)
        self._versions.add_audit(
            AuditEntry(
                self._clock(),
                actor,
                channel,
                "tracking_added",
                version_id,
                reason,
                {"started_at": tracked.started_at.isoformat(), "stem": tracked.journal_stem},
            )
        )
        return tracked

    def _new_tracking(
        self, version: StrategyVersion, actor: str, reason: str | None
    ) -> TrackedVersion:
        # forward only: the first paper signal is on the bar that opens next
        start = pd.Timestamp(self._clock()).floor("h").to_pydatetime() + timedelta(hours=1)
        tracked = TrackedVersion(version.id, start, default_stem(version), actor, reason)
        self._store.add_tracking(tracked)
        return tracked

    def tracked(self) -> list[tuple[StrategyVersion, TrackedVersion]]:
        """Every version to track now; versions in the tracked states are added on sight."""
        rows = {t.version_id: t for t in self._store.tracked()}
        out = []
        for version in self._versions.versions():
            if version.state is State.RETIRED:
                continue
            if version.id not in rows and version.state in TRACKED_STATES:
                rows[version.id] = self._new_tracking(version, "tracking", None)
            if version.id in rows:
                out.append((version, rows[version.id]))
        return out

    # ------------------------------------------------------------------ runs

    def run(self, *, update: bool = True) -> RunReport:
        now = self._clock()
        run_id = self._store.start_run(now)
        report = RunReport(run_id)
        try:
            pairs = self.tracked()
            if update and self._updater is not None and pairs:
                try:
                    self._updater(sorted({v.symbol for v, _ in pairs}))
                except Exception as exc:  # keep tracking on stored data
                    log.exception("market data update failed")
                    report = RunReport(run_id, update_error=str(exc))
                    self._alert_failure(None, "update", f"market data update failed: {exc}")
            for version, tracked in pairs:
                try:
                    report.versions.append(self._track(version, tracked))
                except Exception as exc:
                    log.exception("tracking failed", extra={"version_id": version.id})
                    report.errors[version.id] = f"{type(exc).__name__}: {exc}"
                    self._alert_failure(version.id, "track", f"tracking failed: {exc}")
        except Exception as exc:
            self._store.finish_run(run_id, self._clock(), "failed", str(exc), {})
            raise
        details = {
            "versions": [s.version.id for s in report.versions],
            "errors": {str(k): v for k, v in report.errors.items()},
            "update_error": report.update_error,
            "new_alerts": sum(s.new_alerts for s in report.versions),
        }
        status = "ok" if report.ok else "failed"
        error = report.update_error or ("; ".join(report.errors.values()) or None)
        self._store.finish_run(run_id, self._clock(), status, error, details)
        return report

    def _alert_failure(self, version_id: int | None, where: str, message: str) -> None:
        now = self._clock()
        key = f"failure:{version_id}:{where}:{now:%Y%m%d%H}"
        alert = AlertCandidate(
            "tracking_error", Severity.WARNING, key, message, "Check the log of this run."
        )
        self._store.add_alerts(version_id, [alert], now)

    def _paper_bars(self, version: StrategyVersion, start: datetime) -> pd.DataFrame:
        warmup = FAMILIES[version.family].max_warmup
        frame = self._bars.read(version.symbol, start - timedelta(days=warmup // 24 * 2 + 30))
        before = frame[frame[TIME] < pd.Timestamp(start)].tail(warmup + 1)
        return pd.concat([before, frame[frame[TIME] >= pd.Timestamp(start)]], ignore_index=True)

    def _import_journal(self, version_id: int, stem: str) -> tuple[int, list[AlertCandidate]]:
        raw = self._journals.read(stem)
        if raw is None:
            return 0, []
        known = self._store.journal_lines(stem)
        if len(raw) < known:
            alert = AlertCandidate(
                "journal_truncated",
                Severity.WARNING,
                f"v{version_id}:{stem}:truncated:{len(raw)}",
                f"version #{version_id}: the EA journal {stem}.csv has {len(raw)} lines, "
                f"{known} were imported before; it was replaced or cut",
                "Keep EA journals; nothing was imported from this file.",
            )
            return 0, [alert]
        new = raw.iloc[known:].copy()
        if new.empty:
            return 0, []
        new.insert(0, "line", range(known + 1, len(raw) + 1))
        server = pd.to_datetime(new["time"].astype("int64"), unit="s")
        new["time"] = server_series_to_utc(server)
        self._store.add_journal(stem, new[JOURNAL_FIELDS])
        return len(new), []

    def _expected(self, version: StrategyVersion, trades: int) -> Expectation | None:
        oos = self._artifacts.read(version.study_id, "oos_trades")
        if oos is None or oos.empty:
            return None
        return expectation(
            oos["r_multiple"].astype(float).tolist(),
            oos["net_pnl"].astype(float).tolist(),
            trades=trades,
            initial_capital=self._config.initial_capital,
            config=self._expect,
        )

    def _track(self, version: StrategyVersion, tracked: TrackedVersion) -> VersionStatus:
        now = self._clock()
        family = FAMILIES.get(version.family)
        if family is None:
            raise TrackingError(f"unknown strategy family {version.family!r}")
        spec, costs = cost_model(self._catalog, version.symbol, self._commission)
        bars = self._paper_bars(version, tracked.started_at)
        if (bars[TIME] >= pd.Timestamp(tracked.started_at)).any():
            paper = paper_trades(
                bars,
                family=family,
                params=version.params,
                spec=spec,
                costs=costs,
                config=self._config,
                start=tracked.started_at,
            )
        else:  # no bar has closed since tracking started
            paper = PaperRun(pd.DataFrame(columns=PAPER_COLUMNS), None, None)
        closed = paper.closed[PAPER_COLUMNS]
        self._store.replace_paper(version.id, closed)
        new_lines, alerts = self._import_journal(version.id, tracked.journal_stem)
        journal = self._store.journal(tracked.journal_stem)
        entries = closed
        if paper.open_trade is not None:
            open_row = {k: paper.open_trade.get(k) for k in PAPER_COLUMNS}
            open_row.update(exit_time=pd.NaT, exit_price=math.nan, exit_reason=None)
            entries = pd.concat([closed, pd.DataFrame([open_row])], ignore_index=True)
        compared = journal[journal["time"] >= pd.Timestamp(tracked.started_at)]
        rec = reconcile(entries, compared, point=spec.point, now=now)
        pnl = closed["net_pnl"].astype(float).tolist()
        record = PaperRecord(
            trades=len(closed),
            expectancy_r=float(closed["r_multiple"].mean()) if len(closed) else math.nan,
            win_rate=float((closed["net_pnl"] > 0).mean()) if len(closed) else math.nan,
            max_drawdown_pct=closed_trade_drawdown_pct(pnl, self._config.initial_capital),
        )
        expected = self._expected(version, len(closed))
        alerts += degradation(version.id, record, expected, min_trades=self._expect.min_trades)
        alerts += from_journal(version.id, tracked.journal_stem, journal)
        alerts += from_reconciliation(version.id, rec)
        new_alerts = self._store.add_alerts(version.id, alerts, now)
        return VersionStatus(
            version=version,
            tracked=tracked,
            paper_trades=len(closed),
            open_trade=paper.open_trade is not None,
            record=record,
            expected=expected,
            reconciliation=rec,
            new_journal_lines=new_lines,
            new_alerts=new_alerts,
        )

    def watch(
        self,
        *,
        should_stop: Callable[[], bool],
        sleep: Callable[[float], None],
        on_run: Callable[[RunReport], None],
        update: bool = True,
    ) -> None:
        """Run now, then after every H1 close until ``should_stop`` (checked every second)."""
        while not should_stop():
            on_run(self.run(update=update))
            now = self._clock()
            due = pd.Timestamp(now).floor("h").to_pydatetime() + timedelta(hours=1) + CLOSE_DELAY
            while not should_stop() and self._clock() < due:
                sleep(min(1.0, (due - self._clock()).total_seconds()))

    # ------------------------------------------------------------------ reads

    def status(self, version_id: int) -> VersionStatus:
        """Recompute one tracked version (no data update, journal imported)."""
        for version, tracked in self.tracked():
            if version.id == version_id:
                return self._track(version, tracked)
        raise TrackingError(f"version #{version_id} is not tracked")

    def paper(self, version_id: int) -> pd.DataFrame:
        return self._store.paper(version_id)

    def journal(self, version_id: int) -> pd.DataFrame:
        """The imported EA journal lines of a tracked version."""
        for version, tracked in self.tracked():
            if version.id == version_id:
                return self._store.journal(tracked.journal_stem)
        raise TrackingError(f"version #{version_id} is not tracked")

    def demo_evidence(self, version_id: int) -> DemoEvidence:
        """G-5 input: the tracked version's EA record on the demo account (section 9)."""
        status = self.status(version_id)
        rec, exp, record = status.reconciliation, status.expected, status.record
        journal = self._store.journal(status.tracked.journal_stem)
        journal = journal[journal["time"] >= pd.Timestamp(status.tracked.started_at)]
        weeks = 0.0 if rec.since is None else (self._clock() - rec.since) / timedelta(weeks=1)
        return DemoEvidence(
            since=rec.since.isoformat() if rec.since else None,
            weeks=weeks,
            ea_trades=rec.matched + rec.ea_only,
            paper_trades=status.paper_trades,
            expectancy_r=record.expectancy_r,
            win_rate=record.win_rate,
            max_drawdown_pct=record.max_drawdown_pct,
            expectancy_band_low=exp.expectancy_r.low if exp else None,
            win_rate_band_low=exp.win_rate.low if exp else None,
            drawdown_limit_pct=exp.max_drawdown_pct if exp else None,
            unreconciled=rec.paper_only + rec.ea_only + rec.exit_mismatches,
            critical_events=int(journal["event"].isin(list(CRITICAL_EA_EVENTS)).sum()),
        )

    def alerts(self, *, open_only: bool = True) -> list[StoredAlert]:
        return self._store.alerts(open_only=open_only)

    def acknowledge(self, alert_id: int, *, actor: str) -> None:
        if not self._store.acknowledge(alert_id, actor, self._clock()):
            raise TrackingError(f"no open alert {alert_id}")

    def runs(self, limit: int = 20) -> list[RunRecord]:
        return self._store.runs(limit)
