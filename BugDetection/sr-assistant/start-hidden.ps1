# Headless launcher for DevHub: starts the SR Assistant backend (3001) and frontend (5173)
# with NO console windows, no pause and no browser pop-up (the hub opens the UI itself).
# Output goes to logs\<name>.log (stdout) and logs\<name>.err.log (stderr). Returns once both are spawned.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$logs = Join-Path $root 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null

$npm = (Get-Command npm.cmd -ErrorAction Stop).Source

# First run: create backend\.env from the example, same as start.bat.
$envFile = Join-Path $root 'backend\.env'
if (-not (Test-Path $envFile) -and (Test-Path (Join-Path $root '.env.example'))) {
    Copy-Item (Join-Path $root '.env.example') $envFile
}

function Start-Hidden([string]$name) {
    $dir = Join-Path $root $name
    # Dependencies only when missing (first run), installed hidden and waited on so `run dev` can start.
    if (-not (Test-Path (Join-Path $dir 'node_modules'))) {
        Start-Process -FilePath $npm -ArgumentList 'install', '--silent' -WorkingDirectory $dir `
            -WindowStyle Hidden -Wait `
            -RedirectStandardOutput (Join-Path $logs "$name-install.log") `
            -RedirectStandardError (Join-Path $logs "$name-install.err.log")
    }
    Start-Process -FilePath $npm -ArgumentList 'run', 'dev' -WorkingDirectory $dir -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logs "$name.log") `
        -RedirectStandardError (Join-Path $logs "$name.err.log")
}

Start-Hidden 'backend'
Start-Hidden 'frontend'
Write-Output "SR Assistant starting hidden: backend :3001, frontend :5173 (logs in $logs)"
