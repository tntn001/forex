"""Hard filters (FR-11) and weighted ranking (FR-12) of screened pairs.

Each scored metric is turned into a rank-based value in [0, 1] across the screened pairs
(1 = best), then weighted. Ranks need no scale assumptions, at the price of saying only
"better or worse than the other pairs". Every component stays visible next to the score.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import pandas as pd

from fxlab.screening.metrics import PairMetrics

# metric -> True when a higher value is better
SCORED: Mapping[str, bool] = {
    "cost_ratio": False,
    "feasible_signal_share": True,
    "atr_cv_monthly": False,
    "regime_switches_per_month": False,
    "weekend_gap_p95_atr": False,
}


@dataclass(frozen=True, slots=True)
class ScreeningConfig:
    """Thresholds and weights are proposals (section 5.2) until the owner sets them."""

    window_years: float = 2.0
    min_quality_score: float = 0.99
    max_cost_ratio: float = 0.20
    min_feasible_signal_share: float = 0.50  # section 3.1: below it a pair is not traded
    weights: Mapping[str, float] = field(
        default_factory=lambda: {
            "cost_ratio": 0.35,
            "feasible_signal_share": 0.25,
            "atr_cv_monthly": 0.15,
            "regime_switches_per_month": 0.15,
            "weekend_gap_p95_atr": 0.10,
        }
    )

    def __post_init__(self) -> None:
        unknown = set(self.weights) - set(SCORED)
        if unknown:
            raise ValueError(f"no such scored metric: {sorted(unknown)}")
        if any(w < 0 for w in self.weights.values()) or sum(self.weights.values()) <= 0:
            raise ValueError("weights must be non-negative with a positive sum")


@dataclass(frozen=True, slots=True)
class PairScreen:
    metrics: PairMetrics
    components: dict[str, float]  # rank value per scored metric, 1 = best
    score: float  # weighted mean of the components, 0..1
    rejections: tuple[str, ...]  # hard filters failed; empty when the pair passes
    rank: int  # 1 = best; passing pairs rank before rejected ones

    @property
    def passed(self) -> bool:
        return not self.rejections


def rejections(metrics: PairMetrics, config: ScreeningConfig) -> tuple[str, ...]:
    reasons = []
    if metrics.quality_score < config.min_quality_score:
        reasons.append("data_quality")
    if not metrics.cost_ratio <= config.max_cost_ratio:
        reasons.append("cost_too_high")
    if not metrics.feasible_signal_share >= config.min_feasible_signal_share:
        reasons.append("too_few_feasible_signals")
    return tuple(reasons)


def _components(pairs: Sequence[PairMetrics]) -> list[dict[str, float]]:
    frame = pd.DataFrame([{m: getattr(p, m) for m in SCORED} for p in pairs])
    values: dict[str, pd.Series] = {}
    for metric, higher_better in SCORED.items():
        ranks = frame[metric].rank(ascending=higher_better, method="average")
        n = ranks.notna().sum()
        values[metric] = ((ranks - 1) / (n - 1) if n > 1 else ranks.notna().astype(float)).fillna(
            0.0
        )
    return [{m: float(values[m].iloc[i]) for m in SCORED} for i in range(len(pairs))]


def rank_pairs(pairs: Sequence[PairMetrics], config: ScreeningConfig) -> list[PairScreen]:
    """Pairs ordered best first: passing pairs by score, then rejected pairs by score."""
    if not pairs:
        return []
    total = sum(config.weights.values())
    rows = []
    for metrics, components in zip(pairs, _components(pairs), strict=True):
        score = sum(config.weights.get(m, 0.0) * v for m, v in components.items()) / total
        rows.append((metrics, components, score, rejections(metrics, config)))
    rows.sort(key=lambda r: (bool(r[3]), -r[2] if math.isfinite(r[2]) else math.inf))
    return [
        PairScreen(metrics=m, components=c, score=s, rejections=r, rank=i)
        for i, (m, c, s, r) in enumerate(rows, start=1)
    ]
