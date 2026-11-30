"""Research use cases (M5): walk-forward studies and the one-time holdout run.

A study is recorded as ``running`` before any work starts and ends as ``completed``,
``cancelled`` or ``failed``. The holdout access is recorded before the holdout backtest
runs, so a crash still counts as a look at the holdout (FR-44).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol

import pandas as pd

from fxlab.backtest.costs import DEFAULT_COMMISSION_PER_LOT_SIDE
from fxlab.backtest.engine import BacktestConfig, BacktestResult
from fxlab.backtest.metrics import Metrics, compute_metrics
from fxlab.research.optimize import (
    Progress,
    ResearchCancelled,
    StopFlag,
    candidates,
    grid,
    random_sample,
)
from fxlab.research.study import StudyOutcome, run_holdout, run_study
from fxlab.research.walkforward import TimeRange, WalkForwardConfig
from fxlab.rules.families import FAMILIES
from fxlab.services.market_terms import (
    SnapshotBars,
    SnapshotCatalog,
    cost_model,
    find_snapshot,
    snapshot_bars,
)

log = logging.getLogger(__name__)

StudyStatus = Literal["running", "completed", "cancelled", "failed"]


class ResearchError(Exception):
    """A research request cannot be carried out."""


def metrics_json(metrics: Metrics) -> dict[str, Any]:
    """JSON-ready metrics: NaN becomes None, durations become hours."""
    out: dict[str, Any] = {}
    for key, value in asdict(metrics).items():
        if isinstance(value, timedelta):
            out[key] = value / timedelta(hours=1)
        elif isinstance(value, float) and math.isnan(value):
            out[key] = None
        else:
            out[key] = value
    return out


def _clean(value: float) -> float | None:
    return value if math.isfinite(value) else None


@dataclass(frozen=True, slots=True)
class SearchSpec:
    method: Literal["grid", "random"] = "grid"
    count: int = 0  # random search: parameter sets drawn from the grid
    seed: int = 0

    def __post_init__(self) -> None:
        if self.method == "random" and self.count < 1:
            raise ValueError("random search needs a positive count")


@dataclass(frozen=True, slots=True)
class NewStudy:
    created_at: datetime
    snapshot_id: int
    symbol: str
    strategy_family: str
    wf_config: dict[str, Any]
    search: dict[str, Any]
    backtest_config: dict[str, Any]
    code_version: str


@dataclass(frozen=True, slots=True)
class StoredStudy:
    id: int
    status: str
    created_at: datetime
    finished_at: datetime | None
    snapshot_id: int
    symbol: str
    strategy_family: str
    wf_config: dict[str, Any]
    search: dict[str, Any]
    backtest_config: dict[str, Any]
    n_trials: int | None
    code_version: str
    holdout_from: datetime | None
    holdout_to: datetime | None
    final_params: dict[str, float] | None
    final_score: float | None
    oos_metrics: dict[str, Any] | None
    summary: dict[str, Any] | None
    error: str | None


class ResearchStore(Protocol):
    def create_study(self, study: NewStudy) -> int: ...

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
    ) -> None: ...

    def end_study(
        self, study_id: int, *, status: StudyStatus, finished_at: datetime, error: str | None
    ) -> None: ...

    def study(self, study_id: int) -> StoredStudy | None: ...

    def windows(self, study_id: int) -> list[dict[str, Any]]: ...

    def record_holdout_access(
        self, candidate_hash: str, study_id: int, at: datetime, params: dict[str, float]
    ) -> datetime | None:
        """Record the access; returns the earlier access time instead if there was one."""
        ...

    def set_holdout_metrics(self, candidate_hash: str, metrics: dict[str, Any]) -> None: ...


class ResearchArtifacts(Protocol):
    def write(self, study_id: int, name: str, frame: pd.DataFrame) -> str: ...


@dataclass(frozen=True, slots=True)
class StudyReport:
    study_id: int
    snapshot_hash: str
    outcome: StudyOutcome


@dataclass(frozen=True, slots=True)
class HoldoutReport:
    study: StoredStudy
    candidate_hash: str
    result: BacktestResult
    metrics: Metrics


def candidate_hash(
    family: str, symbol: str, params: Mapping[str, float], snapshot_hash: str
) -> str:
    """Identity of a candidate for FR-44 (one holdout run each)."""
    text = json.dumps(
        {"family": family, "symbol": symbol, "params": dict(params), "snapshot": snapshot_hash},
        sort_keys=True,
    )
    return hashlib.sha256(text.encode()).hexdigest()


class ResearchService:
    def __init__(  # noqa: PLR0913 - explicit dependencies, wired once in bootstrap
        self,
        catalog: SnapshotCatalog,
        bars: SnapshotBars,
        store: ResearchStore,
        artifacts: ResearchArtifacts,
        *,
        code_version: str,
        config: BacktestConfig | None = None,
        commission_per_lot_side: float = DEFAULT_COMMISSION_PER_LOT_SIDE,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._catalog = catalog
        self._bars = bars
        self._store = store
        self._artifacts = artifacts
        self._code_version = code_version
        self._config = config or BacktestConfig()
        self._commission = commission_per_lot_side
        self._clock = clock

    def run_study(  # noqa: PLR0913 - the study request and its run controls
        self,
        symbol: str,
        *,
        family: str = "trend",
        walk_forward: WalkForwardConfig | None = None,
        search: SearchSpec | None = None,
        snapshot: str | None = None,
        workers: int = 1,
        progress: Progress | None = None,
        should_stop: StopFlag | None = None,
    ) -> StudyReport:
        if family not in FAMILIES:
            raise ResearchError(f"unknown strategy family {family!r}; known: {sorted(FAMILIES)}")
        wf = walk_forward or WalkForwardConfig()
        search = search or SearchSpec()
        record = find_snapshot(self._catalog, snapshot)
        bars = snapshot_bars(self._bars, record, symbol)
        spec, costs = cost_model(self._catalog, symbol, self._commission)
        space = FAMILIES[family].space
        points = (
            grid(space)
            if search.method == "grid"
            else random_sample(space, search.count, search.seed)
        )
        params = candidates(FAMILIES[family], points)

        study_id = self._store.create_study(
            NewStudy(
                created_at=self._clock(),
                snapshot_id=record.id,
                symbol=symbol,
                strategy_family=family,
                wf_config=asdict(wf),
                search=asdict(search) | {"space": {k: list(v) for k, v in space.items()}},
                backtest_config=asdict(self._config)
                | {
                    "commission_per_lot_side": self._commission,
                    "slippage_points": costs.slippage_points,
                },
                code_version=self._code_version,
            )
        )
        log.info(
            "study started", extra={"study_id": study_id, "symbol": symbol, "trials": len(params)}
        )
        try:
            outcome = run_study(
                bars,
                family=family,
                spec=spec,
                costs=costs,
                params=params,
                walk_forward=wf,
                config=self._config,
                workers=workers,
                progress=progress,
                should_stop=should_stop,
            )
        except BaseException as exc:
            stopped = isinstance(exc, ResearchCancelled | KeyboardInterrupt)
            status: StudyStatus = "cancelled" if stopped else "failed"
            self._store.end_study(
                study_id, status=status, finished_at=self._clock(), error=repr(exc)
            )
            log.info("study ended", extra={"study_id": study_id, "status": status})
            raise

        self._artifacts.write(study_id, "oos_trades", outcome.oos.trades)
        equity = outcome.oos.equity.rename("equity").rename_axis("time_utc").reset_index()
        self._artifacts.write(study_id, "oos_equity", equity)
        self._store.complete_study(
            study_id,
            finished_at=self._clock(),
            n_trials=outcome.trials,
            holdout=outcome.split.holdout,
            final_params=outcome.final_params,
            final_score=_clean(outcome.final_score),
            oos_metrics=metrics_json(outcome.oos_metrics),
            summary={
                "windows": len(outcome.windows),
                "profitable_oos_share": outcome.profitable_oos_share,
                "oos_is_efficiency": _clean(outcome.oos_is_efficiency),
                "usable_from": outcome.split.usable_start.isoformat(),
                "oos_net_profit_2x_costs": outcome.oos_net_profit_2x_costs,
                "dd_limit_hit_at": (
                    outcome.dd_limit_hit_at.isoformat() if outcome.dd_limit_hit_at else None
                ),
            },
            windows=[
                {
                    "idx": w.window.index,
                    "is_from": w.window.in_sample.start.to_pydatetime(),
                    "is_to": w.window.in_sample.end.to_pydatetime(),
                    "oos_from": w.window.out_of_sample.start.to_pydatetime(),
                    "oos_to": w.window.out_of_sample.end.to_pydatetime(),
                    "best_params": w.params,
                    "is_score": _clean(w.is_score),
                    "is_metrics": metrics_json(w.is_metrics) if w.is_metrics else None,
                    "oos_metrics": metrics_json(w.oos_metrics),
                }
                for w in outcome.windows
            ],
        )
        log.info("study completed", extra={"study_id": study_id})
        return StudyReport(study_id=study_id, snapshot_hash=record.content_hash, outcome=outcome)

    def study(self, study_id: int) -> tuple[StoredStudy, list[dict[str, Any]]]:
        stored = self._store.study(study_id)
        if stored is None:
            raise ResearchError(f"no study {study_id}")
        return stored, self._store.windows(study_id)

    def run_holdout(self, study_id: int) -> HoldoutReport:
        """FR-44: the study's candidate on the holdout, once per candidate."""
        study, _ = self.study(study_id)
        if study.status != "completed":
            raise ResearchError(f"study {study_id} is {study.status}, not completed")
        if study.final_params is None or study.holdout_from is None or study.holdout_to is None:
            raise ResearchError(f"study {study_id} has no candidate to test on the holdout")
        record = self._catalog.snapshot_by_id(study.snapshot_id)
        if record is None:
            raise ResearchError(f"snapshot {study.snapshot_id} of study {study_id} is missing")
        key = candidate_hash(
            study.strategy_family, study.symbol, study.final_params, record.content_hash
        )
        earlier = self._store.record_holdout_access(
            key, study_id, self._clock(), study.final_params
        )
        if earlier is not None:
            raise ResearchError(
                f"the holdout of this candidate was already run on {earlier:%Y-%m-%d %H:%M} UTC; "
                "it is marked as seen and cannot be run again (FR-44)"
            )
        bars = snapshot_bars(self._bars, record, study.symbol)
        spec, costs = cost_model(self._catalog, study.symbol, self._commission)
        result = run_holdout(
            bars,
            family=study.strategy_family,
            params=study.final_params,
            holdout=TimeRange(pd.Timestamp(study.holdout_from), pd.Timestamp(study.holdout_to)),
            spec=spec,
            costs=costs,
            config=self._config,
        )
        metrics = compute_metrics(result)
        self._store.set_holdout_metrics(key, metrics_json(metrics))
        self._artifacts.write(study_id, "holdout_trades", result.trades)
        log.info("holdout run", extra={"study_id": study_id, "candidate": key[:12]})
        return HoldoutReport(study=study, candidate_hash=key, result=result, metrics=metrics)
