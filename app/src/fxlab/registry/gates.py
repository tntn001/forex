"""Approval gates G-1 to G-5 (section 9). Every figure is after costs.

Thresholds are the document's proposals (Q4) until the owner sets them; each stored gate
result keeps the thresholds it was judged against. A check whose value is missing fails.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

from fxlab.backtest.parity import MAX_PNL_DIFF, MIN_MATCH
from fxlab.registry.lifecycle import Gate
from fxlab.rules.families import FAMILIES


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    value: Any
    limit: str  # human-readable rule, e.g. ">= 1.2"
    ok: bool


@dataclass(frozen=True, slots=True)
class GateResult:
    gate: Gate
    checks: tuple[Check, ...]
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(c.ok for c in self.checks)

    def checks_json(self) -> list[dict[str, Any]]:
        return [asdict(c) for c in self.checks]


@dataclass(frozen=True, slots=True)
class GateThresholds:
    # G-2 walk-forward OOS, joined at the account's capital and minimum lot
    g2_min_profit_factor: float = 1.20
    g2_max_drawdown_pct: float = 20.0
    g2_mc_limit: float = 0.30  # drawdown the Monte Carlo looks for (RK-03)
    g2_mc_trades: int = 200
    g2_mc_max_probability: float = 0.20
    g2_min_trades: int = 100
    g2_min_profitable_windows: float = 0.60
    g2_min_efficiency: float = 0.5
    # G-3 holdout
    g3_min_profit_factor: float = 1.10
    g3_max_drawdown_pct: float = 25.0
    # G-4 MT5 parity (see backtest.parity)
    g4_min_match: float = MIN_MATCH
    g4_max_pnl_diff: float = MAX_PNL_DIFF
    # G-5 demo forward (Q5 proposal: 8 weeks and 30 trades)
    g5_min_weeks: float = 8.0
    g5_min_trades: int = 30

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _number(value: Any) -> float:
    if value is None:
        return math.nan
    return float(value)


def _at_least(name: str, value: Any, limit: float) -> Check:
    number = _number(value)
    return Check(name, value, f">= {limit:g}", number >= limit)


def _at_most(name: str, value: Any, limit: float) -> Check:
    number = _number(value)
    return Check(name, value, f"<= {limit:g}", number <= limit)


def _positive(name: str, value: Any) -> Check:
    return Check(name, value, "> 0", _number(value) > 0)


def gate_static(family: str, params: Mapping[str, float]) -> GateResult:
    """G-1: known family, every parameter known and inside its declared domain, valid rules."""
    checks = [Check("family", family, "in the rule library", family in FAMILIES)]
    if family in FAMILIES:
        strategy = FAMILIES[family]
        for name, value in params.items():
            domain = strategy.space.get(name)
            ok = domain is not None and min(domain) <= value <= max(domain)
            limit = f"in [{min(domain):g}, {max(domain):g}]" if domain else "a known parameter"
            checks.append(Check(f"param {name}", value, limit, ok))
        missing = sorted(set(strategy.space) - set(params))
        checks.append(Check("parameters complete", missing or "yes", "all set", not missing))
        try:
            strategy.validate(params)
            error = None
        except ValueError as exc:
            error = str(exc)
        # FR-23: the library has no rule without SL and no martingale/grid/averaging
        checks.append(Check("rule library constraints", error or "ok", "valid", error is None))
    return GateResult(Gate.G1, tuple(checks))


def gate_walk_forward(
    *,
    oos_metrics: Mapping[str, Any],
    summary: Mapping[str, Any],
    mc_probability: float,
    thresholds: GateThresholds,
) -> GateResult:
    """G-2 on the joined OOS record of the version's study."""
    t = thresholds
    return GateResult(
        Gate.G2,
        (
            _at_least("profit factor", oos_metrics.get("profit_factor"), t.g2_min_profit_factor),
            _positive("expectancy (R)", oos_metrics.get("expectancy_r")),
            _at_most("max drawdown %", oos_metrics.get("max_drawdown_pct"), t.g2_max_drawdown_pct),
            _at_most(
                f"P(DD >= {t.g2_mc_limit:.0%} in {t.g2_mc_trades} trades)",
                mc_probability,
                t.g2_mc_max_probability,
            ),
            _at_least("OOS trades", oos_metrics.get("trades"), t.g2_min_trades),
            _at_least(
                "profitable OOS windows",
                summary.get("profitable_oos_share"),
                t.g2_min_profitable_windows,
            ),
            _at_least("OOS/IS efficiency", summary.get("oos_is_efficiency"), t.g2_min_efficiency),
            _positive(
                "net profit at 2x spread and slippage", summary.get("oos_net_profit_2x_costs")
            ),
        ),
    )


