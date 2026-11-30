# M8: shadow tracking, journal reconciliation, degradation alerts

Status: code complete on 2026-12-01. The M8 done criterion, one week of continuous running on demo without errors, has not started yet. It needs a version the owner runs on a demo chart (see "Open").

## What one tracking run does (`fxlab track run`)

1. Updates the H1 bars of the tracked symbols through the read-only MT5 gateway. If the update fails, the run carries on with the stored bars, records an alert and marks the run as failed.
2. Recomputes the paper trades of every tracked version (FR-50). It uses the backtest engine with the account's capital and limits. Only signals on bars that open after tracking started count, so there are no paper trades from the past. A position still open at the newest bar is shown as open.
3. Imports new lines of the EA journal `Common/Files/fxapp/journal/<strategy>_<semver>.csv`. The import is incremental by line number. A file shorter than what was already imported raises `journal_truncated` and imports nothing.
4. Reconciles the EA journal with the paper trades (FR-53):
   - An EA fill matches a paper entry when both are in the same hour bar and the same direction.
   - The comparison reports the entry price difference and slippage in points, against the order the EA sent. A positive number means the EA did worse.
   - It also reports exits that happened in a different bar or for a different reason.
   - A paper entry younger than 2 hours is not judged yet.
5. Compares the paper record with the version's walk-forward OOS trades (FR-51, FR-52):
   - Bootstrap bands, at 90% coverage, for expectancy (R) and win rate.
   - The Monte Carlo drawdown at the 95th percentile, over the same number of trades.
   - Seed 0.
   - The bands are judged from 10 paper trades; the drawdown check always applies.
   - The comparison runs on every run, not only weekly. An alert is raised once per condition, so this adds no noise.
6. Records alerts. Each alert has a key, so the same condition raises one alert, not one per run. Alerts only suggest an action (FR-54). Nothing changes a version, an EA or the terminal.

Each run is recorded in `tracking_runs`. `fxlab track watch` repeats the run 90 seconds after every H1 close until Ctrl+C.

## Which versions are tracked

- Versions in ParityPassed, DemoForward, Approved and Live are tracked automatically.
- Any other version that is not retired can be added with `fxlab track add ID --reason ...`. This writes the audit entry `tracking_added` and changes nothing else.

## Alerts

| Kind | Severity | Source |
|---|---|---|
| drawdown_beyond_mc | critical | Paper drawdown is beyond the Monte Carlo percentile |
| expectancy_below_band, win_rate_below_band | warning | Paper metric is below the OOS band |
| ea_halted, ea_close_failed | critical | EA journal |
| ea_drawdown_warning (RK-03a), ea_order_failed, ea_error | warning | EA journal |
| ea_daily_block | info | EA journal |
| signal_mismatch | warning | Reconciliation: a paper signal the EA did not trade, or an EA fill with no paper signal |
| journal_truncated, tracking_error | warning | Tracking itself |

## Commands

`fxlab track run [--no-update]`, `watch [--no-update]`, `add ID --reason`, `status`, `report ID`, `alerts [--all] [--ack ID]`.

## Checks

- `check.ps1` passes: 218 tests, coverage 95%. The new tests are in `tests/unit/test_tracking.py`. They cover the bands, alerts, reconciliation, and the service on real storage: forward-only paper trades, journal import, deduplication, truncation, a failed update, `watch` timing, and the CLI.
- Trial on a copy of the real data (the real DB was not touched): version #1 was added, and the run was ok. There are no paper trades yet because no bar has closed since tracking started.
- The test suite now isolates `APPDATA`, as well as `LOCALAPPDATA`, so a test can never write into the real MT5 `Common/Files` folder.

## Open

- The one-week demo run needs an EA on a demo chart. FR-81 only allows a demo export from ParityPassed. Version #1 is Validated (G-2 FAIL), so no version qualifies today. The owner chooses between:
  - A: an audited "plumbing test" demo export.
  - B: waiting for a strategy that passes G-2.
