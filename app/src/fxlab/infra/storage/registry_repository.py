"""SQLite storage of strategy versions, gate results and the audit log (M6).

The audit log is append-only at the database level too (triggers in migration 0004).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import Connection, Engine, insert, select, update

from fxlab.infra.storage.research_repository import json_safe
from fxlab.infra.storage.tables import audit_log, gate_results, strategy_versions
from fxlab.registry.lifecycle import Channel, Gate, State
from fxlab.registry.versions import StrategyVersion
from fxlab.services.registry import AuditEntry, NewVersion, RegistryError, StoredGate


class ConcurrentChangeError(RegistryError):
    """A version was not in the expected state when it was changed."""


def _version(row: Mapping[Any, Any]) -> StrategyVersion:
    values = dict(row)
    values["state"] = State(values["state"])
    return StrategyVersion(**values)


def _insert_audit(conn: Connection, entry: AuditEntry, version_id: int | None = None) -> None:
    conn.execute(
        insert(audit_log).values(
            at=entry.at,
            actor=entry.actor,
            channel=entry.channel.value,
            action=entry.action,
            version_id=entry.version_id if version_id is None else version_id,
            reason=entry.reason,
            details=json_safe(entry.details),
        )
    )


class SqlRegistryRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def create_version(self, version: NewVersion, audit: AuditEntry) -> StrategyVersion:
        values = {
            "family": version.family,
            "symbol": version.symbol,
            "semver": version.semver,
            "params": version.params,
            "config_hash": version.config_hash,
            "snapshot_id": version.snapshot_id,
            "study_id": version.study_id,
            "code_version": version.code_version,
            "ea_min_version": version.ea_min_version,
            "state": State.DRAFT.value,
            "created_at": version.created_at,
        }
        with self._engine.begin() as conn:
            key = conn.execute(insert(strategy_versions).values(**values)).inserted_primary_key
            assert key is not None  # noqa: S101
            _insert_audit(conn, audit, version_id=int(key[0]))
        created = self.version(int(key[0]))
        assert created is not None  # noqa: S101
        return created

    def _select(self, *conditions: Any) -> list[StrategyVersion]:
        query = select(strategy_versions).where(*conditions).order_by(strategy_versions.c.id)
        with self._engine.connect() as conn:
            return [_version(row) for row in conn.execute(query).mappings()]

    def version(self, version_id: int) -> StrategyVersion | None:
        rows = self._select(strategy_versions.c.id == version_id)
        return rows[0] if rows else None

    def version_by_hash(self, config_hash: str) -> StrategyVersion | None:
        rows = self._select(strategy_versions.c.config_hash == config_hash)
        return rows[0] if rows else None

    def versions(self) -> list[StrategyVersion]:
        return self._select()

    def semvers(self, family: str, symbol: str) -> list[str]:
        return [
            v.semver
            for v in self._select(
                strategy_versions.c.family == family, strategy_versions.c.symbol == symbol
            )
        ]

    def set_states(
        self, changes: Sequence[tuple[int, State, State]], audit: Sequence[AuditEntry]
    ) -> None:
        with self._engine.begin() as conn:
            for version_id, expected, new in changes:
                done = conn.execute(
                    update(strategy_versions)
                    .where(
                        strategy_versions.c.id == version_id,
                        strategy_versions.c.state == expected.value,
                    )
                    .values(state=new.value)
                ).rowcount
                if done != 1:
                    raise ConcurrentChangeError(
                        f"version #{version_id} is no longer {expected}; nothing was changed"
                    )
            for entry in audit:
                _insert_audit(conn, entry)

    def add_gate_result(self, version_id: int, result: StoredGate, audit: AuditEntry) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                insert(gate_results).values(
                    version_id=version_id,
                    gate=result.gate.value,
                    passed=result.passed,
                    checks=json_safe(result.checks),
                    thresholds=json_safe(result.thresholds),
                    details=json_safe(result.details),
                    evaluated_at=result.evaluated_at,
                    actor=result.actor,
                    override_reason=result.override_reason,
                )
            )
            _insert_audit(conn, audit)

    def gate_results(self, version_id: int) -> list[StoredGate]:
        query = (
            select(gate_results)
            .where(gate_results.c.version_id == version_id)
            .order_by(gate_results.c.id)
        )
        with self._engine.connect() as conn:
            rows = conn.execute(query).mappings().all()
        return [
            StoredGate(
                gate=Gate(r["gate"]),
                passed=r["passed"],
                checks=r["checks"],
                thresholds=r["thresholds"],
                details=r["details"],
                evaluated_at=r["evaluated_at"],
                actor=r["actor"],
                override_reason=r["override_reason"],
            )
            for r in rows
        ]

    def add_audit(self, entry: AuditEntry) -> None:
        with self._engine.begin() as conn:
            _insert_audit(conn, entry)

    def audit(self, version_id: int | None) -> list[AuditEntry]:
        query = select(audit_log).order_by(audit_log.c.id)
        if version_id is not None:
            query = query.where(audit_log.c.version_id == version_id)
        with self._engine.connect() as conn:
            rows = conn.execute(query).mappings().all()
        return [
            AuditEntry(
                at=r["at"],
                actor=r["actor"],
                channel=Channel(r["channel"]),
                action=r["action"],
                version_id=r["version_id"],
                reason=r["reason"],
                details=r["details"],
            )
            for r in rows
        ]
