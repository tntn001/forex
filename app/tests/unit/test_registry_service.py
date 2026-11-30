"""Registry service on real storage, and the ``fxlab version`` commands (M6)."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import TypedDict

import pandas as pd
import pytest
import sqlalchemy as sa
from sqlalchemy.exc import DatabaseError
from test_research_service import SEARCH, SHORT, ctx  # noqa: F401 - the shared fixture
from test_research_service import _service as research_service

from fakes import utc
from fxlab import bootstrap
from fxlab.backtest.parity import StrategyParityReport
from fxlab.cli.main import main
from fxlab.export.package import ExportError, Mode, checksum
from fxlab.infra.storage.market_repository import SqlMarketDataRepository
from fxlab.infra.storage.registry_repository import SqlRegistryRepository
from fxlab.infra.storage.research_repository import ParquetResearchArtifacts, SqlResearchRepository
from fxlab.registry.lifecycle import Channel, Gate, State, TransitionError
from fxlab.registry.versions import StrategyVersion
from fxlab.services.registry import (
    AuditEntry,
    NewVersion,
    RegistryError,
    RegistryService,
    StoredGate,
)
from fxlab.services.strategy_parity import StrategyParityResult

NOW = utc(2026, 12, 1)


class _Who(TypedDict):
    actor: str
    channel: Channel


CLI: _Who = {"actor": "tester", "channel": Channel.CLI}
UI: _Who = {"actor": "owner", "channel": Channel.UI}


def _parity(exit_match: int) -> StrategyParityResult:
    report = StrategyParityReport(
        symbol="EURUSD",
        python_trades=100,
        ea_trades=100,
        matched_entries=100,
        matched_exits=exit_match,
        python_pnl=50.0,
        ea_pnl=50.5,
        mismatches=pd.DataFrame(),
    )
    return StrategyParityResult(report)


def _registry(
    context: bootstrap.AppContext,
    parity: StrategyParityResult | None = None,
    calls: list[tuple[date, date, bool]] | None = None,
) -> RegistryService:
    def run(_v: StrategyVersion, start: date, end: date, launch: bool) -> StrategyParityResult:
        if calls is not None:
            calls.append((start, end, launch))
        assert parity is not None
        return parity

    return RegistryService(
        store=SqlRegistryRepository(context.engine),
        studies=SqlResearchRepository(context.engine),
        artifacts=ParquetResearchArtifacts(context.settings.paths.research_dir),
        snapshots=SqlMarketDataRepository(context.engine),
        code_version="test",
        parity=run,
        clock=lambda: NOW,
    )


def _pass(context: bootstrap.AppContext, version_id: int, *gates: Gate) -> None:
    """Record passing results directly: the test bars cannot pass G-2/G-3 for real."""
    repo = SqlRegistryRepository(context.engine)
    for gate in gates:
        result = StoredGate(gate, True, [], {}, {}, NOW, "test", None)
        repo.add_gate_result(
            version_id, result, AuditEntry(NOW, "test", Channel.CLI, "gate_evaluated", version_id)
        )


def test_version_runs_the_gates_and_the_lifecycle(ctx: bootstrap.AppContext) -> None:  # noqa: F811, PLR0915
    study = research_service(ctx).run_study("EURUSD", walk_forward=SHORT, search=SEARCH)
    calls: list[tuple[date, date, bool]] = []
    registry = _registry(ctx, parity=_parity(exit_match=90), calls=calls)
    v = registry.create_from_study(study.study_id, **CLI)
    assert (v.state, v.semver, v.strategy_id) == (State.DRAFT, "1.0.0", "trend_eurusd")
    with pytest.raises(RegistryError, match="already holds"):
        registry.create_from_study(study.study_id, **CLI)

    assert registry.evaluate(v.id, Gate.G1, **CLI).passed
    assert registry.promote(v.id, **CLI).state is State.VALIDATED
    with pytest.raises(TransitionError, match="G-2, G-3, G-4"):
        registry.promote(v.id, **CLI)

    g2 = registry.evaluate(v.id, Gate.G2, **CLI)
    assert len(g2.checks) == 8
    assert g2.details["mc_seed"] == 0
    g3 = registry.evaluate(v.id, Gate.G3, **CLI)
    assert not g3.passed  # the holdout was never run
    assert g3.checks[0].name == "holdout run"

    g4 = registry.evaluate(v.id, Gate.G4, **CLI)
    assert not g4.passed
    [(start, end, launch)] = calls
    assert launch
    study_row = SqlResearchRepository(ctx.engine).study(study.study_id)
    assert study_row is not None
    assert study_row.holdout_from is not None
    assert start < end <= study_row.holdout_from.date() + timedelta(days=1)  # never the holdout
    assert (end - start).days in (730, 731)
    with pytest.raises(RegistryError, match="cannot be overridden"):
        registry.accept_failed_gate(v.id, Gate.G2, reason="x", **CLI)
    registry.accept_failed_gate(v.id, Gate.G4, reason="L-1/L-2 accepted", **CLI)
    with pytest.raises(RegistryError, match="no failed"):
        registry.accept_failed_gate(v.id, Gate.G4, reason="again", **CLI)

    _pass(ctx, v.id, Gate.G2, Gate.G3)
    assert registry.promote(v.id, **CLI).state is State.PARITY_PASSED
    assert registry.promote(v.id, **CLI).state is State.DEMO_FORWARD
    with pytest.raises(TransitionError, match="G-5"):
        registry.promote(v.id, **UI, reason="ok")
    _pass(ctx, v.id, Gate.G5)
    with pytest.raises(TransitionError, match="FR-72"):
        registry.promote(v.id, **CLI, reason="ok")
    assert registry.promote(v.id, **UI, reason="demo looks good").state is State.APPROVED
    assert registry.promote(v.id, **UI, reason="go").state is State.LIVE

    # Q9: a second live version on the symbol suspends the first; rollback restores it
    repo = SqlRegistryRepository(ctx.engine)
    other = repo.create_version(
        NewVersion("trend", "EURUSD", "1.1.0", {"fast": 8.0}, "x" * 64, 1, 1, "t", "1.0.0", NOW),
        AuditEntry(NOW, "test", Channel.CLI, "version_created", None),
    )
    repo.set_states(
        [(other.id, State.DRAFT, State.APPROVED)],
        [AuditEntry(NOW, "t", Channel.UI, "state_changed", other.id, "t", {"to": "Approved"})],
    )
    registry.transition(other.id, State.LIVE, **UI, reason="better")
    assert registry.version(v.id).state is State.SUSPENDED
    assert registry.rollback(v.id, **UI, reason="new one misbehaves").state is State.LIVE
    assert registry.version(other.id).state is State.SUSPENDED

    actions = [e.action for e in registry.audit(v.id)]
    assert actions[0] == "version_created"
    assert actions.count("gate_accepted") == 1
    accepted = [r for r in registry.gate_results(v.id) if r.override_reason]
    assert accepted[0].gate is Gate.G4
    assert accepted[0].actor == "tester"


def test_audit_log_is_append_only(ctx: bootstrap.AppContext) -> None:  # noqa: F811
    study = research_service(ctx).run_study("EURUSD", walk_forward=SHORT, search=SEARCH)
    _registry(ctx).create_from_study(study.study_id, **CLI)
    with ctx.engine.begin() as conn, pytest.raises(DatabaseError, match="append-only"):
        conn.execute(sa.text("UPDATE audit_log SET actor = 'someone else'"))
    with ctx.engine.begin() as conn, pytest.raises(DatabaseError, match="append-only"):
        conn.execute(sa.text("DELETE FROM audit_log"))


def test_export_package(ctx: bootstrap.AppContext) -> None:  # noqa: F811
    study = research_service(ctx).run_study("EURUSD", walk_forward=SHORT, search=SEARCH)
    registry = _registry(ctx)
    v = registry.create_from_study(study.study_id, **CLI)
    out = ctx.settings.paths.export_dir
    with pytest.raises(ExportError, match="FR-81"):
        registry.export(v.id, mode=Mode.LIVE, account_login=1, out_dir=out, **CLI)
    deploy = out.parent / "common" / "fxapp" / "strategies"
    result = registry.export(
        v.id, mode=Mode.TESTER, account_login=None, out_dir=out, deploy_dir=deploy, **CLI
    )
    stem = "trend_eurusd_1.0.0"
    assert result.files == [f"{stem}.cfg", f"{stem}.set", "report.md", "manifest.json"]
    cfg = (result.folder / f"{stem}.cfg").read_text(encoding="ascii")
    lines = cfg.splitlines()
    assert lines[-1] == f"checksum_sha256={checksum(lines[:-1])}"
    assert "expires_utc=2027-03-01T00:00:00Z" in lines
    assert result.deployed_to is not None
    assert result.deployed_to.read_text(encoding="ascii") == cfg
    set_text = (result.folder / f"{stem}.set").read_bytes().decode("utf-16")
    assert f"InpConfig={stem}.cfg" in set_text
    assert "\r\n" in set_text
    manifest = json.loads((result.folder / "manifest.json").read_text(encoding="ascii"))
    assert manifest["version_id"] == v.id
    assert set(manifest["files"]) == {f"{stem}.cfg", f"{stem}.set", "report.md"}
    assert "G-" not in (result.folder / "report.md").read_text(encoding="ascii")
    assert registry.audit(v.id)[-1].action == "exported"


def test_version_commands(
    ctx: bootstrap.AppContext,  # noqa: F811
    config_file: object,
    capsys: pytest.CaptureFixture[str],
) -> None:
    study = research_service(ctx).run_study("EURUSD", walk_forward=SHORT, search=SEARCH)
    cfg = ["--config", str(config_file)]
    assert main([*cfg, "version", "create", "--study", str(study.study_id)]) == 0
    assert "trend_eurusd 1.0.0" in capsys.readouterr().out
    assert main([*cfg, "version", "gate", "1", "G1"]) == 0
    assert "G-1  PASS" in capsys.readouterr().out
    assert main([*cfg, "version", "promote", "1"]) == 0
    assert "now Validated" in capsys.readouterr().out
    assert main([*cfg, "version", "promote", "1"]) == 1
    assert "needs passed gates" in capsys.readouterr().err
    with pytest.raises(SystemExit):  # --reason is required
        main([*cfg, "version", "retire", "1"])
    capsys.readouterr()
    assert main([*cfg, "version", "list"]) == 0
    assert "Validated" in capsys.readouterr().out
    assert main([*cfg, "version", "show", "1"]) == 0
    assert "G-1" in capsys.readouterr().out
    assert main([*cfg, "version", "export", "1", "--mode", "live", "--account", "5"]) == 1
    assert "FR-81" in capsys.readouterr().err
    assert main([*cfg, "version", "retire", "1", "--reason", "test"]) == 0
    capsys.readouterr()
    assert main([*cfg, "version", "audit", "1"]) == 0
    out = capsys.readouterr().out
    assert "version_created" in out
    assert "reason=" not in out
    assert "test" in out
