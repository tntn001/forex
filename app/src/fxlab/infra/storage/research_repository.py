"""SQLite storage of studies, walk-forward windows, holdout accesses and pair screenings."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import Engine, insert, select, update
from sqlalchemy.exc import IntegrityError

from fxlab.infra.storage.parquet import write_parquet
from fxlab.infra.storage.tables import (
    holdout_access,
    pair_screening_results,
    pair_screenings,
    studies,
    wf_windows,
)
from fxlab.research.walkforward import TimeRange
from fxlab.screening.ranking import PairScreen
from fxlab.services.catalog import ScreeningRecord, ScreeningRow
from fxlab.services.research import NewStudy, StoredStudy, StudyStatus


def json_safe(value: Any) -> Any:
    """NaN and infinities become None: JSON has no such numbers."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: json_safe(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [json_safe(v) for v in value]
    return value


class SqlResearchRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    # ------------------------------------------------------------------ studies

    def create_study(self, study: NewStudy) -> int:
        values = {
            "created_at": study.created_at,
            "status": "running",
            "snapshot_id": study.snapshot_id,
            "symbol": study.symbol,
            "strategy_family": study.strategy_family,
            "wf_config": json_safe(study.wf_config),
            "search": json_safe(study.search),
            "backtest_config": json_safe(study.backtest_config),
            "code_version": study.code_version,
        }
        with self._engine.begin() as conn:
            key = conn.execute(insert(studies).values(**values)).inserted_primary_key
        assert key is not None  # noqa: S101
        return int(key[0])

    def complete_study(  # noqa: PLR0913 - one row update
        self,
        study_id: int,
        *,
        finished_at: datetime,
        n_trials: int,
        holdout: TimeRange,
        final_params: dict[str, float] | None,
        final_score: float | None,
        oos_metrics: dict[str, Any],
        summary: dict[str, Any],
        windows: list[dict[str, Any]],
    ) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                update(studies)
                .where(studies.c.id == study_id)
                .values(
                    status="completed",
                    finished_at=finished_at,
                    n_trials=n_trials,
                    holdout_from=holdout.start.to_pydatetime(),
                    holdout_to=holdout.end.to_pydatetime(),
                    final_params=final_params,
                    final_score=final_score,
                    oos_metrics=json_safe(oos_metrics),
                    summary=json_safe(summary),
                )
            )
            if windows:
                conn.execute(
                    insert(wf_windows),
                    [{"study_id": study_id, **json_safe(w)} for w in windows],
                )

    def end_study(
        self, study_id: int, *, status: StudyStatus, finished_at: datetime, error: str | None
    ) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                update(studies)
                .where(studies.c.id == study_id)
                .values(status=status, finished_at=finished_at, error=error)
            )

    def study(self, study_id: int) -> StoredStudy | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(studies).where(studies.c.id == study_id)).mappings().first()
        return StoredStudy(**row) if row else None

    def studies(self, limit: int) -> list[StoredStudy]:
        """The newest ``limit`` studies, newest first."""
        query = select(studies).order_by(studies.c.id.desc()).limit(limit)
        with self._engine.connect() as conn:
            return [StoredStudy(**row) for row in conn.execute(query).mappings()]

    def windows(self, study_id: int) -> list[dict[str, Any]]:
        query = (
            select(wf_windows).where(wf_windows.c.study_id == study_id).order_by(wf_windows.c.idx)
        )
        with self._engine.connect() as conn:
            return [dict(row) for row in conn.execute(query).mappings()]

    # ------------------------------------------------------------------ holdout (FR-44)

    def record_holdout_access(
        self, candidate_hash: str, study_id: int, at: datetime, params: dict[str, float]
    ) -> datetime | None:
        try:
            with self._engine.begin() as conn:
                conn.execute(
                    insert(holdout_access).values(
                        candidate_hash=candidate_hash,
                        study_id=study_id,
                        accessed_at=at,
                        params=params,
                    )
                )
        except IntegrityError:
            query = select(holdout_access.c.accessed_at).where(
                holdout_access.c.candidate_hash == candidate_hash
            )
            with self._engine.connect() as conn:
                earlier: datetime = conn.execute(query).scalar_one()
            return earlier
        return None

    def holdout_metrics(self, candidate_hash: str) -> tuple[bool, dict[str, Any] | None]:
        """(whether the holdout was accessed, its metrics if the run finished)."""
        query = select(holdout_access.c.metrics).where(
            holdout_access.c.candidate_hash == candidate_hash
        )
        with self._engine.connect() as conn:
            row = conn.execute(query).first()
        return (False, None) if row is None else (True, row[0])

    def set_holdout_metrics(self, candidate_hash: str, metrics: dict[str, Any]) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                update(holdout_access)
                .where(holdout_access.c.candidate_hash == candidate_hash)
                .values(metrics=json_safe(metrics))
            )

    # ------------------------------------------------------------------ pair screening

    def add_screening(  # noqa: PLR0913 - one screening run and its rows
        self,
        *,
        run_at: datetime,
        snapshot_id: int,
        window: tuple[datetime, datetime],
        config: dict[str, Any],
        code_version: str,
        pairs: Sequence[PairScreen],
    ) -> int:
        with self._engine.begin() as conn:
            key = conn.execute(
                insert(pair_screenings).values(
                    run_at=run_at,
                    snapshot_id=snapshot_id,
                    window_from=window[0],
                    window_to=window[1],
                    config=json_safe(config),
                    code_version=code_version,
                )
            ).inserted_primary_key
            assert key is not None  # noqa: S101
            if pairs:
                conn.execute(
                    insert(pair_screening_results),
                    [
                        {
                            "screening_id": key[0],
                            "symbol": p.metrics.symbol,
                            "rank": p.rank,
                            "score": p.score,
                            "passed": p.passed,
                            "rejections": list(p.rejections),
                            "components": json_safe(p.components),
                            "metrics": json_safe(p.metrics.as_dict()),
                        }
                        for p in pairs
                    ],
                )
        return int(key[0])

    def screenings(self, limit: int) -> list[ScreeningRecord]:
        """The newest ``limit`` pair screenings with their rows (best rank first)."""
        runs = select(pair_screenings).order_by(pair_screenings.c.id.desc()).limit(limit)
        with self._engine.connect() as conn:
            headers = conn.execute(runs).mappings().all()
            rows = conn.execute(
                select(pair_screening_results)
                .where(pair_screening_results.c.screening_id.in_([h["id"] for h in headers]))
                .order_by(pair_screening_results.c.rank)
            ).mappings()
            pairs: dict[int, list[ScreeningRow]] = {}
            for r in rows:
                pairs.setdefault(r["screening_id"], []).append(
                    ScreeningRow(
                        symbol=r["symbol"],
                        rank=r["rank"],
                        score=r["score"],
                        passed=r["passed"],
                        rejections=tuple(r["rejections"]),
                        components=dict(r["components"]),
                        metrics=dict(r["metrics"]),
                    )
                )
        return [
            ScreeningRecord(
                id=h["id"],
                run_at=h["run_at"],
                snapshot_id=h["snapshot_id"],
                window_from=h["window_from"],
                window_to=h["window_to"],
                code_version=h["code_version"],
                pairs=pairs.get(h["id"], []),
            )
            for h in headers
        ]


class ParquetResearchArtifacts:
    """Trade lists and equity curves of studies (section 7.1: Parquet, referenced by id)."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def write(self, study_id: int, name: str, frame: pd.DataFrame) -> str:
        path = self._root / f"study_{study_id}" / f"{name}.parquet"
        write_parquet(frame, path)
        return str(path)

    def read(self, study_id: int, name: str) -> pd.DataFrame | None:
        path = self._root / f"study_{study_id}" / f"{name}.parquet"
        return pd.read_parquet(path) if path.is_file() else None
