"""Service and settings changes behind the desktop UI (M9): settings file, catalog, G-5."""

from __future__ import annotations

import tomllib
from dataclasses import fields, replace
from datetime import date
from pathlib import Path

import pytest
from test_registry_service import UI, _pass, _registry
from test_research_service import SEARCH, SHORT, ctx  # noqa: F401 - the shared fixture
from test_research_service import _service as research_service

from fxlab import bootstrap
from fxlab.config import (
    DEFAULT_CONFIG_NAME,
    GateSettings,
    Settings,
    changed_values,
    load_settings,
    save_settings,
    settings_toml,
)
from fxlab.infra.storage.registry_repository import SqlRegistryRepository
from fxlab.registry.gates import DemoEvidence, GateThresholds, gate_demo_forward
from fxlab.registry.lifecycle import Channel, Gate, State, is_human_only, needs_reason
from fxlab.registry.versions import StrategyVersion
from fxlab.services.registry import RegistryError
from fxlab.services.settings import SettingsError, SettingsService

# ---------------------------------------------------------------- settings file


def test_gate_settings_mirror_the_thresholds() -> None:
    assert {f.name for f in fields(GateThresholds)} == set(GateSettings.model_fields)
    assert GateSettings().to_thresholds() == GateThresholds()


def test_settings_round_trip_through_toml(tmp_path: Path) -> None:
    settings = Settings.model_validate(
        {
            "paths": {"data_dir": str(tmp_path / "d it's")},
            "mt5": {"terminal_path": 'C:\\Program Files\\MT5 "x"\\terminal64.exe'},
            "data": {"symbols": ["EURUSD", "GBPUSD"], "history_start": date(2010, 1, 1)},
            "costs": {"commission_per_lot_side": 3.0},
            "gates": {"g2_min_trades": 80, "g5_min_weeks": 6.5},
            "screening": {"weights": {"cost_ratio": 2.0, "hurst": 0.5}},
            "tracking": {"watch_on_start": True},
        }
    )
    text = settings_toml(settings)
    tomllib.loads(text)  # valid TOML
    saved = save_settings(settings, tmp_path / "cfg" / "fxlab.toml")
    assert saved.source_file == (tmp_path / "cfg" / "fxlab.toml").resolve()
    assert saved.model_dump() == settings.model_dump()
    assert "terminal_path" not in settings_toml(Settings())  # None is left out
    assert load_settings(saved.source_file) == saved


def test_settings_file_in_the_data_folder_is_found(tmp_path: Path) -> None:
    assert load_settings().source_file is None
    default = tmp_path / "localappdata" / "FxLab" / DEFAULT_CONFIG_NAME
    save_settings(Settings.model_validate({"costs": {"commission_per_lot_side": 2.5}}), default)
    loaded = load_settings()
    assert loaded.source_file == default.resolve()
    assert loaded.costs.commission_per_lot_side == 2.5


def test_changed_values() -> None:
    old = Settings()
    new = old.model_copy(
        update={"costs": old.costs.model_copy(update={"commission_per_lot_side": 3})}
    )
    assert changed_values(old, new) == {"costs.commission_per_lot_side": [3.5, 3]}
    assert changed_values(old, old) == {}


def test_settings_service_audits_the_change(ctx: bootstrap.AppContext, tmp_path: Path) -> None:  # noqa: F811
    service = bootstrap.settings_service(ctx)
    assert isinstance(service, SettingsService)
    current = ctx.settings
    with pytest.raises(SettingsError, match="nothing changed"):
        service.save(current, current, tmp_path / "s.toml", actor="owner", channel=Channel.UI)
    gates = current.gates.model_copy(update={"g2_min_profit_factor": 1.3})
    new = current.model_copy(update={"gates": gates})
    saved = service.save(current, new, tmp_path / "s.toml", actor="owner", channel=Channel.UI)
    assert saved.gates.g2_min_profit_factor == 1.3
    [entry] = SqlRegistryRepository(ctx.engine).audit(None)
    assert (entry.action, entry.actor, entry.channel) == ("settings_changed", "owner", Channel.UI)
    assert entry.details["changes"] == {"gates.g2_min_profit_factor": [1.2, 1.3]}
    with pytest.raises(SettingsError, match="cannot write"):
        service.save(current, new, tmp_path / "s.toml" / "x", actor="o", channel=Channel.UI)


def test_bootstrap_uses_the_configured_costs_and_thresholds(ctx: bootstrap.AppContext) -> None:  # noqa: F811
    settings = ctx.settings.model_copy(
        update={
            "costs": ctx.settings.costs.model_copy(update={"commission_per_lot_side": 0.0}),
            "gates": ctx.settings.gates.model_copy(update={"g2_min_trades": 1}),
        }
    )
    custom = replace(ctx, settings=settings)
    assert bootstrap.registry_service(custom)._thresholds.g2_min_trades == 1
    assert bootstrap.research_service(custom)._commission == 0.0
    assert bootstrap.tracking_service(custom)._commission == 0.0
    assert bootstrap.screening_service(custom)._commission == 0.0


# ---------------------------------------------------------------- catalog


