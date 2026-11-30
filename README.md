# FX Lab

Research, validation and export of rules-based Forex strategies (H1, MT5, IC Markets) to a
template Expert Advisor. Requirements: [docs/01_Technical_Requirements_MVP.md](docs/01_Technical_Requirements_MVP.md).

| Folder | Content |
|---|---|
| `app/` | Python 3.12 desktop app and CLI (`fxlab`), managed with `uv` |
| `config/` | Example settings file (`fxlab.example.toml`) |
| `docs/` | Requirements and design documents |
| `.github/workflows/` | CI: format, lint, type check, import rules, tests (Windows) |

`ea/` (MQL5 template EA) and `tools/` are added by the milestones that need them (M2, M4).

## Quick start

```powershell
cd app
uv sync
uv run fxlab info
uv run fxlab-ui
```

Optional git hooks: `uv run --directory app pre-commit install`.

## Safety

The app never sends orders in the MVP; only the EA trades, and only after human approval
(gates G-1 to G-6 in the requirements). Never store MT5 passwords in settings or logs.
