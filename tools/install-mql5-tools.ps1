# Copies the FX Lab MQL5 tools into the running MT5 terminal's data folder and compiles them.
# Only adds files under MQL5\Scripts\FxLab; it changes no terminal setting.
# Usage, from the repo root:  .\tools\install-mql5-tools.ps1
$ErrorActionPreference = "Stop"
$paths = uv run --directory "$PSScriptRoot\..\app" python -c "import MetaTrader5 as m; assert m.initialize(), m.last_error(); t = m.terminal_info(); print(t.data_path); print(t.path); m.shutdown()"
if ($LASTEXITCODE -ne 0) { throw "Cannot reach the MT5 terminal. Is it running?" }
$dataPath, $terminalPath = $paths -split "`r?`n" | Where-Object { $_ }
$metaEditor = Join-Path $terminalPath "MetaEditor64.exe"
$target = Join-Path $dataPath "MQL5\Scripts\FxLab"
New-Item -ItemType Directory -Force $target | Out-Null

$failed = $false
foreach ($source in Get-ChildItem "$PSScriptRoot\mql5\Scripts\FxLab\*.mq5") {
    $dest = Join-Path $target $source.Name
    Copy-Item $source.FullName $dest -Force
    $log = [IO.Path]::ChangeExtension($dest, ".log")
    & $metaEditor "/compile:$dest" "/log:$log" | Out-Null
    $result = Get-Content $log -Encoding Unicode | Select-String "Result:"
    Write-Host "$($source.Name): $result"
    if ($result -notmatch "0 errors") { $failed = $true; Get-Content $log -Encoding Unicode }
}
if ($failed) { throw "Compilation failed" }
Write-Host "Installed in $target"
