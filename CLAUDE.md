# FX Lab project rules

Requirements: `docs/01_Technical_Requirements_MVP.md` (source of truth; milestones in section 13).

## Commands (run in `app/`)
- `uv sync` install; `uv run fxlab info`; `uv run fxlab-ui`
- Checks, all must pass before a commit: `uv run ruff format --check`, `uv run ruff check`,
  `uv run mypy`, `uv run lint-imports`, `uv run pytest --cov`
- New migration: `uv run alembic revision -m "..."` (files in `src/fxlab/infra/storage/migrations/versions`)

## Rules
- Python 3.12 only (the machine also has 2.7; never use bare `python` in bash).
- Core packages must not import `fxlab.infra`, `fxlab.ui`, `fxlab.cli`, PySide6 or MetaTrader5
  (enforced by import-linter). Only `fxlab.infra.mt5` imports MetaTrader5. Wiring happens in `fxlab.bootstrap`.
- All internal timestamps are UTC.
- Never place orders, change MT5 terminal settings or enable Algo Trading. MT5 access is read-only.
- No push to a remote without the owner's OK.
