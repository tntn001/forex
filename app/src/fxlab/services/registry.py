"""Registry use cases (M6): versions, gates G-1 to G-4, lifecycle, audit and export.

Every change goes to the audit log in the same transaction as the change itself (NFR-04).
Gate results are kept, newest last; a transition reads the newest result of each gate.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Protocol

import pandas as pd

from fxlab.backtest.costs import DEFAULT_COMMISSION_PER_LOT_SIDE
from fxlab.backtest.engine import BacktestConfig
from fxlab.domain.server_time import utc_to_server
from fxlab.export.package import (
    DEFAULT_EXPIRY,
    EaLimits,
    Mode,
    PackageFile,
    check_mode,
    manifest,
    render_config,
    render_set,
    template_inputs,
)
from fxlab.marketdata.ports import SnapshotRecord
from fxlab.registry.gates import (
    DemoEvidence,
    GateResult,
    GateThresholds,
    gate_demo_forward,
    gate_holdout,
    gate_parity,
    gate_static,
    gate_walk_forward,
)
from fxlab.registry.lifecycle import (
    NEXT,
    Channel,
    Gate,
    State,
    TransitionError,
    check_transition,
    is_human_only,
)
from fxlab.registry.versions import (
    EA_MIN_VERSION,
    StrategyVersion,
    config_hash,
    next_semver,
)
from fxlab.research.montecarlo import drawdown_probability
from fxlab.services.research import StoredStudy, candidate_hash
from fxlab.services.strategy_parity import StrategyParityResult

log = logging.getLogger(__name__)

MC_SEED = 0  # fixed: the same study gives the same G-2 result (NFR-02)
PARITY_YEARS = 2  # default G-4 period length, ending where the holdout starts
OVERRIDABLE = frozenset({Gate.G4})  # owner decision 2026-11-30: accepted tester limitations


class RegistryError(Exception):
    """A registry request cannot be carried out."""


@dataclass(frozen=True, slots=True)
class AuditEntry:
    at: datetime
    actor: str
    channel: Channel
    action: str
    version_id: int | None
    reason: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class NewVersion:
    family: str
    symbol: str
    semver: str
    params: dict[str, float]
    config_hash: str
    snapshot_id: int
    study_id: int
    code_version: str
    ea_min_version: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class StoredGate:
    gate: Gate
    passed: bool
    checks: list[dict[str, Any]]
    thresholds: dict[str, Any]
    details: dict[str, Any]
    evaluated_at: datetime
    actor: str
    override_reason: str | None


class RegistryStore(Protocol):
    def create_version(self, version: NewVersion, audit: AuditEntry) -> StrategyVersion: ...

    def version(self, version_id: int) -> StrategyVersion | None: ...

    def version_by_hash(self, config_hash: str) -> StrategyVersion | None: ...

    def versions(self) -> list[StrategyVersion]: ...

    def semvers(self, family: str, symbol: str) -> list[str]: ...

    def set_states(
        self, changes: Sequence[tuple[int, State, State]], audit: Sequence[AuditEntry]
    ) -> None:
        """Apply (version id, expected state, new state) changes atomically."""
        ...

    def add_gate_result(self, version_id: int, result: StoredGate, audit: AuditEntry) -> None: ...

    def gate_results(self, version_id: int) -> list[StoredGate]: ...

    def add_audit(self, entry: AuditEntry) -> None: ...

    def audit(self, version_id: int | None) -> list[AuditEntry]: ...


class StudySource(Protocol):
    def study(self, study_id: int) -> StoredStudy | None: ...

    def holdout_metrics(self, candidate_hash: str) -> tuple[bool, dict[str, Any] | None]: ...


class ArtifactSource(Protocol):
    def read(self, study_id: int, name: str) -> pd.DataFrame | None: ...


class SnapshotLookup(Protocol):
    def snapshot_by_id(self, snapshot_id: int) -> SnapshotRecord | None: ...


ParityRunner = Callable[[StrategyVersion, date, date, bool], StrategyParityResult]
DemoSource = Callable[[StrategyVersion], DemoEvidence]


@dataclass(frozen=True, slots=True)
class ExportResult:
    folder: Path
    files: list[str]
    deployed_to: Path | None


class RegistryService:
    def __init__(  # noqa: PLR0913 - explicit dependencies, wired once in bootstrap
        self,
        store: RegistryStore,
        studies: StudySource,
        artifacts: ArtifactSource,
        snapshots: SnapshotLookup,
        *,
        code_version: str,
        parity: ParityRunner | None = None,
        demo: DemoSource | None = None,
        thresholds: GateThresholds | None = None,
        config: BacktestConfig | None = None,
        commission_per_lot_side: float = DEFAULT_COMMISSION_PER_LOT_SIDE,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._store = store
        self._studies = studies
        self._artifacts = artifacts
        self._snapshots = snapshots
        self._code_version = code_version
        self._parity = parity
        self._demo = demo
        self._thresholds = thresholds or GateThresholds()
        self._config = config or BacktestConfig()
        self._commission = commission_per_lot_side
        self._clock = clock

    # ------------------------------------------------------------------ versions

    def version(self, version_id: int) -> StrategyVersion:
        version = self._store.version(version_id)
        if version is None:
            raise RegistryError(f"no strategy version {version_id}")
        return version

    def versions(self) -> list[StrategyVersion]:
        return self._store.versions()

    def gate_results(self, version_id: int) -> list[StoredGate]:
        self.version(version_id)
        return self._store.gate_results(version_id)

    def audit(self, version_id: int | None = None) -> list[AuditEntry]:
        return self._store.audit(version_id)

    def _study(self, study_id: int) -> StoredStudy:
        study = self._studies.study(study_id)
        if study is None:
            raise RegistryError(f"no study {study_id}")
        return study

    def create_from_study(self, study_id: int, *, actor: str, channel: Channel) -> StrategyVersion:
        """A Draft version holding the study's candidate (its final IS parameters)."""
        study = self._study(study_id)
        if study.status != "completed" or study.final_params is None:
            raise RegistryError(f"study {study_id} has no candidate (status {study.status})")
        digest = config_hash(study.strategy_family, study.symbol, study.final_params)
        existing = self._store.version_by_hash(digest)
        if existing is not None:
            raise RegistryError(
                f"version #{existing.id} ({existing.semver}) already holds this configuration; "
                "versions are immutable and unique"
            )
        now = self._clock()
        new = NewVersion(
            family=study.strategy_family,
            symbol=study.symbol,
            semver=next_semver(self._store.semvers(study.strategy_family, study.symbol)),
            params=dict(study.final_params),
            config_hash=digest,
            snapshot_id=study.snapshot_id,
            study_id=study.id,
            code_version=self._code_version,
            ea_min_version=EA_MIN_VERSION,
            created_at=now,
        )
        audit = AuditEntry(
            now, actor, channel, "version_created", None, details={"study_id": study_id}
        )
        version = self._store.create_version(new, audit)
        log.info("version created", extra={"version_id": version.id, "semver": version.semver})
        return version

    # ------------------------------------------------------------------ gates

    def evaluate(  # noqa: PLR0913 - the gate and its run controls
        self,
        version_id: int,
        gate: Gate,
        *,
        actor: str,
        channel: Channel,
        launch: bool = True,
        period: tuple[date, date] | None = None,
    ) -> GateResult:
        version = self.version(version_id)
        if gate is Gate.G1:
            result = gate_static(version.family, version.params)
        elif gate is Gate.G2:
            result = self._walk_forward(version)
        elif gate is Gate.G3:
            result = self._holdout(version)
        elif gate is Gate.G4:
            result = self._parity_gate(version, launch=launch, period=period)
        else:
            result = self._demo_gate(version)
        now = self._clock()
        stored = StoredGate(
            gate=gate,
            passed=result.passed,
            checks=result.checks_json(),
            thresholds=self._thresholds.as_dict(),
            details=result.details,
            evaluated_at=now,
            actor=actor,
            override_reason=None,
        )
        audit = AuditEntry(
            now,
            actor,
            channel,
            "gate_evaluated",
            version.id,
            details={"gate": gate.value, "passed": result.passed},
        )
        self._store.add_gate_result(version.id, stored, audit)
        return result

    def accept_failed_gate(
        self, version_id: int, gate: Gate, *, actor: str, channel: Channel, reason: str
    ) -> None:
        """A person accepts the newest failed result of an overridable gate, with a reason."""
        if gate not in OVERRIDABLE:
            raise RegistryError(f"{gate} cannot be overridden")
        if not reason.strip():
            raise RegistryError("accepting a failed gate needs a reason")
        latest = self._latest(version_id).get(gate)
        if latest is None or latest.passed:
            raise RegistryError(f"no failed {gate} result to accept")
        now = self._clock()
        accepted = StoredGate(
            gate=gate,
            passed=True,
            checks=latest.checks,
            thresholds=latest.thresholds,
            details=latest.details | {"accepted_result_at": latest.evaluated_at.isoformat()},
            evaluated_at=now,
            actor=actor,
            override_reason=reason,
        )
        audit = AuditEntry(
            now, actor, channel, "gate_accepted", version_id, reason, {"gate": gate.value}
        )
        self._store.add_gate_result(version_id, accepted, audit)

    def _latest(self, version_id: int) -> dict[Gate, StoredGate]:
        latest: dict[Gate, StoredGate] = {}
        for result in self._store.gate_results(version_id):
            latest[result.gate] = result
        return latest

    def _walk_forward(self, version: StrategyVersion) -> GateResult:
        study = self._study(version.study_id)
        summary = study.summary or {}
        trades = self._artifacts.read(study.id, "oos_trades")
        pnl = [] if trades is None else trades["net_pnl"].astype(float).tolist()
        t = self._thresholds
        probability = drawdown_probability(
            pnl,
            initial_capital=self._config.initial_capital,
            limit=t.g2_mc_limit,
            trades=t.g2_mc_trades,
            seed=MC_SEED,
        )
        result = gate_walk_forward(
            oos_metrics=study.oos_metrics or {},
            summary=summary,
            mc_probability=probability,
            thresholds=t,
        )
        return GateResult(result.gate, result.checks, {"study_id": study.id, "mc_seed": MC_SEED})

    def _holdout(self, version: StrategyVersion) -> GateResult:
        snapshot = self._snapshots.snapshot_by_id(version.snapshot_id)
        if snapshot is None:
            raise RegistryError(f"snapshot {version.snapshot_id} is missing")
        key = candidate_hash(version.family, version.symbol, version.params, snapshot.content_hash)
        _accessed, metrics = self._studies.holdout_metrics(key)
        result = gate_holdout(metrics, self._thresholds)
        return GateResult(result.gate, result.checks, {"candidate_hash": key})

    def parity_period(self, version: StrategyVersion) -> tuple[date, date]:
        """Default G-4 period as server dates [start, end): the PARITY_YEARS before the holdout.

        Owner decision 2026-11-30: G-4 never runs on the holdout, so its PnL stays unseen.
        """
        study = self._study(version.study_id)
        if study.holdout_from is None:
            raise RegistryError(f"study {study.id} has no holdout period")
        end = utc_to_server(study.holdout_from).date()
        return end.replace(year=end.year - PARITY_YEARS), end

    def _parity_gate(
        self, version: StrategyVersion, *, launch: bool, period: tuple[date, date] | None
    ) -> GateResult:
        if self._parity is None:
            raise RegistryError("the MT5 Strategy Tester is not configured")
        start, end = period or self.parity_period(version)
        report = self._parity(version, start, end, launch).report
        result = gate_parity(
            entry_match=report.entry_match,
            exit_match=report.exit_match,
            pnl_diff=report.pnl_diff,
            thresholds=self._thresholds,
        )
        details = {
            "from": start.isoformat(),
            "to": end.isoformat(),
            "trades_python": report.python_trades,
            "trades_ea": report.ea_trades,
            "pnl_python": report.python_pnl,
            "pnl_ea": report.ea_pnl,
        }
        return GateResult(result.gate, result.checks, details)

    def _demo_gate(self, version: StrategyVersion) -> GateResult:
        if version.state is not State.DEMO_FORWARD:
            raise RegistryError(
                f"G-5 judges a DemoForward version; #{version.id} is {version.state}"
            )
        if self._demo is None:
            raise RegistryError("shadow tracking is not configured")
        return gate_demo_forward(self._demo(version), self._thresholds)

    # ------------------------------------------------------------------ lifecycle

    def transition(
        self,
        version_id: int,
        target: State,
        *,
        actor: str,
        channel: Channel,
        reason: str | None = None,
    ) -> StrategyVersion:
        version = self.version(version_id)
        latest = self._latest(version_id)
        passed = frozenset(g for g, r in latest.items() if r.passed)
        check_transition(version.state, target, channel=channel, reason=reason, passed_gates=passed)
        now = self._clock()
        changes = [(version.id, version.state, target)]
        details: dict[str, Any] = {"from": version.state.value, "to": target.value}
        if is_human_only(target):  # FR-72: the metrics the person saw when signing off
            details["gates"] = {
                gate.value: {
                    "passed": r.passed,
                    "evaluated_at": r.evaluated_at.isoformat(),
                    "override_reason": r.override_reason,
                    "checks": r.checks,
                }
                for gate, r in sorted(latest.items())
            }
        audit = [AuditEntry(now, actor, channel, "state_changed", version.id, reason, details)]
        if target is State.LIVE:  # Q9: one live strategy per symbol
            for other in self._live_on(version.symbol, exclude=version.id):
                changes.append((other.id, State.LIVE, State.SUSPENDED))
                audit.append(
                    AuditEntry(
                        now,
                        actor,
                        channel,
                        "state_changed",
                        other.id,
                        f"replaced by version #{version.id}",
                        {"from": State.LIVE.value, "to": State.SUSPENDED.value},
                    )
                )
        self._store.set_states(changes, audit)
        return self.version(version_id)

    def promote(
        self, version_id: int, *, actor: str, channel: Channel, reason: str | None = None
    ) -> StrategyVersion:
        """Next step on the forward path, if its gates have passed."""
        version = self.version(version_id)
        target = NEXT.get(version.state)
        if target is None:
            raise TransitionError(f"a {version.state} version has no next step")
        return self.transition(version_id, target, actor=actor, channel=channel, reason=reason)

    def _live_on(self, symbol: str, *, exclude: int) -> list[StrategyVersion]:
        return [
            v
            for v in self._store.versions()
            if v.symbol == symbol and v.state is State.LIVE and v.id != exclude
        ]

    def rollback(
        self, version_id: int, *, actor: str, channel: Channel, reason: str
    ) -> StrategyVersion:
        """FR-73: make an earlier approved version live again in one step."""
        version = self.version(version_id)
        approved_before = any(
            e.action == "state_changed" and e.details.get("to") == State.APPROVED.value
            for e in self._store.audit(version_id)
        )
        if not approved_before:
            raise TransitionError(f"version #{version_id} was never approved")
        return self.transition(version.id, State.LIVE, actor=actor, channel=channel, reason=reason)

    # ------------------------------------------------------------------ export

    def export(  # noqa: PLR0913 - one release package request
        self,
        version_id: int,
        *,
        mode: Mode,
        account_login: int | None,
        out_dir: Path,
        actor: str,
        channel: Channel,
        deploy_dir: Path | None = None,
    ) -> ExportResult:
        """FR-80..FR-83: config, tester inputs, manifest and report in a new folder.

        ``deploy_dir`` (MQL5/Common/Files/fxapp/strategies) also receives the config; the
        EA is never attached to a chart by the app.
        """
        version = self.version(version_id)
        check_mode(version, mode, account_login)
        now = self._clock()
        config_text = render_config(
            version, mode=mode, account_login=account_login, expires_utc=now + DEFAULT_EXPIRY
        )
        stem = f"{version.strategy_id}_{version.semver}"
        limits = EaLimits(
            risk_fraction=self._config.risk_fraction,
            daily_loss_limit=self._config.daily_loss_limit,
            max_drawdown=self._config.max_drawdown,
            friday_block_hours=self._config.friday_block_hours,
            commission_per_lot_side=self._commission,
        )
        inputs = template_inputs(f"{stem}.cfg", limits)
        files = [
            PackageFile(f"{stem}.cfg", config_text),
            PackageFile(f"{stem}.set", render_set(inputs), encoding="utf-16"),
            PackageFile("report.md", self._report(version, now)),
        ]
        files.append(
            manifest(
                version, mode=mode, created_at=now, files=files, code_version=self._code_version
            )
        )
        folder = out_dir / f"{stem}_{mode}_{now:%Y%m%dT%H%M%SZ}"
        folder.mkdir(parents=True, exist_ok=False)
        for f in files:
            (folder / f.name).write_bytes(f.content.encode(f.encoding))
        deployed = None
        if deploy_dir is not None:
            deploy_dir.mkdir(parents=True, exist_ok=True)
            deployed = deploy_dir / f"{stem}.cfg"
            deployed.write_bytes(config_text.encode("ascii"))
        self._store.add_audit(
            AuditEntry(
                now,
                actor,
                channel,
                "exported",
                version.id,
                details={
                    "mode": str(mode),
                    "account_login": account_login,
                    "folder": str(folder),
                    "deployed_to": str(deployed) if deployed else None,
                },
            )
        )
        return ExportResult(folder=folder, files=[f.name for f in files], deployed_to=deployed)

    def _report(self, version: StrategyVersion, now: datetime) -> str:
        lines = [
            f"# {version.strategy_id} {version.semver} (version #{version.id})",
            "",
            f"- state: {version.state}",
            f"- symbol: {version.symbol}, family: {version.family}",
            f"- parameters: {_params(version.params)}",
            f"- config hash: {version.config_hash}",
            f"- study: #{version.study_id}, snapshot: #{version.snapshot_id}",
            f"- code version: {version.code_version}",
            f"- report generated: {now:%Y-%m-%d %H:%M} UTC",
            "",
            "## Gates (newest result of each)",
            "",
        ]
        for gate, result in sorted(self._latest(version.id).items()):
            verdict = "PASS" if result.passed else "FAIL"
            if result.override_reason:
                verdict += f" (accepted by {result.actor}: {result.override_reason})"
            lines.append(f"### {gate.value}: {verdict}, {result.evaluated_at:%Y-%m-%d %H:%M} UTC")
            lines += [
                f"- {c['name']}: {c['value']} (needs {c['limit']}) {'ok' if c['ok'] else 'FAIL'}"
                for c in result.checks
            ]
            lines.append("")
        return "\n".join(lines) + "\n"


def _params(params: Mapping[str, float]) -> str:
    return " ".join(f"{k}={v:g}" for k, v in params.items())
