# FX Lab

Research, validation and export of rules-based Forex strategies (H1, MT5, IC Markets) to a
template Expert Advisor. Requirements: [docs/01_Technical_Requirements_MVP.md](docs/01_Technical_Requirements_MVP.md).

| Folder | Content |
|---|---|
| `app/` | Python 3.12 desktop app and CLI (`fxlab`), managed with `uv` |
| `config/` | Example settings file (`fxlab.example.toml`) |
| `docs/` | Requirements and design documents |
| `check.ps1` | Runs all checks (format, lint, type check, import rules, tests). Code is kept local, no CI server |
| `tools/` | MQL5 helper scripts (`tools/mql5`) and `install-mql5-tools.ps1`, which copies and compiles them into the MT5 data folder |

`ea/` (MQL5 template EA) is added in M4.

## Quick start

```powershell
cd app
uv sync
uv run fxlab info
uv run fxlab-ui
```

Before each commit run `./check.ps1`, or install the git hooks once: `uv run --directory app pre-commit install`.

## Safety

The app never sends orders in the MVP; only the EA trades, and only after human approval
(gates G-1 to G-6 in the requirements). Never store MT5 passwords in settings or logs.
