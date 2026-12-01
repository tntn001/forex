# M9 desktop UI and M10 packaging

Status on 2026-12-01: M9 is code complete. The M10 parts that can be done without Windows are done (packaging configuration, build script, operations guide). The clean-machine install and the G-5 demo forward test are open (section "Open").

Owner decisions on 2026-12-01: the UI is in English (Q13, FR-98); releases use PyInstaller with an Inno Setup installer (Q12).

## M9: screens (section 5.11)

| FR | Screen | What it does |
|---|---|---|
| FR-90 | Dashboard | MT5 connection check (read-only, at start and on demand), running jobs, last tracking run, Live/Approved/Demo/Suspended versions with paper trades and paper PnL, open alerts |
| FR-91 | Data | Stored H1 range per configured symbol, update from MT5, spread sampling, snapshot creation, snapshots with their quality reports |
| FR-92 | Pair screening | Run on a chosen snapshot, ranking with component metrics, screening history |
| FR-93 | Research | New study (symbol, family, snapshot, grid or random search, walk-forward settings), progress and cancel, studies list, summary, windows, OOS equity chart, OOS trades, one-time holdout with a warning, version creation |
| FR-94 | Registry | Versions with their newest gate results, gate evaluation G-1 to G-5 (G-4 dialog: tester run or last export, period), acceptance of a failed G-4, promote, suspend, retire, rollback, export (mode, account, deploy), audit log |
| FR-95 | Tracking | Run now, watch after every H1 close, shadow-track a version, runs, report (paper against the OOS bands), EA reconciliation, paper trades, alerts and acknowledgement |
| FR-96 | Settings | Every settings section: symbols, costs, gate thresholds, tracking schedule, terminal paths, folders, logging. Saved to the settings file with an audit entry |
| FR-97 | all | Long tasks run on worker threads (`fxlab.ui.jobs`); the window stays responsive. Closing with a running task asks first |

FR-72 in the UI: "Promote to Approved" and "Promote to Live" (and "Reactivate") open a sign-off dialog. It shows the newest result and checks of every gate. OK stays disabled until a reason is typed and the confirmation text (for example `APPROVED #3`) matches. The audit entry of the step now also stores those gate results ("the metrics at sign-off").

Times are shown in the computer's time zone and stored in UTC (NFR-11).

## Changes behind the UI

- **G-5 is now evaluated.** Before, nothing could record a G-5 result, so no version could reach Approved. `fxlab.registry.gates.gate_demo_forward` judges the tracking data that `TrackingService.demo_evidence` collects. The checks are listed in the operations guide, section 6. Assumptions, open until the owner decides:
  - Q5 thresholds: 8 weeks, 30 EA trades. Both can be changed in Settings.
  - "Within the confidence band" fails only below the band, as the FR-52 alerts do.
  - "No RK breach" means no `halted` and no `close_failed` journal event.
  - The weeks count from the EA's first journal line.
- **Costs and gate thresholds come from the settings** (`[costs]`, `[gates]`; Q4: change them in Settings, with an audit entry, NFR-04). Before, they were fixed in code. The defaults are unchanged.
- The settings file lookup also finds `%LOCALAPPDATA%\FxLab\fxlab.toml`, the file the Settings screen writes when no other file was given.
- Read-only queries for the UI: `fxlab.services.catalog` (snapshots, quality reports, studies, screening history, study artifacts).
- `fxlab track add` from the UI records channel `ui` in the audit log.

## M10: packaging and operations

- `app/packaging/fxlab.spec`: one folder with `fxlab-ui.exe` (no console) and `fxlab.exe` (CLI). The Alembic migrations are shipped as data, because they are loaded as source at start-up.
- `app/packaging/fxlab.iss`: per-user installer (no admin rights), Start menu entries, optional desktop icon. Uninstalling keeps the data folder.
- `tools/build-release.ps1`: checks, PyInstaller, Inno Setup. It writes the git commit into the package (`build_info.json`), so the packaged app reports its code version (NFR-03).
- `docs/05_Operations_Guide.md`: install, settings, daily operation, the path to Live, troubleshooting, backup, release check. The installer copies it.
- `check.sh`: the checks of `check.ps1` for Linux (cloud work).

## Checks

- `./check.sh` on Linux passes: format, lint, mypy strict, import rules, 243 tests, coverage 95%.
- New tests:
  - `tests/unit/test_ui.py`: 15 pytest-qt tests, offscreen with the fake MT5 gateway. They cover every screen, the data/screening/research flows, cancel, the full lifecycle up to Live with the FR-72 dialog, export with deploy, rollback, the G-4 dialog, tracking with watch, alerts, settings with audit, and closing with a running job.
  - `tests/unit/test_m9_services.py`: settings TOML round trip, settings lookup, audit, the catalog, G-5, and the gate results stored at sign-off.
- Two test-only fixes let the suite run on Linux:
  - a stand-in `MetaTrader5` module when the real one is missing;
  - a Windows path comparison in `test_tester_runner.py`.
- PyInstaller build on Linux, as a check of the spec only. The packaged `fxlab info` created the database and migrated it to `0005`, and reported the build commit. The packaged UI started offscreen and stayed up.

## Open (needs the owner's Windows machine)

1. Build the installer on Windows: `.\tools\build-release.ps1` (needs Inno Setup 6). PyInstaller does not build Windows programs on Linux.
2. Release check on a clean Windows machine, in the operations guide, section 9. This is the M10 done criterion.
3. Look at the screens on Windows. Offscreen screenshots were checked on Linux only.
4. G-5 demo forward test of a first strategy. No strategy has passed G-2 yet: the trend family fails OOS on all 4 pairs. The M8 one-week demo run waits for the owner's A/B choice (`04_M8_Shadow_Tracking.md`).
5. Q5 (G-5 thresholds) is still open. The proposals are in use.
6. Not done, because they are not P0:
   - FR-74, comparing two versions (P1);
   - FR-60/FR-62, scheduled re-optimisation (P1);
   - the daily SQLite backup of section 7.3.
