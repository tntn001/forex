# Runs every check that must pass before a commit (replaces CI: code stays local).
# Usage, from the repo root:  .\check.ps1
$ErrorActionPreference = "Stop"
Push-Location "$PSScriptRoot\app"
try {
    $env:QT_QPA_PLATFORM = "offscreen"
    $steps = @(
        @("uv", "sync", "--locked"),
        @("uv", "run", "ruff", "format", "--check"),
        @("uv", "run", "ruff", "check"),
        @("uv", "run", "mypy"),
        @("uv", "run", "lint-imports"),
        @("uv", "run", "pytest", "--cov")
    )
    foreach ($step in $steps) {
        Write-Host "==> $($step -join ' ')" -ForegroundColor Cyan
        & $step[0] $step[1..($step.Length - 1)]
        if ($LASTEXITCODE -ne 0) { throw "Check failed: $($step -join ' ')" }
    }
    Write-Host "All checks passed." -ForegroundColor Green
} finally {
    Pop-Location
}
