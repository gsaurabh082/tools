$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
try {
    $runningApp = Invoke-RestMethod -Uri 'http://127.0.0.1:8096/api/health' -TimeoutSec 2
    if ($runningApp.status -eq 'ok' -and $runningApp.remote_method -eq 'PowerShell Remoting (WinRM)') {
        Write-Host 'DoseWatch is already running: http://127.0.0.1:8096' -ForegroundColor Cyan
        Start-Process 'http://127.0.0.1:8096'
        exit 0
    }
} catch { } # No current instance; start one below.
$pythonCandidates = @((Join-Path $PSScriptRoot '.venv\Scripts\python.exe'))
$pythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
if ($pythonCommand) { $pythonCandidates += $pythonCommand.Source }
$hubPythonFile = Join-Path $PSScriptRoot '..\hub\_pythonw.txt'
if (Test-Path -LiteralPath $hubPythonFile) {
    $pythonCandidates += ((Get-Content -LiteralPath $hubPythonFile -Raw).Trim() -replace 'pythonw\.exe$', 'python.exe')
}
$pythonCandidates += @(Get-ChildItem -Path "$env:ProgramFiles\WindowsApps\OpenAI.CodexPrimaryRuntime.*\dependencies\python\python.exe" -ErrorAction SilentlyContinue | Select-Object -ExpandProperty FullName)
$runnerPython = $pythonCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf -ErrorAction SilentlyContinue } | Select-Object -First 1
if (-not $runnerPython) { throw 'Install Python 3.10 or later, then run python -m pip install -r requirements.txt.' }
$localPackages = Join-Path $PSScriptRoot '.packages'
if (Test-Path -LiteralPath $localPackages) { $env:PYTHONPATH = $localPackages }
& $runnerPython -c 'import fastapi, uvicorn'
if ($LASTEXITCODE -ne 0) { throw 'Dependencies missing. Run python -m pip install -r requirements.txt with your chosen Python installation.' }
Write-Host 'DoseWatch workspace: http://127.0.0.1:8096' -ForegroundColor Cyan
Write-Host 'Keep this window open. Press Ctrl+C to stop.'
& $runnerPython -m uvicorn app:app --host 127.0.0.1 --port 8096
exit $LASTEXITCODE
