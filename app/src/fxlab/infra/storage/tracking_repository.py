"""SQLite storage of shadow tracking: tracked versions, paper trades, EA journals, alerts, runs."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pandas as pd
from sqlalchemy import Engine, delete, func, insert, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from fxlab.infra.storage.research_repository import json_safe
from fxlab.infra.storage.tables import alerts, ea_journal, paper_trades, tracking, tracking_runs
from fxlab.services.tracking import (
    JOURNAL_FIELDS,
    PAPER_COLUMNS,
    RunRecord,
    StoredAlert,
    TrackedVersion,
)
from fxlab.tracking.alerts import AlertCandidate

_TIMES = ("signal_time", "entry_time", "exit_time")


def _records(frame: pd.DataFrame, times: Sequence[str]) -> list[dict[str, Any]]:
    rows = []
    for record in frame.to_dict("records"):
        row: dict[str, Any] = {}
        for key, value in record.items():
            if key in times:
                row[str(key)] = pd.Timestamp(value).tz_convert(UTC).to_pydatetime()
            elif isinstance(value, float) and pd.isna(value):
                row[str(key)] = None
            elif hasattr(value, "item"):  # numpy scalar
                row[str(key)] = value.item()
            else:
                row[str(key)] = value
        rows.append(row)
    return rows


def _frame(rows: Sequence[Any], columns: Sequence[str], times: Sequence[str]) -> pd.DataFrame:
    frame = pd.DataFrame([dict(r) for r in rows], columns=list(columns))
    for column in times:
        frame[column] = pd.to_datetime(frame[column], utc=True)
    return frame


class SqlTrackingRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def tracked(self) -> list[TrackedVersion]:
        with self._engine.connect() as conn:
            rows = conn.execute(select(tracking).order_by(tracking.c.version_id)).mappings()
            return [TrackedVersion(**dict(r)) for r in rows]

    def add_tracking(self, tracked: TrackedVersion) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                insert(tracking).values(
                    version_id=tracked.version_id,
                    started_at=tracked.started_at,
                    journal_stem=tracked.journal_stem,
                    added_by=tracked.added_by,
                    reason=tracked.reason,
                )
            )

    def replace_paper(self, version_id: int, trades: pd.DataFrame) -> None:
        rows = [r | {"version_id": version_id} for r in _records(trades[PAPER_COLUMNS], _TIMES)]
        with self._engine.begin() as conn:
            conn.execute(delete(paper_trades).where(paper_trades.c.version_id == version_id))
            if rows:
                conn.execute(insert(paper_trades), rows)

    def paper(self, version_id: int) -> pd.DataFrame:
        query = (
            select(*(paper_trades.c[c] for c in PAPER_COLUMNS))
            .where(paper_trades.c.version_id == version_id)
            .order_by(paper_trades.c.entry_time)
        )
        with self._engine.connect() as conn:
            rows = conn.execute(query).mappings().all()
        return _frame(rows, PAPER_COLUMNS, _TIMES)

    def journal_lines(self, stem: str) -> int:
        query = select(func.max(ea_journal.c.line)).where(ea_journal.c.journal_stem == stem)
        with self._engine.connect() as conn:
            return int(conn.execute(query).scalar() or 0)

    def add_journal(self, stem: str, rows: pd.DataFrame) -> None:
        records = [r | {"journal_stem": stem} for r in _records(rows[JOURNAL_FIELDS], ("time",))]
        if records:
            with self._engine.begin() as conn:
                conn.execute(insert(ea_journal), records)

    def journal(self, stem: str) -> pd.DataFrame:
        query = (
            select(*(ea_journal.c[c] for c in JOURNAL_FIELDS))
            .where(ea_journal.c.journal_stem == stem)
            .order_by(ea_journal.c.line)
        )
        with self._engine.connect() as conn:
            rows = conn.execute(query).mappings().all()
        return _frame(rows, JOURNAL_FIELDS, ("time",))

    def add_alerts(
        self, version_id: int | None, candidates: Sequence[AlertCandidate], now: datetime
    ) -> int:
        added = 0
        with self._engine.begin() as conn:
            for c in candidates:
                result = conn.execute(
                    sqlite_insert(alerts)
                    .values(
                        created_at=now,
                        version_id=version_id,
                        kind=c.kind,
                        severity=c.severity.value,
                        key=c.key,
                        message=c.message,
                        suggestion=c.suggestion,
                    )
                    .on_conflict_do_nothing(index_elements=["key"])
                )
                added += result.rowcount
        return added

    def alerts(self, *, open_only: bool) -> list[StoredAlert]:
        query = select(alerts).order_by(alerts.c.id)
        if open_only:
            query = query.where(alerts.c.acknowledged_at.is_(None))
        with self._engine.connect() as conn:
            rows = conn.execute(query).mappings().all()
        return [StoredAlert(**{k: v for k, v in dict(r).items() if k != "key"}) for r in rows]

    def acknowledge(self, alert_id: int, actor: str, now: datetime) -> bool:
        with self._engine.begin() as conn:
            done = conn.execute(
                update(alerts)
                .where(alerts.c.id == alert_id, alerts.c.acknowledged_at.is_(None))
                .values(acknowledged_at=now, acknowledged_by=actor)
            ).rowcount
        return done == 1

    def start_run(self, now: datetime) -> int:
        with self._engine.begin() as conn:
            key = conn.execute(
                insert(tracking_runs).values(started_at=now, status="running", details={})
            ).inserted_primary_key
        assert key is not None  # noqa: S101
        return int(key[0])

    def finish_run(
        self, run_id: int, now: datetime, status: str, error: str | None, details: dict[str, Any]
    ) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                update(tracking_runs)
                .where(tracking_runs.c.id == run_id)
                .values(finished_at=now, status=status, error=error, details=json_safe(details))
            )

    def runs(self, limit: int) -> list[RunRecord]:
        query = select(tracking_runs).order_by(tracking_runs.c.id.desc()).limit(limit)
        with self._engine.connect() as conn:
            return [RunRecord(**dict(r)) for r in conn.execute(query).mappings()]