def gate_holdout(metrics: Mapping[str, Any] | None, thresholds: GateThresholds) -> GateResult:
    """G-3 on the one holdout run of the candidate (FR-44)."""
    if metrics is None:
        return GateResult(Gate.G3, (Check("holdout run", "not run", "run once", False),))
    t = thresholds
    return GateResult(
        Gate.G3,
        (
            _at_least("profit factor", metrics.get("profit_factor"), t.g3_min_profit_factor),
            _positive("expectancy (R)", metrics.get("expectancy_r")),
            _at_most("max drawdown %", metrics.get("max_drawdown_pct"), t.g3_max_drawdown_pct),
        ),
    )


def gate_parity(
    *, entry_match: float, exit_match: float, pnl_diff: float, thresholds: GateThresholds
) -> GateResult:
    """G-4 on the comparison of the Strategy Tester run with the Python backtest."""
    t = thresholds
    return GateResult(
        Gate.G4,
        (
            _at_least("entries matched", entry_match, t.g4_min_match),
            _at_least("exits matched", exit_match, t.g4_min_match),
            _at_most("PnL difference", pnl_diff, t.g4_max_pnl_diff),
        ),
    )


@dataclass(frozen=True, slots=True)
class DemoEvidence:
    """What the shadow tracking (M8) knows about a version's EA on the demo account."""

    since: str | None  # ISO time of the EA's first journal line, None without a journal
    weeks: float  # demo weeks since then
    ea_trades: int  # EA fills in the tracked period
    paper_trades: int
    expectancy_r: float
    win_rate: float
    max_drawdown_pct: float
    expectancy_band_low: float | None  # None: no OOS expectation to compare with
    win_rate_band_low: float | None
    drawdown_limit_pct: float | None  # Monte Carlo drawdown at the configured percentile
    unreconciled: int  # paper-only + EA-only signals + exits in another bar or for another reason
    critical_events: int  # EA "halted" (RK-03) or "close_failed" journal events


def gate_demo_forward(evidence: DemoEvidence, thresholds: GateThresholds) -> GateResult:
    """G-5: long enough on demo, inside the OOS expectation, no RK breach, 100% reconciled.

    "Inside the band" follows FR-52: a metric fails only below its band's low end (better than
    expected is not a failure). The person still signs off at G-6 (Approved, UI only).
    """
    t, e = thresholds, evidence
    return GateResult(
        Gate.G5,
        (
            _at_least("demo weeks", e.weeks, t.g5_min_weeks),
            _at_least("EA trades", e.ea_trades, t.g5_min_trades),
            _versus("expectancy (R) vs OOS band", e.expectancy_r, e.expectancy_band_low, low=True),
            _versus("win rate vs OOS band", e.win_rate, e.win_rate_band_low, low=True),
            _versus("max drawdown % vs Monte Carlo", e.max_drawdown_pct, e.drawdown_limit_pct),
            _at_most("critical EA events (RK breach)", e.critical_events, 0),
            _at_most("unreconciled signals and exits", e.unreconciled, 0),
        ),
        {"since": e.since, "paper_trades": e.paper_trades},
    )


def _versus(name: str, value: float, limit: float | None, *, low: bool = False) -> Check:
    """A check against the OOS expectation; without an expectation it fails."""
    if limit is None:
        return Check(name, value, "an OOS expectation", False)
    return _at_least(name, value, limit) if low else _at_most(name, value, limit)
