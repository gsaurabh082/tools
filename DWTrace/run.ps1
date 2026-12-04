param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$dwPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $dwPython)) {
    throw 'Create a Python virtual environment and install requirements.txt first. See README.md.'
}
if ($NoBrowser) {
    & $dwPython launch.py --no-browser
} else {
    & $dwPython launch.py
}
