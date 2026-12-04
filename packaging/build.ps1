param([string]$Python = '')
$ErrorActionPreference = 'Stop'
if (-not $Python) {
    $runtime = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
    if (Test-Path -LiteralPath $runtime) { $Python = $runtime }
    else { $Python = (Get-Command python.exe -ErrorAction Stop).Source }
}
& $Python -u (Join-Path $PSScriptRoot 'build.py')
if ($LASTEXITCODE -ne 0) { throw "DevHub packaging failed (exit $LASTEXITCODE)." }
