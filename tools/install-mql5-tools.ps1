# Copies the FX Lab MQL5 files into the running MT5 terminal's data folder and compiles them:
#   tools\mql5\Scripts\FxLab\*.mq5  -> MQL5\Scripts\FxLab
#   ea\Include\FxLab\*.mqh          -> MQL5\Include\FxLab (copied first, not compiled)
#   ea\Experts\FxLab\*.mq5          -> MQL5\Experts\FxLab
# Only adds files under those FxLab folders; it changes no terminal setting.
# Usage, from the repo root:  .\tools\install-mql5-tools.ps1
$ErrorActionPreference = "Stop"
$paths = uv run --directory "$PSScriptRoot\..\app" python -c "import MetaTrader5 as m; assert m.initialize(), m.last_error(); t = m.terminal_info(); print(t.data_path); print(t.path); m.shutdown()"
if ($LASTEXITCODE -ne 0) { throw "Cannot reach the MT5 terminal. Is it running?" }
$dataPath, $terminalPath = $paths -split "`r?`n" | Where-Object { $_ }
$metaEditor = Join-Path $terminalPath "MetaEditor64.exe"
$include = Join-Path $dataPath "MQL5\Include\FxLab"
New-Item -ItemType Directory -Force $include | Out-Null
Copy-Item "$PSScriptRoot\..\ea\Include\FxLab\*.mqh" $include -Force
Write-Host "Includes copied to $include"
$sources = @(
    @{ From = "$PSScriptRoot\mql5\Scripts\FxLab"; To = "MQL5\Scripts\FxLab" },
    @{ From = "$PSScriptRoot\..\ea\Experts\FxLab"; To = "MQL5\Experts\FxLab" }
)

$failed = $false
foreach ($pair in $sources) {
    $target = Join-Path $dataPath $pair.To
    New-Item -ItemType Directory -Force $target | Out-Null
    foreach ($source in Get-ChildItem "$($pair.From)\*.mq5") {
        $dest = Join-Path $target $source.Name
        Copy-Item $source.FullName $dest -Force
        $log = [IO.Path]::ChangeExtension($dest, ".log")
        & $metaEditor "/compile:$dest" "/log:$log" | Out-Null
        $result = Get-Content $log -Encoding Unicode | Select-String "Result:"
        Write-Host "$($source.Name): $result"
        if ($result -notmatch "0 errors, 0 warnings") { $failed = $true; Get-Content $log -Encoding Unicode }
    }
    Write-Host "Installed in $target"
}
if ($failed) { throw "Compilation failed or produced warnings" }
