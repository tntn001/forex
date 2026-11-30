# FX Lab project rules

Requirements: `docs/01_Technical_Requirements_MVP.md` (source of truth; milestones in section 13).

## Commands (run in `app/`)
- `uv sync` install; `uv run fxlab info`; `uv run fxlab-ui`
- Market data (M1): `uv run fxlab mt5 status`, `uv run fxlab data update|status|spread|snapshot`
- Checks, all must pass before a commit: `./check.ps1` from the repo root (format, lint, mypy, import rules, tests).
- New migration: `uv run alembic revision -m "..."` (files in `src/fxlab/infra/storage/migrations/versions`)

## Rules
- Python 3.12 only (the machine also has 2.7; never use bare `python` in bash).
- Core packages must not import `fxlab.infra`, `fxlab.ui`, `fxlab.cli`, PySide6 or MetaTrader5
  (enforced by import-linter). Only `fxlab.infra.mt5` imports MetaTrader5. Wiring happens in `fxlab.bootstrap`.
- All internal timestamps are UTC. MT5 bar/tick times are server wall clock (New York + 7 h);
  convert only through `fxlab.domain.server_time`.
- MT5 H1 history is capped at ~100,000 bars (from 2010-10); stored bars are never deleted, so
  the local history keeps growing past that cap.
- Never place orders, change MT5 terminal settings or enable Algo Trading. MT5 access is read-only.
- Code stays local: no remote, no push (owner decision 2026-11-30).
