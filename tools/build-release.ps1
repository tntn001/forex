# Builds the Windows release of FX Lab (M10): checks, PyInstaller folder, Inno Setup installer.
# Usage, from the repo root:  .\tools\build-release.ps1 [-SkipChecks]
# Needs: uv, git, Inno Setup 6 (ISCC.exe). Output: release\FxLab-<version>-Setup.exe
param([switch]$SkipChecks)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent

function Invoke-Step([string]$exe, [string[]]$arguments) {
    Write-Host "==> $exe $($arguments -join ' ')" -ForegroundColor Cyan
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "Failed: $exe $($arguments -join ' ')" }
}

function Find-Iscc {
    $command = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    foreach ($candidate in @(
            "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
            "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
            "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe")) {
        if (Test-Path $candidate) { return $candidate }
    }
    throw "Inno Setup 6 not found (ISCC.exe). Install it from https://jrsoftware.org/isinfo.php"
}

if (-not $SkipChecks) { & "$root\check.ps1" }
$iscc = Find-Iscc
$commit = (git -C $root rev-parse HEAD).Trim()
$dirty = [bool](git -C $root status --porcelain)
if ($dirty) { Write-Warning "Uncommitted changes: the build is marked dirty (NFR-03)." }

Push-Location "$root\app"
$buildInfo = "src\fxlab\build_info.json"
try {
    Invoke-Step "uv" @("sync", "--locked", "--group", "release")
    $version = (& uv run python -c "import fxlab; print(fxlab.__version__)").Trim()
    # The packaged app has no git: it reads its commit from here (fxlab.infra.code_version).
    @{ commit = $commit; dirty = $dirty } | ConvertTo-Json | Set-Content -Encoding UTF8 $buildInfo
    Invoke-Step "uv" @("run", "pyinstaller", "--noconfirm", "--clean",
        "--distpath", "dist", "--workpath", "build", "packaging\fxlab.spec")
    Invoke-Step "dist\FxLab\fxlab.exe" @("--version")
    Invoke-Step $iscc @("/DAppVersion=$version", "/DAppCommit=$($commit.Substring(0, 12))",
        "packaging\fxlab.iss")
    Write-Host "Installer: $root\release\FxLab-$version-Setup.exe" -ForegroundColor Green
} finally {
    Remove-Item $buildInfo -ErrorAction SilentlyContinue
    Invoke-Step "uv" @("sync", "--locked")  # back to the development environment
    Pop-Location
}
