# FX Lab project rules

Requirements: `docs/01_Technical_Requirements_MVP.md` (source of truth; milestones in section 13).

## Commands (run in `app/`)
- `uv sync` install; `uv run fxlab info`; `uv run fxlab-ui`
- Market data (M1): `uv run fxlab mt5 status`, `uv run fxlab data update|status|spread|snapshot`
- Indicator parity (M2): `.\tools\install-mql5-tools.ps1` (repo root) (copies + compiles MQL5 scripts), the owner runs
  Scripts/FxLab/FxLabExportIndicators in MT5, then `uv run fxlab parity indicators`
- Checks, all must pass before a commit: `./check.ps1` from the repo root (format, lint, mypy, import rules, tests).
- Strategy parity (M4, G-4): `.\tools\install-mql5-tools.ps1` also compiles ea/Experts/FxLab; the owner
  closes MT5, then `uv run fxlab parity strategy -s EURUSD --from YYYY-MM-DD --to YYYY-MM-DD`
  (launches the Strategy Tester, which shuts MT5 down when done; `--no-run` reuses the last export).
  FxLabSpikeEA must refuse to start outside the Strategy Tester.
- Research (M5): `uv run fxlab screen` (pair ranking), `uv run fxlab research run -s EURUSD`
  (full grid walk-forward on the newest snapshot; `--random N` for a sample), `research show ID`,
  `research holdout ID --confirm` (runs ONCE per candidate, FR-44; never run it just to test).
- Registry (M6): `uv run fxlab version create --study ID`, `version list|show|audit`,
  `version gate ID G1|G2|G3|G4` (G4 launches the tester like `parity strategy`; `--no-run`,
  `--from/--to`), `version accept ID G4 --reason ...`, `version promote|suspend|retire`,
  `version export ID --mode tester|demo|live [--account N] [--deploy]`. Approved and Live are
  UI-only (FR-72); the audit log is append-only (SQLite triggers).
- Template EA (M7): `ea/Experts/FxLab/FxTemplateEA.mq5` + `ea/Include/FxLab/*.mqh` (installed by
  `.\tools\install-mql5-tools.ps1`). `uv run fxlab ea test` (MT5 closed) runs the 22 tester
  scenarios (config errors, every RK limit); `fxlab ea list`. In the tester the EA uses
  Common/Files/fxapp/tester, never fxapp. Report: docs/03_M7_EA_Test_Report.md.
- Tracking (M8): `uv run fxlab track run [--no-update]` (one pass: data update, paper trades,
  EA journal import from Common/Files/fxapp/journal, reconciliation, alerts), `track watch`
  (after every H1 close), `track add ID --reason`, `status`, `report ID`, `alerts [--ack ID]`.
  Alerts only suggest (FR-54). Report: docs/04_M8_Shadow_Tracking.md. Tests isolate APPDATA:
  never let a test touch the real MT5 Common/Files.
- Backtest golden (M3): `tests/golden/expected/*.json` changes only after review; accept with
  `$env:FXLAB_UPDATE_GOLDEN = "1"; uv run pytest tests/golden`.
- Desktop UI (M9): `uv run fxlab-ui`; screens in `src/fxlab/ui/pages`, long tasks through
  `fxlab.ui.jobs` (never on the UI thread). Approved/Live/rollback only via the Registry sign-off
  dialog (reason + typed confirmation; the audit keeps the gate results). UI tests use pytest-qt
  offscreen with the fake gateway and patch `fxlab.ui.widgets.ask_*/show_*`. Report:
  docs/06_M9_M10_Report.md. UI language: English (Q13).
- G-5: `version gate ID G5` judges `TrackingService.demo_evidence` (DemoForward only). Costs and
  gate thresholds come from settings `[costs]`/`[gates]`; the Settings screen audits each change.
- Release (M10, Windows): `.\tools\build-release.ps1` (PyInstaller `app/packaging/fxlab.spec` +
  Inno Setup `fxlab.iss`, output `release/`). Operations guide: docs/05_Operations_Guide.md.
- Linux/cloud: `./check.sh` (needs `libegl1` for Qt; sets `UV_PYTHON=python3.12` because
  `.python-version` pins the Windows patch release). MT5 is absent there: tests stub it.
- New migration: `uv run alembic revision -m "..."` (files in `src/fxlab/infra/storage/migrations/versions`)

## Rules
- Indicators must match MT5's reference code in MQL5/Indicators/Examples (FR-25); the export
  script columns and `fxlab.indicators.parity.EXPORT_COLUMNS` must stay identical.
- Python 3.12 only (the machine also has 2.7; never use bare `python` in bash).
- Core packages must not import `fxlab.infra`, `fxlab.ui`, `fxlab.cli`, PySide6 or MetaTrader5
  (enforced by import-linter). Only `fxlab.infra.mt5` imports MetaTrader5. Wiring happens in `fxlab.bootstrap`.
- All internal timestamps are UTC. MT5 bar/tick times are server wall clock (New York + 7 h);
  convert only through `fxlab.domain.server_time`.
- MT5 H1 history is capped at ~100,000 bars (from 2010-10); stored bars are never deleted, so
  the local history keeps growing past that cap.
- Never place orders, change MT5 terminal settings or enable Algo Trading. MT5 access is read-only.
- Remote: origin = github.com/tntn001/forex (owner pushed everything 2026-12-01). Push only
  when the owner asks.
