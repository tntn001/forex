# FX Lab operations guide

For the person who runs FX Lab on the Windows PC or VPS. Requirements: `01_Technical_Requirements_MVP.md`.

## 1. Safety rules

- The app never sends orders and never changes MT5 settings. Only the template EA trades.
- Approved and Live are set only in the desktop app (Registry screen), by a person, with a reason (FR-72). The CLI refuses them.
- Attaching the EA to a live chart is always a manual step (FR-83).
- Never put an MT5 login or password in the settings file or anywhere in FX Lab (NFR-06).
- Alerts only suggest an action (FR-54). Nothing is suspended or changed automatically.

## 2. Install

Needs Windows 10/11 64-bit. No Python is needed.

1. Run `FxLab-<version>-Setup.exe`. By default it installs for the current user and needs no administrator rights.
2. Start menu entries:
   - **FX Lab**: the desktop app (`fxlab-ui.exe`).
   - **FX Lab command line**: a console in the program folder, for `fxlab.exe` (the same commands as `uv run fxlab`).
3. On first start the app creates its data folder `%LOCALAPPDATA%\FxLab` (database, bars, studies, exports, logs) and brings the database schema up to date.

Uninstalling removes the program only. The data folder stays. Delete it by hand only if you want to lose all data.

Upgrading: install the new version over the old one. The database is migrated on the first start. Back up `%LOCALAPPDATA%\FxLab` before upgrading (section 8).

## 3. Settings

Open the **Settings** screen. Saving writes `%LOCALAPPDATA%\FxLab\fxlab.toml`, unless the app was started with another file (`--config` or the `FXLAB_CONFIG` variable). Every save goes to the audit log, with the old and new values (NFR-04).

| Section | What to set |
|---|---|
| data | Symbols, history start, spread sample days |
| costs | Commission per lot and side (Q16: 3.5 USD until the first statement confirms it) |
| gates | G-2 to G-5 thresholds (Q4, Q5 proposals: 8 weeks and 30 trades for G-5) |
| tracking | `watch on start`: start shadow tracking when the app opens; `update bars` |
| mt5 | `terminal path` if several terminals are installed; `common files dir` (MT5 `Common\Files`) |
| paths | Data folder. A change applies at the next start |

## 4. MT5 terminal

- Keep the IC Markets terminal running and logged in for data updates and the Dashboard check. Access is read-only.
- Close MT5 before a Strategy Tester run (G-4 and `fxlab ea test`). The tester shuts the terminal down when it is done.
- After installing a new FX Lab version, run `.\tools\install-mql5-tools.ps1` from the repository to copy and compile the EA and scripts. The installer does not contain MQL5 files.

## 5. Daily operation

| Task | Screen | CLI |
|---|---|---|
| Check MT5 connection | Dashboard | `fxlab mt5 status` |
| Download new bars | Data, "Update bars from MT5" | `fxlab data update` |
| Spread profile | Data, "Sample spreads" | `fxlab data spread` |
| Freeze a snapshot | Data, "Create snapshot" | `fxlab data snapshot` |
| Rank pairs | Pair screening | `fxlab screen` |
| Walk-forward study | Research | `fxlab research run -s EURUSD` |
| Holdout (once per candidate) | Research, "Run holdout (once)" | `fxlab research holdout ID --confirm` |
| New version | Research, "Create version from candidate" | `fxlab version create --study ID` |
| Gates G-1 to G-5 | Registry, "Evaluate gate" | `fxlab version gate ID G1..G4` |
| Promote, suspend, retire | Registry | `fxlab version promote / suspend / retire` |
| Approve, go live, roll back | Registry only (FR-72, FR-73) | refused |
| Export a package | Registry, "Export" | `fxlab version export ID --mode ...` |
| Shadow tracking | Tracking, "Run now" or "Start watch" | `fxlab track run` / `track watch` |
| Alerts | Tracking, "Acknowledge selected" | `fxlab track alerts [--ack ID]` |

Long tasks run in the background. The status bar and the Dashboard list them. Closing the window while a task runs asks first. A study is then marked cancelled. A Strategy Tester run keeps the terminal busy until it ends.

Times on screen are in the computer's time zone. Everything stored is UTC (NFR-11).

## 6. From candidate to live (section 9)

1. **Draft → Validated**: G-1 (static check).
2. **Validated → ParityPassed**: G-2 (walk-forward OOS), G-3 (holdout, run once), G-4 (MT5 parity). A failed G-4 can be accepted with a reason ("Accept failed G-4"), for the documented tester limitations.
3. **ParityPassed → DemoForward**. Export a `demo` package for the demo account and attach the EA to a demo chart by hand. The version is tracked automatically.
4. **G-5 (demo forward)**, evaluated from the tracking data:
   - at least 8 weeks since the EA's first journal line, and at least 30 EA trades;
   - paper expectancy and win rate not below the OOS band, and drawdown within the Monte Carlo limit;
   - no critical EA event: `halted` (RK-03) or `close_failed`;
   - 100% reconciled: no paper-only signal, no EA-only fill, no exit in another bar or for another reason.
5. **DemoForward → Approved (G-6)**: Registry, "Promote to Approved". Review the gate results in the dialog, type the reason and the confirmation text. The audit log keeps the gate results you saw.
6. **Approved → Live**: the same dialog. Then export a `live` package for the account (FR-81) and attach the EA to the live chart by hand.
7. **Suspend** a live version with a reason. **Reactivate (rollback)** brings a suspended, earlier approved version back to Live in one step. Only one version per symbol is live (Q9); another live one is suspended.

## 7. Logs and troubleshooting

- Logs: `%LOCALAPPDATA%\FxLab\logs\fxlab.log` (JSON lines, rotated).
- "Not connected" on the Dashboard: MT5 is closed, logged out, or a different terminal was picked. Set `mt5.terminal path`.
- A failed tracking run raises a `tracking_error` alert. The next run continues with stored bars.
- `journal_truncated` alert: the EA journal file was replaced. Nothing was imported from it. Keep EA journals.
- The holdout of a candidate can never be run twice (FR-44). This is by design.

## 8. Backup

Close the app and copy `%LOCALAPPDATA%\FxLab`. The database `fxlab.db` uses WAL mode: copy `fxlab.db`, `fxlab.db-wal` and `fxlab.db-shm` together, or close the app first. Parquet files never change once written; only new files need backing up. The automatic daily backup of section 7.3 is not implemented yet.

## 9. Building a release (developer)

On a Windows machine with the repository, uv, git and Inno Setup 6:

```powershell
.\tools\build-release.ps1          # runs check.ps1 first; -SkipChecks to skip
```

Output: `release\FxLab-<version>-Setup.exe`. The build writes the git commit into the package, so the app reports it as its code version (NFR-03). A build from uncommitted changes is marked `.dirty`.

Release check on a clean Windows machine (M10 done criterion):

1. Install. Start **FX Lab**. The window opens; the Dashboard shows the MT5 state.
2. **FX Lab command line**: `fxlab.exe info` shows the version with its commit and schema revision `0005` or newer.
3. With MT5 running: Dashboard "Check connection", then Data "Update bars from MT5".
4. Uninstall. The program folder is gone; `%LOCALAPPDATA%\FxLab` is still there.
