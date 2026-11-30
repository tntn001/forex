"""Registry domain (M6): lifecycle rules, gates, Monte Carlo, version identity and export."""

from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime

import pytest

from fxlab.export.package import ExportError, Mode, check_mode, checksum, render_config
from fxlab.registry.gates import GateThresholds, gate_holdout, gate_static, gate_walk_forward
from fxlab.registry.lifecycle import Channel, Gate, State, TransitionError, check_transition
from fxlab.registry.versions import StrategyVersion, config_hash, magic_number, next_semver
from fxlab.research.montecarlo import drawdown_probability

PARAMS = {"fast": 13.0, "slow": 89.0, "adx_min": 20.0, "sl_atr": 1.5, "tp_atr": 3.0}
ALL = frozenset(Gate)


def _version(state: State = State.APPROVED) -> StrategyVersion:
    return StrategyVersion(
        id=1,
        family="trend",
        symbol="EURUSD",
        semver="1.0.0",
        params=PARAMS,
        config_hash=config_hash("trend", "EURUSD", PARAMS),
        snapshot_id=1,
        study_id=1,
        code_version="test",
        ea_min_version="1.0.0",
        state=state,
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )


# ---------------------------------------------------------------------- lifecycle


def test_forward_steps_need_their_gates() -> None:
    check_transition(
        State.DRAFT, State.VALIDATED, channel=Channel.CLI, reason=None, passed_gates=ALL
    )
    with pytest.raises(TransitionError, match="G-1"):
        check_transition(
            State.DRAFT, State.VALIDATED, channel=Channel.CLI, reason=None, passed_gates=frozenset()
        )
    with pytest.raises(TransitionError, match="G-2, G-4"):
        check_transition(
            State.VALIDATED,
            State.PARITY_PASSED,
            channel=Channel.CLI,
            reason=None,
            passed_gates=frozenset({Gate.G1, Gate.G3}),
        )
    with pytest.raises(TransitionError, match="not a valid"):
        check_transition(State.DRAFT, State.LIVE, channel=Channel.UI, reason="x", passed_gates=ALL)


def test_human_only_steps_need_the_ui_and_a_reason() -> None:
    with pytest.raises(TransitionError, match="FR-72"):
        check_transition(
            State.DEMO_FORWARD, State.APPROVED, channel=Channel.CLI, reason="ok", passed_gates=ALL
        )
    with pytest.raises(TransitionError, match="needs a reason"):
        check_transition(
            State.DEMO_FORWARD, State.APPROVED, channel=Channel.UI, reason=" ", passed_gates=ALL
        )
    check_transition(
        State.SUSPENDED, State.LIVE, channel=Channel.UI, reason="resume", passed_gates=ALL
    )


def test_retire_needs_a_reason_and_is_terminal() -> None:
    with pytest.raises(TransitionError, match="needs a reason"):
        check_transition(
            State.DRAFT, State.RETIRED, channel=Channel.CLI, reason=None, passed_gates=ALL
        )
    check_transition(State.DRAFT, State.RETIRED, channel=Channel.CLI, reason="x", passed_gates=ALL)
    for source in (State.LIVE, State.RETIRED):
        with pytest.raises(TransitionError, match="not a valid"):
            check_transition(
                source, State.RETIRED, channel=Channel.UI, reason="x", passed_gates=ALL
            )


# ---------------------------------------------------------------------- gates


def test_static_gate() -> None:
    assert gate_static("trend", PARAMS).passed
    out_of_domain = gate_static("trend", PARAMS | {"fast": 300.0})
    assert not out_of_domain.passed
    assert not gate_static("trend", PARAMS | {"fast": 89.0}).passed  # fast < slow rule
    assert not gate_static("trend", {k: v for k, v in PARAMS.items() if k != "slow"}).passed
    assert not gate_static("trend", PARAMS | {"martingale": 2.0}).passed
    assert not gate_static("grid", PARAMS).passed