def test_catalog_lists_what_is_stored(ctx: bootstrap.AppContext) -> None:  # noqa: F811
    catalog = bootstrap.catalog_service(ctx)
    [snapshot] = catalog.snapshots()
    [report] = catalog.quality_reports(snapshot.id)
    assert report.symbol == "EURUSD"
    assert catalog.quality_reports(99) == []
    ranges = {r.symbol: r for r in catalog.stored_ranges()}
    assert ranges["EURUSD"].bars == snapshot.bars
    assert ranges["USDJPY"].bars == 0
    assert catalog.screenings() == []
    screening = bootstrap.screening_service(ctx).run()
    [record] = catalog.screenings()
    assert record.id == screening.screening_id
    assert [p.symbol for p in record.pairs] == ["EURUSD"]
    assert record.pairs[0].metrics["symbol"] == "EURUSD"
    study = research_service(ctx).run_study("EURUSD", walk_forward=SHORT, search=SEARCH)
    assert [s.id for s in catalog.studies()] == [study.study_id]
    assert not catalog.study_frame(study.study_id, "oos_equity").empty
    assert catalog.study_frame(study.study_id, "holdout_trades").empty


# ---------------------------------------------------------------- G-5 and FR-72


def _evidence(**changes: object) -> DemoEvidence:
    base = DemoEvidence(
        since="2027-01-01T00:00:00+00:00",
        weeks=9.0,
        ea_trades=31,
        paper_trades=31,
        expectancy_r=0.1,
        win_rate=0.4,
        max_drawdown_pct=12.0,
        expectancy_band_low=-0.2,
        win_rate_band_low=0.3,
        drawdown_limit_pct=25.0,
        unreconciled=0,
        critical_events=0,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def test_demo_forward_gate() -> None:
    t = GateThresholds()
    assert gate_demo_forward(_evidence(), t).passed
    for changes in (
        {"weeks": 7.9},
        {"ea_trades": 29},
        {"expectancy_r": -0.3},
        {"win_rate": 0.2},
        {"max_drawdown_pct": 26.0},
        {"critical_events": 1},
        {"unreconciled": 1},
        {"expectancy_band_low": None, "win_rate_band_low": None, "drawdown_limit_pct": None},
    ):
        result = gate_demo_forward(_evidence(**changes), t)
        assert not result.passed, changes
    missing = gate_demo_forward(_evidence(drawdown_limit_pct=None), t)
    assert [c.limit for c in missing.checks if not c.ok] == ["an OOS expectation"]
    assert gate_demo_forward(_evidence(weeks=7.0), replace(t, g5_min_weeks=6.0)).passed


def test_lifecycle_helpers() -> None:
    assert is_human_only(State.APPROVED)
    assert is_human_only(State.LIVE)
    assert not is_human_only(State.DEMO_FORWARD)
    assert needs_reason(State.RETIRED)
    assert not needs_reason(State.VALIDATED)


def test_g5_and_sign_off_audit(ctx: bootstrap.AppContext) -> None:  # noqa: F811
    study = research_service(ctx).run_study("EURUSD", walk_forward=SHORT, search=SEARCH)
    registry = _registry(ctx)
    v = registry.create_from_study(study.study_id, **UI)
    with pytest.raises(RegistryError, match="DemoForward"):
        registry.evaluate(v.id, Gate.G5, **UI)
    _pass(ctx, v.id, Gate.G1, Gate.G2, Gate.G3, Gate.G4)
    for _ in range(3):
        registry.promote(v.id, **UI)
    with pytest.raises(RegistryError, match="shadow tracking"):
        registry.evaluate(v.id, Gate.G5, **UI)

    seen: list[StrategyVersion] = []

    def demo(version: StrategyVersion) -> DemoEvidence:
        seen.append(version)
        return _evidence()

    registry._demo = demo
    assert registry.evaluate(v.id, Gate.G5, **UI).passed
    assert [s.id for s in seen] == [v.id]
    approved = registry.promote(v.id, **UI, reason="eight clean weeks")
    assert approved.state is State.APPROVED
    entry = SqlRegistryRepository(ctx.engine).audit(v.id)[-1]
    assert entry.details["to"] == "Approved"
    assert set(entry.details["gates"]) == {"G-1", "G-2", "G-3", "G-4", "G-5"}
    assert entry.details["gates"]["G-5"]["passed"] is True
    assert len(entry.details["gates"]["G-5"]["checks"]) == 7


def test_bootstrap_g5_reads_the_tracking(ctx: bootstrap.AppContext) -> None:  # noqa: F811
    study = research_service(ctx).run_study("EURUSD", walk_forward=SHORT, search=SEARCH)
    registry = bootstrap.registry_service(ctx)
    v = registry.create_from_study(study.study_id, **UI)
    _pass(ctx, v.id, Gate.G1, Gate.G2, Gate.G3, Gate.G4)
    for _ in range(3):
        registry.promote(v.id, **UI)
    result = registry.evaluate(v.id, Gate.G5, **UI)  # tracked, no EA journal yet
    assert not result.passed
    assert result.details["since"] is None
    [weeks] = [c for c in result.checks if c.name == "demo weeks"]
    assert weeks.value == 0.0


def test_tracking_add_records_the_channel(ctx: bootstrap.AppContext) -> None:  # noqa: F811
    study = research_service(ctx).run_study("EURUSD", walk_forward=SHORT, search=SEARCH)
    v = _registry(ctx).create_from_study(study.study_id, **UI)
    bootstrap.tracking_service(ctx).add(v.id, actor="owner", reason="shadow", channel=Channel.UI)
    entry = SqlRegistryRepository(ctx.engine).audit(v.id)[-1]
    assert (entry.action, entry.channel) == ("tracking_added", Channel.UI)
