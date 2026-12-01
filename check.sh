#!/usr/bin/env bash
# Same checks as check.ps1, for Linux/macOS (NFR-10: the core runs there; MT5 does not).
# Usage, from the repo root:  ./check.sh
set -euo pipefail
cd "$(dirname "$0")/app"
export QT_QPA_PLATFORM=offscreen
# app/.python-version pins the Windows patch release; use any system 3.12 here.
export UV_PYTHON="${UV_PYTHON:-python3.12}"
steps=(
  "uv sync --locked"
  "uv run ruff format --check"
  "uv run ruff check"
  "uv run mypy"
  "uv run lint-imports"
  "uv run pytest --cov"
)
for step in "${steps[@]}"; do
  echo "==> $step"
  $step
done
echo "All checks passed."