def test_walk_forward_gate() -> None:
    oos = {"profit_factor": 1.4, "expectancy_r": 0.2, "max_drawdown_pct": 12.0, "trades": 150}
    summary = {
        "profitable_oos_share": 0.7,
        "oos_is_efficiency": 0.6,
        "oos_net_profit_2x_costs": 10.0,
    }
    t = GateThresholds()
    result = gate_walk_forward(oos_metrics=oos, summary=summary, mc_probability=0.1, thresholds=t)
    assert result.passed
    assert len(result.checks) == 8
    # a study made before the doubled-cost run was added cannot pass
    older = {k: v for k, v in summary.items() if k != "oos_net_profit_2x_costs"}
    assert not gate_walk_forward(
        oos_metrics=oos, summary=older, mc_probability=0.1, thresholds=t
    ).passed
    assert not gate_walk_forward(
        oos_metrics=oos, summary=summary, mc_probability=math.nan, thresholds=t
    ).passed


def test_holdout_gate_needs_the_one_run() -> None:
    t = GateThresholds()
    assert not gate_holdout(None, t).passed
    good = {"profit_factor": 1.2, "expectancy_r": 0.1, "max_drawdown_pct": 20.0}
    assert gate_holdout(good, t).passed
    assert not gate_holdout(good | {"max_drawdown_pct": 26.0}, t).passed


# ---------------------------------------------------------------------- Monte Carlo


def test_drawdown_probability() -> None:
    assert drawdown_probability([1.0, 2.0], initial_capital=100, limit=0.3) == 0.0
    assert drawdown_probability([-40.0], initial_capital=100, limit=0.3) == 1.0
    mixed = [5.0, -4.0, 3.0, -6.0]
    first = drawdown_probability(mixed, initial_capital=100, limit=0.3, seed=7)
    assert first == drawdown_probability(mixed, initial_capital=100, limit=0.3, seed=7)
    assert 0.0 < first < 1.0
    assert math.isnan(drawdown_probability([], initial_capital=100, limit=0.3))


# ---------------------------------------------------------------------- identity


def test_version_identity() -> None:
    reordered = dict(reversed(list(PARAMS.items()))) | {"fast": 13}
    assert config_hash("trend", "EURUSD", PARAMS) == config_hash("trend", "EURUSD", reordered)
    assert config_hash("trend", "EURUSD", PARAMS) != config_hash("trend", "USDJPY", PARAMS)
    assert next_semver([]) == "1.0.0"
    assert next_semver(["1.0.0", "1.9.0", "1.10.0"]) == "1.11.0"
    magic = magic_number("trend", "EURUSD")
    assert magic == magic_number("trend", "EURUSD")
    assert 230_000_000 <= magic < 231_000_000
    assert magic != magic_number("trend", "USDJPY")


# ---------------------------------------------------------------------- export


def test_config_checksum_covers_every_line() -> None:
    text = render_config(
        _version(), mode=Mode.LIVE, account_login=123, expires_utc=datetime(2027, 3, 1, tzinfo=UTC)
    )
    assert text.isascii()
    lines = text.splitlines()
    assert lines[0] == "schema_version=1"
    assert "account_login=123" in lines
    assert "expires_utc=2027-03-01T00:00:00Z" in lines
    assert "rule.entry.fast=13" in lines
    assert "rule.sl.mult=1.5" in lines
    assert "rule.filter.adx_period=14" in lines
    key, digest = lines[-1].split("=")
    assert key == "checksum_sha256"
    body = text[: text.index("checksum_sha256=")]
    assert digest == hashlib.sha256(body.encode("ascii")).hexdigest() == checksum(lines[:-1])


def test_export_modes() -> None:
    check_mode(_version(State.DRAFT), Mode.TESTER, None)
    with pytest.raises(ExportError, match="FR-81"):
        check_mode(_version(State.PARITY_PASSED), Mode.LIVE, 123)
    with pytest.raises(ExportError, match="account number"):
        check_mode(_version(State.APPROVED), Mode.DEMO, None)
    with pytest.raises(ExportError):
        check_mode(_version(State.RETIRED), Mode.TESTER, None)
