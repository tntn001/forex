# M7: template EA test report

Date: 2026-11-30 (server and tester data: IC Markets demo, EURUSD H1, 2024-01-01 .. 2024-04-01, "1 minute OHLC").
Command: `uv run fxlab ea test` (MT5 closed first). Result: **22/22 scenarios PASS**.

## The EA

`ea/Experts/FxLab/FxTemplateEA.mq5` with the modules of section 6.1 in `ea/Include/FxLab/`:

| Module | File | What it does |
|---|---|---|
| ConfigLoader | `ConfigLoader.mqh` | Reads `fxapp\strategies\<InpConfig>`; checks SHA-256 checksum, schema 1, every key exactly once (unknown lines refused), symbol, H1, magic range, `ea_min_version`, rule values (SL mandatory), expiry, mode and account (RK-12). Any failure: Halted, no trading. |
| SignalEngine | `SignalEngine.mqh` | Trend family on closed bars, same definition as `fxlab.rules.trend` and the spike EA. |
| RiskGuard | `RiskGuard.mqh` | RK-01..RK-13 before every order, plus a margin check (`OrderCalcMargin`). |
| Execution | `Execution.mqh` | `CTrade` with deviation (RK-07), up to 3 attempts on transient refusals only; queued orders wait while the session is closed. |
| StateStore | `StateStore.mqh` | Peak equity, server day and its opening equity, RK-03 halt, last processed bar; written atomically on change. |
| Journal | `Common.mqh` | CSV `fxapp\journal\<config>.csv`: init, config, signals, rejections with reason, orders, fills, halts, errors. |

Limits are EA inputs (section 6.2), never part of the strategy file. In the Strategy Tester the EA uses
`fxapp\tester\` instead of `fxapp\`, so test files cannot reach an EA on a chart. A saved RK-03 halt is
cleared only by a person (input `InpClearHalt`). `fxlab version export` now writes the template EA's `.set`.

## Scenarios

| Scenario | Covers | Checked in the journal |
|---|---|---|
| baseline | RK-04, RK-05, RK-08, RK-11 | config accepted, FX Lab magic, orders sent, every order has an SL on the right side, ≤ 0.01 lot, never two open positions, no errors |
| config_missing, checksum_mismatch, schema_version, symbol_mismatch, unknown_rule, no_stop_loss | 6.1, FR-23 | halted with that reason, no order |
| expired | FR-82 | halted (expired), no order |
| live_in_tester, wrong_account | RK-12, FR-81 | halted (account_mode / account_login), no order |
| risk_per_trade (0.1%) | RK-01 | entries rejected `risk_too_high`, no order |
| daily_loss (0.1%) | RK-02 | daily block raised; no order later the same server day |
| max_drawdown (2%, warning 1%) | RK-03, RK-03a | warning before the halt, halt closes the position, no order after |
| max_lot (10,000 USD account) | RK-05 | every order 0.01 lot |
| max_spread (0 points) | RK-06 | entries rejected `spread_too_wide` |
| sl_too_close | RK-08 | entries rejected `sl_too_close`, no order |
| friday_block (24 h) | RK-09 | no order on a Friday, rejections logged |
| blackout, blackout_invalid | RK-10 | no order; a malformed file blocks all entries and is reported |
| kill_switch | RK-13 | entries rejected `kill_switch`, no order |
| state_halted, state_cleared | StateStore, RK-03 | a saved halt is restored and blocks trading; only the operator input clears it |

## Not covered by a tester run

- **RK-07 slippage bound:** the tester fills market orders at the requested price. The deviation is set on every order.
- **Restart without duplicate orders:** a tester run cannot restart the EA. The last processed bar is saved and an open position of the EA's magic blocks a new entry; this needs a manual check on demo (M8/M10).
- **Gap through the SL:** the tester fills such stops at the SL price (limitation L-1 of M4).
- **RK-04 account-wide limit:** one EA per tester run; the per-EA limit is covered by baseline.

## Differences from the Python backtest (for later parity work)

The template EA checks RK-02 and RK-03 on every tick and rejects entries above the RK-06 spread (default 20 points);
the Python engine checks at bar close and has no spread limit. G-4 still runs the spike EA, which mirrors the engine.
Default RK-06 = 20 points is a proposal: in the baseline it rejected 4 of 23 signals (rollover hours).
