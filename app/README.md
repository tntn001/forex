# fxlab (Python app)

Desktop app and CLI of FX Lab. See `../README.md` for the project overview and
`../docs/01_Technical_Requirements_MVP.md` for requirements.

```powershell
uv sync                    # create .venv with Python 3.12 and all dependencies
uv run fxlab info          # CLI: version, paths, database schema revision
uv run fxlab-ui            # desktop app (empty window at M0)
uv run pytest --cov        # tests
uv run ruff format; uv run ruff check; uv run mypy; uv run lint-imports
```
